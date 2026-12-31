#!/usr/bin/env python3
"""
F&B Daily Brief — proof of concept.

Flow:
  1. Collect candidate articles from a small set of RSS feeds (incl. Hebrew).
  2. Drop anything whose URL was already sent (cheap first-pass dedup).
  3. Ask Claude ONCE to pick only the strategically important stories,
     returning clean structured JSON (no free-text extraction needed).
  4. If nothing qualifies -> send nothing (a quiet day is a valid result).
  5. Send the selected articles to the WhatsApp group via Green API.
  6. Remember what we sent (url + story_key) so we never repeat a story.

Everything the user might want to tweak lives in sources.json and in the
two RULES constants below.
"""

import json
import os
import sys
import html
import re
import time
import base64
import hashlib
from datetime import datetime, timezone, timedelta
from pathlib import Path

import requests
import feedparser

HERE = Path(__file__).resolve().parent
SOURCES_FILE = HERE / "sources.json"
SENT_FILE = HERE / "sent.json"
# Learned taste profile: stories Libi chose for past newsletters + her future
# "add to newsletter" clicks. Injected as SOFT positive guidance (few-shot), so
# the filter tilts toward her taste at the STORY level without crude category
# threshold changes. Positive signals only — "not added" is never a negative.
LEARN_FILE = HERE / "learning" / "added-examples.json"
MONTHLY_DIR = HERE / "monthly"
# Maps each sent WhatsApp message id -> its article, so a later ⭐ reaction can be
# resolved to the article (reactions may arrive days after the message).
MSGMAP_FILE = MONTHLY_DIR / "msgmap.json"
# Shared source of truth for the ACTIVE month. NOT the calendar month — the site
# and this engine both read it, and it only advances when the "End month" button
# is pressed (a few days into the next month is normal). Bootstraps to the
# calendar month on first run if unset.
STATE_FILE = MONTHLY_DIR / "state.json"

# ----- tunables ------------------------------------------------------------
LOOKBACK_HOURS = int(os.environ.get("LOOKBACK_HOURS") or 48)  # only consider articles newer than this
MAX_PER_FEED = 15            # cap candidates per feed (protect against huge feeds)
JUDGE_MAX_TOKENS = 16000     # selection output budget (long Google News URLs add up)
GN_PAUSE = 2               # seconds between Google News requests
GN_RETRY_WAIT = 15         # wait before one retry after HTTP 429
FEED_TIMEOUT = 20            # seconds per feed — a hung host can't stall the run
USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
MEMORY_DAYS = 14             # how long a story stays "already sent"
CLAUDE_MODEL = os.environ.get("CLAUDE_MODEL", "claude-sonnet-5")
ANTHROPIC_VERSION = "2023-06-01"

# In TEST_MODE, when zero articles qualify we still send a short heartbeat
# so you can confirm the end-to-end pipeline reached WhatsApp.
TEST_MODE = os.environ.get("TEST_MODE", "false").lower() == "true"

# In DRY_RUN, only collect and print candidates — no Claude call, no WhatsApp.
# Used to verify which feeds are alive without messaging anyone.
DRY_RUN = os.environ.get("DRY_RUN", "false").lower() == "true"

# In NO_SEND, run the full pipeline incl. Claude selection but skip WhatsApp and
# memory — for safely inspecting what the model picks without messaging anyone.
NO_SEND = os.environ.get("NO_SEND", "false").lower() == "true"

# Hard safety cap on how many messages one run can send (a brief, not a feed dump).
# Broadened single filter, so a bit higher than the old strict brief — tune freely.
MAX_ARTICLES = int(os.environ.get("MAX_ARTICLES") or 8)

# "Add to monthly newsletter" link appended to each WhatsApp message. Tapping it
# hits the Cloudflare Worker, which writes the article (starred) into the shared
# selection file so it appears in the newsletter builder. The share key gates the
# endpoint (must match the Worker's SHARE_KEY secret); with no key set, no link is
# added (safe default).
WORKER_ADD_URL = os.environ.get("WORKER_ADD_URL",
                                "https://news-digest-add.libia0305.workers.dev/add")
ADD_SHARE_KEY = os.environ.get("ADD_SHARE_KEY", "")

# Short "add to newsletter" links resolve on the site's own Cloudflare Pages
# project (Pages Functions), so the WhatsApp link is short and carries no
# personal account name: https://<PAGES_ADD_BASE>/a/<id>. Each article's full
# payload is registered under <id> in links.json (committed by the workflow);
# the /a/<id> function looks it up and stars the article.
PAGES_ADD_BASE = os.environ.get("PAGES_ADD_BASE",
                                "https://news-digest-ag1.pages.dev").rstrip("/")
LINKS_FILE = MONTHLY_DIR / "links.json"

# ----- the strategic filter (calibrated with Libi) -------------------------
RULES = """
You are a senior strategist at Strauss Group, a global F&B company. Its core
categories are: dairy, COFFEE (a global business — especially Eastern Europe
and Brazil), salty snacks & confectionery, dips & spreads (Sabra / Obela),
water (Tami4), and health / wellness.

From the candidate articles below, select every item a senior Strauss executive
would genuinely want to see — items that make you ask "what does this mean for
OUR strategy?". Keep a high, strategic bar (quality over quantity), but this is a
SINGLE selection that is broader than a deals-only brief: it should ALSO capture
the macro, commodity and consumer-trend stories that matter to an F&B strategist.
NEVER pad the list to reach a number — but do not drop a candidate you yourself
judge to be a CONCRETE, NEW, IN-SCOPE event (one of the six angles below) just
because the run is quiet or the snippet is short: such items ARE selected. Zero is
right only when no candidate is like that.

WHAT QUALIFIES — six strategic angles:

1) M&A, DEALS & DIVESTITURES
   Acquisitions, mergers, selling or spinning off a business unit or brand —
   global and Israeli. Big ones especially (hundreds of millions+), but a
   meaningful Israeli deal counts too.

2) COMPETITOR STRATEGIC MOVES
   A competitor ENTERING — or seriously CONSIDERING entering — a new category
   (early signals count). Significant OPERATIONAL events at competitors — a
   notable FAILURE *or* SUCCESS (systems/supply-chain breakdown, cyberattack,
   shutdown, or a major operational win). Meaningful market-share shifts (with
   data); private-label milestones. A large company that keeps BUYING other food
   companies and expanding (a roll-up / consolidation play). Signs of intense
   COMPETITION in a food market (price wars, aggressive discounters, a strong new
   entrant squeezing incumbents).

3) MACRO & COMMODITIES affecting F&B
   Food inflation, grocery volumes, tariffs / trade policy, the economies of key
   markets (e.g. China; Eastern Europe consumption / CPI), and commodity-price
   moves (coffee, cocoa, sugar, dairy) that hit margins or inputs. Damage to
   LOCAL AGRICULTURE (cheap imports, crop/harvest losses, farmer protests, input
   costs) when it affects food supply or prices.

   FOCUS MARKETS — BRAZIL, POLAND, ROMANIA: their food market and their CONSUMER
   (food prices, food retail sales, consumer confidence, trade-down / private
   label, retailer and brand moves, food regulation such as sugar taxes or margin
   caps) qualify on the same strategic bar. Local-language sources (Portuguese,
   Polish, Romanian) are included for these markets.

4) COFFEE (core — high priority)
   Global coffee moves, with special attention to EASTERN EUROPE and BRAZIL
   (Strauss Coffee's turf): competitor entries, deals, capacity, pricing,
   harvests, cultured / next-gen coffee.

5) COCOA & CHOCOLATE (high priority)
   Alt-cocoa / lab-grown cocoa, cocoa price volatility, and strategic moves by
   major chocolate / ingredient players.

6) INNOVATION / FOOD-TECH & CONSUMER MEGATRENDS
   Food-tech that could disrupt our categories or key inputs (even from an
   unknown startup); the GLP-1 / weight-management wave and its impact on food;
   protein, gut-health and functional nutrition; clean-label / removing
   artificial ingredients; packaging & sustainability moves with real business
   impact.

COMPANY LIST IS A PRIORITY LIST, NOT A HARD FILTER:
  Priority players — Global: Unilever, Mondelez, PepsiCo, Nestle, Danone,
  Coca-Cola, Kraft Heinz, Keurig Dr Pepper, JDE Peet's, Lavazza, Ferrero,
  General Mills, Barry Callebaut, Hershey, Bel Group, Hain Celestial.
  Water bars / purifiers & dispensers (a priority category — business moves such as
  deals, market share, expansion, results): Tami4, Coway, Culligan, Brita, Xiaomi.
  Water & home appliances: Culligan (water treatment / purifiers), SharkNinja,
  Xiaomi and Haier — for Xiaomi and Haier ONLY their moves in water purifiers /
  dispensers, coffee machines and kitchen or beverage appliances (not phones,
  cars, TVs etc.). Israeli: Strauss, Tnuva, Osem, Shufersal. A big move or disruptive innovation from a company NOT on this
  list still qualifies. Israeli competitors are held to the SAME bar as everyone
  else — important, but not an easier bar.

REJECT (noise — do not send):
  - MEAT & POULTRY stories — NOT of interest, UNLESS the impact is very large and
    exceptional.
  - routine product launches or new flavors, recipes / lifestyle / consumer tips,
    PR / awards / sponsorships / conferences, generic industry roundups without a
    specific company action, listicles ("Top 10..."), market-research reports
    without actual news, low-quality aggregator sites.
  - JUDGE THE EVENT, NOT THE SNIPPET: most candidates arrive via Google News with a
    one-line summary. A short snippet or a regional/aggregator outlet is NOT by
    itself a reason to reject a CONCRETE development (a deal, a regulation taking
    effect or a reform advancing, a competitor/retailer move, a notable data point).
    Reject only if the item has no concrete event (opinion, roundup, price blip).

DEDUP — NO REPEATS (by STORY, not by URL):
  - If several candidates cover the SAME event, keep only ONE, from the best source.
  - If a story appears in ALREADY_SENT below, DROP it — even from a different
    source or with different wording. The ONLY exception is a MAJOR new
    development. A new angle, a reworded headline, or a minor update does NOT qualify.
  - "Same story" means the SAME EVENT, not the same topic. A different event in an
    already-covered topic (e.g. a new regulation hitting coffee after earlier
    coffee-price stories; a new step in a reform already reported) is NOT a repeat.

The Strauss perspective above is ONLY for deciding WHICH articles to select.
It must NOT appear in the summary text.

OUTPUT for every selected item (short and factual — NO analysis):
  - LANGUAGE (strict, two cases only):
      * Hebrew article -> Hebrew title and Hebrew summary.
      * ANY other language (English, Portuguese, Polish, Romanian, ...) -> title
        and summary in ENGLISH. For a non-English article, TRANSLATE the
        headline into English — never copy a Portuguese/Polish/Romanian
        headline or write the summary in that language.
    (Use Title Case only for English titles.)
  - title = the article's own headline (translated into English per the rule
    above when the article is not Hebrew or English).
  - summary = a short, factual summary of what the article itself reports, at most
    two sentences (~2 lines), in the language set by the rule above. Do NOT add strategic
    implications, do NOT mention Strauss, do NOT write "what this means for us".
  - story_key = a short stable slug in English/ASCII for the underlying story
    (e.g. "tnuva-vitamins-entry") — an internal key, always English, used to avoid
    repeating this story in future runs. Two candidates about the SAME event MUST
    get the IDENTICAL story_key (even from different sources or in a different
    language), so duplicates can be collapsed.
  - category = which monthly-newsletter section it belongs to — one of:
    "macro" | "mna" | "market" | "tech" (EVERY item gets one).

Put every selected item into the "selected" array. It may be empty.
"""

_CATEGORY_PROP = {
    "type": "string",
    "enum": ["macro", "mna", "market", "tech"],
    "description": "One category key (which newsletter section this belongs to)",
}
_ITEM_PROPS = {
    "title": {"type": "string", "description": "Headline: in Hebrew if the article is Hebrew, otherwise in English (translate Portuguese/Polish/Romanian etc. into English)"},
    "summary": {"type": "string", "description": "Factual summary, at most two sentences: in Hebrew if the article is Hebrew, otherwise in English (translate other languages into English). No strategic analysis, no mention of Strauss."},
    "id": {"type": "integer", "description": "The candidate's id number, exactly as given in CANDIDATES (the link is attached from it)"},
    "story_key": {"type": "string", "description": "Short stable English/ASCII slug for the underlying story"},
}

SUBMIT_TOOL = {
    "name": "submit_selection",
    "description": "Submit the selected strategic articles — every one is sent to WhatsApp. The list may be empty.",
    "input_schema": {
        "type": "object",
        "properties": {
            "shortlist": {
                "type": "array",
                "description": ("FIRST, before deciding: the 5-10 candidates that come closest to the bar, "
                                "each with a one-line reason why it does or does not qualify (and whether it "
                                "repeats an ALREADY_SENT story). Fill this even if nothing qualifies."),
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "integer"},
                        "reason": {"type": "string"},
                        "category": _CATEGORY_PROP,
                    },
                    "required": ["id", "reason"],
                },
            },
            "selected": {
                "type": "array",
                "description": "Every article that passes the strategic bar (categorized for the monthly newsletter).",
                "items": {
                    "type": "object",
                    "properties": dict(_ITEM_PROPS, category=_CATEGORY_PROP),
                    "required": ["id", "title", "summary", "story_key", "category"],
                },
            },
        },
        "required": ["shortlist", "selected"],
    },
}


def log(msg):
    print(msg, flush=True)


def strip_html(text):
    text = re.sub(r"<[^>]+>", " ", text or "")
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def load_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


# ----- 1. collect ----------------------------------------------------------
def collect_candidates(sources):
    cutoff = datetime.now(timezone.utc) - timedelta(hours=LOOKBACK_HOURS)
    candidates = []
    for src in sources:
        name, url = src["name"], src["url"]
        cap = int(src.get("max", MAX_PER_FEED))   # optional per-source cap
        try:
            # Google News rate-limits bursts (HTTP 429): space its requests out
            # and retry once after a pause, so one feed can't knock out others.
            is_gn = "news.google.com" in url
            if is_gn:
                time.sleep(GN_PAUSE)
            resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=FEED_TIMEOUT)
            for attempt in range(1, 4):            # up to 3 retries, growing pause
                if not (is_gn and resp.status_code == 429):
                    break
                log(f"  ⏳ {name}: Google News 429 — retry {attempt}/3 in {GN_RETRY_WAIT * attempt}s")
                time.sleep(GN_RETRY_WAIT * attempt)
                resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=FEED_TIMEOUT)
            resp.raise_for_status()
            feed = feedparser.parse(resp.content)
        except Exception as e:  # noqa: BLE001
            log(f"  ⚠️  {name}: fetch failed ({e})")
            continue
        if not feed.entries:
            log(f"  ⚠️  {name}: no entries / broken feed")
            continue

        taken = 0
        for entry in feed.entries:
            if taken >= cap:
                break
            published = entry.get("published_parsed") or entry.get("updated_parsed")
            if published:
                pub_dt = datetime(*published[:6], tzinfo=timezone.utc)
                if pub_dt < cutoff:
                    continue
            candidates.append({
                "source": name,
                "title": strip_html(entry.get("title", "")),
                "summary": strip_html(entry.get("summary", ""))[:400],
                "url": entry.get("link", ""),
            })
            taken += 1
        log(f"  ✓ {name}: {taken} recent candidate(s)")
    return candidates


# ----- 2. cheap URL pre-filter --------------------------------------------
def drop_known_urls(candidates, sent):
    sent_urls = {item["url"] for item in sent}
    fresh = [c for c in candidates if c["url"] not in sent_urls]
    if len(fresh) != len(candidates):
        log(f"  ↳ removed {len(candidates) - len(fresh)} already-sent URL(s)")
    return fresh


# ----- 3. judge with Claude (structured JSON) ------------------------------
VALID_CATEGORIES = ("macro", "mna", "market", "tech")


def _clean_items(raw, want_category=False):
    """Normalize a raw list of article dicts, recovering stringified shapes.
    Returns a list, or None if the input isn't a recoverable list."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (ValueError, TypeError):
            return None
    if isinstance(raw, dict):
        raw = raw.get("articles", raw)
    if not isinstance(raw, list):
        return None
    out = []
    for item in raw:
        if isinstance(item, str):
            try:
                item = json.loads(item)
            except (ValueError, TypeError):
                continue
        if not isinstance(item, dict):
            continue
        title = str(item.get("title", "")).strip()
        url = str(item.get("url", "")).strip()
        if not title or (not url and not want_category):
            continue
        rec = {
            "id": item.get("id"),
            "title": title,
            "url": url,
            "summary": str(item.get("summary", "")).strip(),
            "story_key": str(item.get("story_key", "")).strip() or title.lower(),
        }
        if want_category:
            cat = str(item.get("category", "")).strip().lower()
            rec["category"] = cat if cat in VALID_CATEGORIES else "market"
        out.append(rec)
    return out


def _extract_result(data):
    """Return {"selected":[...]} from the tool response, or None if the response
    is malformed and should be retried."""
    payload = None
    for block in data.get("content", []):
        if block.get("type") == "tool_use" and block.get("name") == "submit_selection":
            payload = block.get("input", {})
            break
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except (ValueError, TypeError):
            return None
    if not isinstance(payload, dict) or "selected" not in payload:
        # An empty tool call ({}) is a glitch, not a real "nothing qualified"
        # answer (that would be {"selected": []}) — retry instead of accepting it.
        return None
    selected = _clean_items(payload.get("selected", []), want_category=True)
    if selected is None:
        return None
    shortlist = [x for x in (payload.get("shortlist") or []) if isinstance(x, dict)]
    return {"selected": selected, "shortlist": shortlist}


def number_candidates(candidates):
    """Give each candidate a stable 1-based id. The model returns ids; links are
    re-attached from these records, never copied by the model."""
    return [dict(c, id=i + 1) for i, c in enumerate(candidates)]


def resolve_ids(selected, candidates):
    """Attach the ORIGINAL candidate URL to each pick by its id. Picks whose id
    is unknown are dropped (logged), so a link can never point at a different
    article than the one that was summarized."""
    by_id = {c["id"]: c for c in candidates if "id" in c}
    out = []
    for it in selected:
        try:
            cid = int(it.get("id"))
        except (TypeError, ValueError):
            cid = None
        cand = by_id.get(cid)
        if cand is None:
            log(f"  ⚠️  dropped a pick with unknown id {it.get('id')!r}: {it.get('title', '')[:80]}")
            continue
        it = dict(it, url=cand["url"])
        it.pop("id", None)
        out.append(it)
    return out


def taste_block(limit=45):
    """Soft few-shot taste guidance from LEARN_FILE (past-newsletter picks +
    future 'add to newsletter' clicks). Titles only, most-recent capped. Framed
    as guidance, NOT rules — never used to raise a category's bar."""
    ex = load_json(LEARN_FILE, [])
    if not isinstance(ex, list) or not ex:
        return ""
    lines = []
    for e in ex[-limit:]:
        if not isinstance(e, dict):
            continue
        title = str(e.get("title", "")).strip()
        cat = str(e.get("category", "")).strip() or "?"
        if title:
            lines.append(f"  - [{cat}] {title}")
    if not lines:
        return ""
    return (
        "\n\n======================================================================\n"
        "LIBI'S TASTE — examples of stories she chose for past monthly newsletters\n"
        "(and articles she later added). Use these as SOFT guidance for the KIND of\n"
        "story that resonates with her — NOT as hard rules. Do NOT reject a candidate\n"
        "merely because no example resembles it, and do NOT raise the bar for a whole\n"
        "category just because a similar example is absent. The RULES above remain the\n"
        "primary filter; these only tilt borderline calls toward her taste.\n"
        + "\n".join(lines)
    )


class CreditsExhausted(Exception):
    """The Anthropic account ran out of prepaid credits."""


CREDITS_MSG = ("⚠️ *עדכון מהאוטומציה*\n"
               "נגמרו הקרדיטים בחשבון Anthropic של האוטומציה, ולכן הכתבות לא נשלחו בריצה הזו.\n"
               "לטעינת קרדיט:\nhttps://console.anthropic.com/settings/billing")


def judge(candidates, sent, api_key, attempts=3, extra=""):
    already_sent = [{"story_key": s.get("story_key", ""), "title": s.get("title", "")} for s in sent]
    prompt = (
        RULES
        + catchup_block()
        + extra
        + methodology_block()
        + taste_block()
        + skipped_block()
        + "\n\nALREADY_SENT (do not repeat these stories):\n"
        + json.dumps(already_sent, ensure_ascii=False, indent=2)
        + "\n\nCANDIDATES (choose from these only; identify each pick by its \"id\" — do not copy URLs):\n"
        + json.dumps(candidates, ensure_ascii=False, indent=2)
    )
    body = {
        "model": CLAUDE_MODEL,
        "max_tokens": JUDGE_MAX_TOKENS,
        "tools": [SUBMIT_TOOL],
        "tool_choice": {"type": "tool", "name": "submit_selection"},
        "messages": [{"role": "user", "content": prompt}],
    }
    for attempt in range(1, attempts + 1):
        resp = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": api_key,
                "anthropic-version": ANTHROPIC_VERSION,
                "content-type": "application/json",
            },
            json=body,
            timeout=300,
        )
        if resp.status_code != 200:
            log(f"  ✗ Anthropic API error {resp.status_code}: {resp.text[:500]}")
            if "credit balance" in resp.text.lower():
                raise CreditsExhausted(resp.text[:300])
            resp.raise_for_status()

        data = resp.json()
        if data.get("stop_reason") == "max_tokens":
            # A truncated tool call arrives as an empty/partial input and would
            # silently read as "0 selected" — make it loud instead.
            log(f"  ⚠️  model output hit max_tokens ({JUDGE_MAX_TOKENS}) — selection may be incomplete")
        result = _extract_result(data)
        usage = data.get("usage") or {}
        log(f"  model={data.get('model')} stop={data.get('stop_reason')} "
            f"in={usage.get('input_tokens')} out={usage.get('output_tokens')} "
            f"picked={'-' if result is None else len(result['selected'])}")
        # Log the model's shortlist so a quiet run shows WHY nothing qualified.
        for block in data.get("content", []):
            if block.get("type") == "tool_use" and isinstance(block.get("input"), dict):
                by_id = {c.get("id"): c.get("title", "") for c in candidates}
                for it in (block["input"].get("shortlist") or [])[:10]:
                    if isinstance(it, dict):
                        log(f"    · #{it.get('id')} {str(by_id.get(it.get('id'), ''))[:70]} — {str(it.get('reason', ''))[:160]}")
        # An instant empty answer (no shortlist written, tiny output) means the
        # model skipped the review rather than judging every candidate — retry.
        if (result is not None and not result["selected"] and candidates
                and (usage.get("output_tokens") or 0) < 120 and attempt < attempts):
            log("  ⚠️  empty answer without a review — asking again")
            continue
        if result is not None:
            return result
        log(f"  ⚠️  malformed model response (attempt {attempt}/{attempts})"
            + (" — retrying" if attempt < attempts else " — giving up"))
    return {"selected": []}


# ----- og:image + monthly pool store ---------------------------------------
def fetch_og_image(url):
    """Best-effort: return the article's og:image URL, or '' on any failure."""
    try:
        resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=10)
        resp.raise_for_status()
        html_text = resp.text[:200000]
        for pat in (
            r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']',
            r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']',
            r'<meta[^>]+name=["\']twitter:image["\'][^>]+content=["\']([^"\']+)["\']',
        ):
            m = re.search(pat, html_text, re.IGNORECASE)
            if m:
                # og:image comes from an HTML attribute, so entities like &amp;
                # are encoded — decode them or the signed CDN/resizer URL breaks.
                return html.unescape(m.group(1).strip())
    except Exception:  # noqa: BLE001
        pass
    # Fallback: the same resolver the manual image backfill uses (full browser
    # headers, then a reader service for bot-blocked publishers such as
    # foodbev.com / fooddive.com).
    try:
        from backfill_images import resolve_image
        return resolve_image(url) or ""
    except Exception:  # noqa: BLE001
        return ""


# ----- owner methodology, skipped suggestions, near-miss pool --------------
METHODOLOGY_FILE = HERE / "learning" / "methodology.json"
SKIPPED_FILE = HERE / "learning" / "skipped-examples.json"
MAX_METHOD_NOTES = 8
MAX_METHOD_QUERIES = 5


def _method_notes():
    data = load_json(METHODOLOGY_FILE, {})
    notes = data.get("notes", []) if isinstance(data, dict) else []
    return [n for n in notes if isinstance(n, dict) and n.get("guideline")][-MAX_METHOD_NOTES:]


QUIET_DAY_BLOCK = (
    "\n\nQUIET-DAY RUN — OVERRIDES THE NORMAL BAR: none of these shortlisted candidates met "
    "the usual bar, and the group must not go a whole run without an update. You MUST select "
    "EXACTLY ONE: the most strategically useful of them, even if it is only moderately strong "
    "or its source text is thin (summarise only what the candidate actually says — no invented "
    "facts). Prefer concrete new developments (deals, regulation taking effect, competitor "
    "moves, notable data) over outlook/forecast pieces, generic price blips or roundups. Select none ONLY if every "
    "single candidate repeats a story in ALREADY_SENT.\n")


def catchup_block():
    """Only on a manual catch-up run (MAX_ARTICLES set explicitly)."""
    if not os.environ.get("MAX_ARTICLES"):
        return ""
    return (f"\n\nCATCH-UP RUN: the candidates cover the last {LOOKBACK_HOURS} hours, during which "
            f"nothing was sent. Be extra strict: select AT MOST {MAX_ARTICLES} articles — only the "
            f"{MAX_ARTICLES} most strategically important, one per story, best first.\n")


def methodology_block():
    """The owner's standing refinements, written from the newsletter site."""
    lines = [f"  - {str(n['guideline']).strip()[:300]}" for n in _method_notes()]
    if not lines:
        return ""
    return ("\n\n======================================================================\n"
            "OWNER'S STANDING REFINEMENTS (added by Libi). Apply them as precise adjustments to\n"
            "the rules above; they sharpen the filter, they do not lower the strategic bar:\n"
            + "\n".join(lines))


def methodology_sources():
    """At most one extra feed, holding up to MAX_METHOD_QUERIES owner queries."""
    qs = [str(n.get("query") or "").strip() for n in _method_notes()]
    qs = [q for q in qs if q][:MAX_METHOD_QUERIES]
    if not qs:
        return []
    from urllib.parse import quote
    q = " OR ".join(f"({x})" for x in qs)
    return [{"name": "Owner interests (from methodology requests)",
             "url": f"https://news.google.com/rss/search?q={quote(q)}&hl=en-US&gl=US&ceid=US:en",
             "max": 6}]


def skipped_block(limit=25):
    ex = load_json(SKIPPED_FILE, [])
    if not isinstance(ex, list) or not ex:
        return ""
    lines = [f"  - [{str(e.get('category', '') or '?')}] {str(e.get('title', '')).strip()[:140]}"
             for e in ex[-limit:] if isinstance(e, dict) and e.get("title")]
    if not lines:
        return ""
    return ("\n\nSUGGESTIONS LIBI WAS SHOWN BUT DID NOT PICK (soft signal: similar stories are lower\n"
            "priority unless clearly stronger; never a hard ban):\n" + "\n".join(lines))


def save_near_misses(shortlist, candidates, selected, per_run=10):
    """Keep the filter's strongest non-selected candidates as suggestions for the
    newsletter site's 'Suggest articles' button."""
    by_id = {c.get("id"): c for c in candidates}
    chosen = {a.get("url") for a in selected}
    month = current_month()
    path = MONTHLY_DIR / f"suggest-pool-{month}.json"
    pool = load_json(path, [])
    if not isinstance(pool, list):
        pool = []
    have = {p.get("url") for p in pool} | {p.get("feed_url") for p in pool}
    added = 0
    for it in shortlist:
        if added >= per_run:
            break
        try:
            c = by_id.get(int(it.get("id")))
        except (TypeError, ValueError):
            c = None
        if not c or c.get("url") in chosen or c.get("url") in have:
            continue
        link = publisher_url(c["url"])
        if link in have:
            continue
        pool.append({
            "url": link, "feed_url": c["url"], "title": c.get("title", ""),
            "summary": c.get("summary", "")[:300], "source": c.get("source", ""),
            "category": str(it.get("category") or "market"),
            "reason": str(it.get("reason") or "")[:240],
            "image": fetch_og_image(link) if added < 4 else "",
            "seen_at": datetime.now(timezone.utc).isoformat(),
        })
        have.add(link)
        added += 1
    if added:
        MONTHLY_DIR.mkdir(exist_ok=True)
        path.write_text(json.dumps(pool[-300:], ensure_ascii=False, indent=2), encoding="utf-8")
        log(f"  ✓ {added} near-miss suggestion(s) saved for the newsletter site")



def save_msgmap(entries):
    """Record {idMessage: article} for sent brief messages, so the reaction
    poller can resolve a ⭐ back to its article. Prunes entries older than 45 days."""
    if not entries:
        return
    now = datetime.now(timezone.utc)
    MONTHLY_DIR.mkdir(exist_ok=True)
    data = load_json(MSGMAP_FILE, {})
    if not isinstance(data, dict):
        data = {}
    cutoff = now - timedelta(days=45)
    data = {
        mid: v for mid, v in data.items()
        if _parse_dt(v.get("sent_at"), now) >= cutoff
    }
    data.update(entries)
    MSGMAP_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"  ✓ message map updated ({len(data)} ids tracked)")


def _parse_dt(s, default):
    try:
        return datetime.fromisoformat(s)
    except (TypeError, ValueError):
        return default


def current_month():
    """The ACTIVE month label (YYYY-MM) shared by this engine and the site.
    NOT the calendar month — read from STATE_FILE; only the site's 'End month'
    button advances it. Bootstraps to the calendar month if unset."""
    state = load_json(STATE_FILE, {})
    cm = state.get("current_month") if isinstance(state, dict) else None
    return cm or f"{datetime.now(timezone.utc):%Y-%m}"


def save_to_monthly_pool(pool_items):
    """Accumulate categorized pool items into the ACTIVE month's file
    (fb-brief/monthly/<active-month>.json), de-duplicated by url. The active
    month comes from STATE_FILE, not the calendar. Starred flag is set later
    (Phase B) via reactions."""
    if not pool_items:
        return
    now = datetime.now(timezone.utc)
    MONTHLY_DIR.mkdir(exist_ok=True)
    cm = current_month()
    if not STATE_FILE.exists():
        STATE_FILE.write_text(json.dumps({"current_month": cm}, ensure_ascii=False, indent=2),
                              encoding="utf-8")
        log(f"  ✓ bootstrapped active month → {cm}")
    path = MONTHLY_DIR / f"{cm}.json"
    existing = load_json(path, [])
    seen = {a.get("url") for a in existing}
    added = 0
    for a in pool_items:
        if a["url"] in seen:
            continue
        existing.append({
            "url": a["url"],
            "title": a["title"],
            "summary": a["summary"],
            "story_key": a.get("story_key", ""),
            "category": a.get("category", "market"),
            "image": a.get("image", ""),
            "from_brief": bool(a.get("from_brief", False)),
            "starred": False,
            "added_at": now.isoformat(),
        })
        seen.add(a["url"])
        added += 1
    path.write_text(json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"  ✓ monthly pool updated (+{added}, {len(existing)} total in {path.name})")


# ----- 4. format -----------------------------------------------------------
def link_id(url, month):
    """Short, stable id for an article's add-link (same url+month -> same id, so
    re-runs are idempotent). 10 hex chars is plenty to avoid collisions here."""
    return hashlib.sha1(f"{url}|{month}".encode("utf-8")).hexdigest()[:10]


def strip_tracking(url):
    """Drop RSS/utm tracking cruft for the displayed link (identity keeps the
    original url everywhere else)."""
    url = re.sub(r"#utm_[^\s]*$", "", url)
    url = re.sub(r"[?&]utm_[^=]+=[^&\s]*", "", url)
    return url.rstrip("?&#")


def publisher_url(url):
    """Google News feed links (news.google.com/rss/articles/...) no longer
    redirect to the article, so no og:image can be read from them and the
    newsletter link is opaque. Decode them to the original publisher URL;
    anything else (or any failure) returns the URL unchanged."""
    if "news.google.com" not in (url or ""):
        return url
    for attempt in range(3):                       # Google throttles bursts: retry
        try:
            from googlenewsdecoder import gnewsdecoder
            r = gnewsdecoder(url, interval=1)
            if (r.get("status") or r.get("success")) and r.get("decoded_url"):
                return r["decoded_url"]
            log(f"  ⚠️  could not decode Google News link (try {attempt + 1}/3): {r.get('message', '')}")
        except Exception as e:  # noqa: BLE001
            log(f"  ⚠️  Google News decode failed (try {attempt + 1}/3): {e}")
        time.sleep(5 * (attempt + 1))
    # Last resort: the /rss/ form often won't open on phones; the browser form
    # (/articles/...) opens and redirects to the article.
    return url.replace("news.google.com/rss/articles/", "news.google.com/articles/", 1)


def build_add_payload(a, month, image=""):
    """The article payload registered under its short id in links.json, which the
    site's /a/<id> Pages function reads to star the article. `image` (an og:image
    URL, optional) lets the site pre-fill the newsletter image."""
    payload = {
        "url": a.get("link") or a["url"],
        "title": a["title"],
        "summary": a["summary"],
        "category": a.get("category", "market"),
        "story_key": a.get("story_key", ""),
        "month": month,
    }
    if image:
        payload["image"] = image
    return payload


def save_links(new_map):
    """Merge {id: payload} into monthly/links.json (committed by the workflow) so
    each short /a/<id> link resolves. Pruned to the most recent entries to keep
    the file small."""
    if not new_map:
        return
    MONTHLY_DIR.mkdir(exist_ok=True)
    data = load_json(LINKS_FILE, {})
    if not isinstance(data, dict):
        data = {}
    data.update(new_map)
    if len(data) > 300:
        data = dict(list(data.items())[-300:])
    LINKS_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"  ✓ links.json updated ({len(data)} short links tracked)")


DOCTOR_TOKENS_FILE = MONTHLY_DIR / "doctor-tokens.json"
ZERO_STREAK_FILE = MONTHLY_DIR / "zero-streak.json"


def bump_zero_streak(reset=False):
    """Count consecutive runs that sent nothing (reset when articles are sent)."""
    data = load_json(ZERO_STREAK_FILE, {})
    n = 0 if reset else int(data.get("count", 0) if isinstance(data, dict) else 0) + 1
    if reset and not (isinstance(data, dict) and data.get("count")):
        return 0   # already zero: avoid a needless file change/commit
    MONTHLY_DIR.mkdir(exist_ok=True)
    ZERO_STREAK_FILE.write_text(json.dumps({"count": n, "updated_at": datetime.now(timezone.utc).isoformat()},
                                           indent=2), encoding="utf-8")
    return n


def notify_nothing_sent(n_candidates):
    """A run that sends nothing posts a short note with a one-time "check & fix"
    link. Tapping it starts the Brief doctor workflow (via the site's /fix/<token>
    function), which diagnoses, fixes if needed, re-runs and replies on WhatsApp."""
    import secrets
    token = secrets.token_hex(16)
    data = load_json(DOCTOR_TOKENS_FILE, {})
    if not isinstance(data, dict):
        data = {}
    cutoff = datetime.now(timezone.utc) - timedelta(days=7)
    data = {k: v for k, v in data.items()
            if isinstance(v, dict) and _parse_dt(v.get("created_at", ""), cutoff) >= cutoff}
    data[token] = {"created_at": datetime.now(timezone.utc).isoformat(),
                   "run_id": os.environ.get("GITHUB_RUN_ID", ""),
                   "candidates": n_candidates}
    MONTHLY_DIR.mkdir(exist_ok=True)
    DOCTOR_TOKENS_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    send_whatsapp(
        "🔎 בריצה הזו לא נמצאו כתבות לשליחה "
        f"(נבדקו {n_candidates} כתבות).\n"
        "אם זה נראה לא סביר — בדיקה ותיקון אוטומטי:\n"
        f"{PAGES_ADD_BASE}/fix/{token}"
    )


def format_article(a, add_url=""):
    # One WhatsApp message per article: bold title, link, 2-line summary, and
    # (if configured) a tap-to-add-to-newsletter link.
    body = (
        f"📌 *{a['title']}*\n"
        f"🔗 {strip_tracking(a.get('link') or a['url'])}\n\n"
        f"{a['summary']}"
    )[:18000]  # leave room for the add-link; stay under Green API's 20k limit
    if add_url:
        body += f"\n\n➕ הוספה לניוז החודשי:\n{add_url}"
    return body


# ----- 5. send via Green API ----------------------------------------------
# Green API host. The generic host (api.green-api.com) became unreliable from
# the runners (connection errors); each instance has a DEDICATED host shown as
# apiUrl in the console, e.g. https://7107.api.greenapi.com (greenapi.com, no
# hyphen). We try the dedicated host first and fall back to the generic one, and
# remember whichever answered so sending reuses it. Override via GREEN_API_HOST.
_GREEN_BASE = None  # resolved at runtime by whatsapp_state()


def _green_hosts():
    inst = os.environ.get("GREEN_API_INSTANCE", "")
    hosts = []
    override = os.environ.get("GREEN_API_HOST", "").strip().rstrip("/")
    if override:
        hosts.append(override)
    if inst[:4].isdigit():
        hosts.append(f"https://{inst[:4]}.api.greenapi.com")
    hosts.append("https://api.green-api.com")
    seen, out = set(), []
    for h in hosts:
        if h not in seen:
            seen.add(h)
            out.append(h)
    return out


def send_whatsapp(text):
    instance = os.environ["GREEN_API_INSTANCE"]
    token = os.environ["GREEN_API_TOKEN"]
    chat_id = os.environ["GREEN_API_CHAT_ID"]
    base = _GREEN_BASE or _green_hosts()[0]
    url = f"{base}/waInstance{instance}/sendMessage/{token}"
    resp = requests.post(url, json={"chatId": chat_id, "message": text}, timeout=60)
    if resp.status_code != 200:
        log(f"  ✗ Green API error {resp.status_code}: {resp.text[:500]}")
        resp.raise_for_status()
    log("  ✓ WhatsApp message sent")
    try:
        return str(resp.json().get("idMessage", "") or "")
    except Exception:  # noqa: BLE001
        return ""


def whatsapp_state():
    """Green API instance state ('authorized' when the WhatsApp link is live).
    A cheap status GET — NOT an Anthropic call, so it costs nothing. Used to fail
    fast BEFORE the paid Claude call on days the instance is disconnected (when
    messages would silently queue undelivered anyway). Tries the dedicated host
    first, then the generic one, and remembers the host that answered."""
    global _GREEN_BASE
    instance = os.environ["GREEN_API_INSTANCE"]
    token = os.environ["GREEN_API_TOKEN"]
    last = "unknown"
    for base in _green_hosts():
        url = f"{base}/waInstance{instance}/getStateInstance/{token}"
        try:
            r = requests.get(url, timeout=30)
            if not r.ok:
                last = f"HTTP {r.status_code}"
                continue
            _GREEN_BASE = base  # this host answered — reuse it for sending
            return str(r.json().get("stateInstance", "") or "unknown")
        except Exception as e:  # noqa: BLE001
            last = f"error: {str(e)[:80]}"
            continue
    return last


# ----- 6. memory -----------------------------------------------------------
def update_memory(sent, new_articles):
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=MEMORY_DAYS)
    kept = []
    for item in sent:
        try:
            ts = datetime.fromisoformat(item["sent_at"])
        except (KeyError, ValueError):
            ts = now
        if ts >= cutoff:
            kept.append(item)
    for a in new_articles:
        kept.append({
            "url": a["url"],
            "story_key": a.get("story_key", ""),
            "title": a["title"],
            "sent_at": now.isoformat(),
        })
    SENT_FILE.write_text(json.dumps(kept, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"  ✓ memory updated ({len(kept)} stories tracked)")


def _norm(s):
    """Lowercase, ASCII-alphanumeric only — for comparing story keys / titles."""
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def dedupe_selected(selected, sent):
    """Deterministic safety net for when the model doesn't collapse the same
    story from two sources. WITHIN this run: drop repeats by story_key, by
    normalized title, or by URL. ACROSS runs: also drop a story whose normalized
    title exactly matches one already sent (a re-posted wire story). A genuinely
    new development keeps a new headline, so it survives (different normalized
    title) — this doesn't override the model's 'major development' judgement,
    which works off story_key, not the exact headline.
    Returns (kept, dropped) where dropped is a list of (article, reason)."""
    sent_titles = {_norm(s.get("title", "")) for s in sent if s.get("title")}
    seen_keys, seen_titles, seen_urls = set(), set(), set()
    kept, dropped = [], []
    for a in selected:
        k = _norm(a.get("story_key", ""))
        t = _norm(a.get("title", ""))
        u = (a.get("url", "") or "").strip()
        if t and t in sent_titles:
            dropped.append((a, "already sent (same headline)"))
            continue
        if (k and k in seen_keys) or (t and t in seen_titles) or (u and u in seen_urls):
            dropped.append((a, "duplicate in this run"))
            continue
        if k:
            seen_keys.add(k)
        if t:
            seen_titles.add(t)
        if u:
            seen_urls.add(u)
        kept.append(a)
    return kept, dropped


def main():
    sources = load_json(SOURCES_FILE, []) + methodology_sources()
    sent = load_json(SENT_FILE, [])

    log("① Collecting candidates from feeds...")
    candidates = collect_candidates(sources)
    candidates = drop_known_urls(candidates, sent)
    candidates = number_candidates(candidates)
    log(f"   → {len(candidates)} candidate article(s) after URL dedup\n")

    if DRY_RUN:
        log("DRY_RUN — feeds only, no Claude call, no WhatsApp. Candidates:")
        for c in candidates:
            log(f"   • [{c['source']}] {c['title'][:90]}")
        log("\n✅ Dry run done.")
        return

    # Fail fast BEFORE the paid Claude call if WhatsApp can't actually deliver.
    # (NO_SEND is a filter-only diagnostic, so it skips this.) A disconnected
    # instance accepts messages into a queue and returns "success" but delivers
    # nothing — so we stop here with a clear error, which fails the workflow and
    # triggers GitHub's automatic failure email to the repo owner.
    if not NO_SEND:
        st = whatsapp_state()
        # 'starting' (and other transient states) resolve to 'authorized' within
        # a minute or so after a reconnect/reboot — poll a few times before
        # giving up. A definitive 'notAuthorized'/'blocked' fails fast, since
        # waiting won't help (it needs a re-link / payment).
        _tries = 0
        while st != "authorized" and st not in ("notAuthorized", "blocked") and _tries < 6:
            log(f"  ⏳ WhatsApp instance is '{st}' — waiting to become authorized… ({_tries + 1}/6)")
            time.sleep(15)
            st = whatsapp_state()
            _tries += 1
        if st != "authorized":
            log(f"✗ WhatsApp instance is '{st}', not 'authorized' — messages would NOT be")
            log("  delivered. Re-link it in the Green API console (scan the QR), then re-run.")
            log("  (Stopped before the Claude call to avoid wasting tokens.)")
            sys.exit(1)
        log("  ✓ WhatsApp instance authorized\n")

    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        log("✗ ANTHROPIC_API_KEY is not set — add it as a GitHub Secret.")
        sys.exit(1)

    if not candidates:
        log("No candidates at all — nothing to judge.")
        result = {"selected": []}
    else:
        log("② Asking Claude to select the strategic articles (single filter)...")
        result = judge(candidates, sent, api_key)

    selected = resolve_ids(result["selected"], candidates)
    if not DRY_RUN and not NO_SEND:
        save_near_misses(result.get("shortlist") or [], candidates, selected)
    selected, deduped = dedupe_selected(selected, sent)
    if deduped:
        log(f"   ⊘ dropped {len(deduped)} duplicate(s) (same story / already sent):")
        for a, why in deduped:
            log(f"      - {why}: {a.get('title', '')[:70]}  [{a.get('story_key', '')}]")
    # Quiet day: nothing met the bar, so the group would see silence and think
    # something broke. Ask once more, over the shortlist only, for the single
    # strongest NEW story (never a repeat of something already sent).
    if not selected and candidates and result.get("shortlist") and not DRY_RUN:
        ids = {int(x.get("id")) for x in result["shortlist"] if str(x.get("id", "")).isdigit()}
        pool = [c for c in candidates if c.get("id") in ids]
        if pool:
            log(f"② b Quiet day — asking for the single strongest new story among {len(pool)} shortlisted...")
            r2 = judge(pool, sent, api_key, extra=QUIET_DAY_BLOCK)
            sel2, dd2 = dedupe_selected(resolve_ids(r2["selected"], pool), sent)
            for a, why in dd2:
                log(f"      - quiet-day pick dropped ({why}): {a.get('title', '')[:70]}")
            selected = sel2[:1]
    if len(selected) > MAX_ARTICLES:
        log(f"   ↳ capping {len(selected)} → {MAX_ARTICLES} (safety valve)")
        selected = selected[:MAX_ARTICLES]
    log(f"   → {len(selected)} selected (→ WhatsApp)\n")

    if selected:
        log("③ Selected:")
        for a in selected:
            log(f"   • [{a.get('category', '?')}] {a['title']}  [{a.get('story_key', '')}]")

    if NO_SEND:
        log("\nNO_SEND — skipping WhatsApp and memory (diagnostic only).")
        return

    # Tell the workflow how many articles went out (its last step emails on zero).
    try:
        Path("/tmp/brief_sent_count").write_text(str(len(selected)))
    except OSError:
        pass

    if not selected:
        log("☕ No strategic news this run.")
        if TEST_MODE:
            log("   (TEST_MODE) sending heartbeat.")
            send_whatsapp("✅ בדיקת F&B Brief: הצינור עובד מקצה לקצה. אין כתבות אסטרטגיות כרגע ☕")
        else:
            # One empty run is normal; two in a row (a full day: morning + evening)
            # is odd, so only then post the check-and-fix link — and again after
            # every further empty day while it lasts.
            streak = bump_zero_streak()
            log(f"   empty runs in a row: {streak}")
            if streak >= 2 and streak % 2 == 0:
                notify_nothing_sent(len(candidates))
        log("\n✅ Done.")
        return

    log(f"\n④ Sending {len(selected)} separate WhatsApp message(s)...")
    now = datetime.now(timezone.utc)
    month = current_month()   # active month the add-link will file the article under

    # Register each article's payload under a short id and build the short link
    # BEFORE sending, then persist links.json so the /a/<id> function resolves.
    links = {}
    add_urls = []
    for a in selected:
        # The publisher's own URL (decoded from Google News links) is what the
        # message, the newsletter and the og:image use; a["url"] stays the feed
        # URL so the sent-memory still matches future feed candidates.
        a["link"] = publisher_url(a["url"])
        # Best-effort og:image so the site can pre-fill the newsletter image
        # (failures just fall back to a manual upload in the wizard).
        og_image = fetch_og_image(a["link"])
        lid = link_id(a["url"], month)
        links[lid] = build_add_payload(a, month, og_image)
        add_urls.append(f"{PAGES_ADD_BASE}/a/{lid}")
    save_links(links)

    msgmap = {}
    for i, a in enumerate(selected):
        if i:
            time.sleep(2)   # pace messages so Green API keeps order / avoids rate limits
        mid = send_whatsapp(format_article(a, add_urls[i]))
        if mid:
            msgmap[mid] = {
                "url": a.get("link") or a["url"],
                "title": a["title"],
                "summary": a["summary"],
                "story_key": a.get("story_key", ""),
                "category": a.get("category", "market"),
                "sent_at": now.isoformat(),
            }
    save_msgmap(msgmap)
    update_memory(sent, selected)
    bump_zero_streak(reset=True)
    log("\n✅ Done.")


if __name__ == "__main__":
    try:
        main()
    except CreditsExhausted:
        log("✗ Anthropic credits exhausted — telling the group so they can top up.")
        if not DRY_RUN and not NO_SEND:
            try:
                send_whatsapp(CREDITS_MSG)
            except Exception as e:  # noqa: BLE001
                log(f"  ✗ could not send the credits notice: {e}")
        sys.exit(1)
