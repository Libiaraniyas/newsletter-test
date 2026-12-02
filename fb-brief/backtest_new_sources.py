#!/usr/bin/env python3
"""One-off backtest: what would the NEW Brazil/Poland/Romania sources have
surfaced in a past month? Read-only — no WhatsApp, no memory, no pool writes.

For each week of the month it re-queries the new Google News feeds with
after:/before: date operators, runs the SAME selection filter (brief.judge),
and prints the picks. Stories picked in earlier weeks are passed as
ALREADY_SENT so the month isn't double-counted.
"""
import json, os, sys, time
from datetime import date, timedelta
from urllib.parse import urlsplit, parse_qs, quote, urlencode
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import brief  # noqa: E402  (reuses RULES / judge / helpers; main() is not run)
import feedparser, requests  # noqa: E402

START = date.fromisoformat(os.environ.get("BT_START", "2026-11-01"))
END = date.fromisoformat(os.environ.get("BT_END", "2026-12-01"))   # exclusive
PER_SOURCE_WEEK = int(os.environ.get("BT_CAP", "8"))   # same cap as production
NEW_PREFIXES = ("Mercado&Consumo", "Brazil Journal", "Exame", "Coffee Brazil",
                "portalspozywczy", "Wiadomości Handlowe", "Ziarul Financiar", "Magazinul Progresiv")

def windowed(url, a, b):
    parts = urlsplit(url)
    qs = {k: v[0] for k, v in parse_qs(parts.query).items()}
    qs["q"] = f'{qs["q"]} after:{a.isoformat()} before:{b.isoformat()}'
    return f"{parts.scheme}://{parts.netloc}{parts.path}?{urlencode(qs, quote_via=quote)}"

def fetch(name, url):
    time.sleep(brief.GN_PAUSE)
    r = requests.get(url, headers={"User-Agent": brief.USER_AGENT}, timeout=brief.FEED_TIMEOUT)
    if r.status_code == 429:
        time.sleep(brief.GN_RETRY_WAIT)
        r = requests.get(url, headers={"User-Agent": brief.USER_AGENT}, timeout=brief.FEED_TIMEOUT)
    r.raise_for_status()
    out = []
    for e in feedparser.parse(r.content).entries[:PER_SOURCE_WEEK]:
        out.append({"source": name, "title": brief.strip_html(e.get("title", "")),
                    "summary": brief.strip_html(e.get("summary", ""))[:400],
                    "url": e.get("link", "")})
    return out

def debug_call(cands, picked, key):
    prompt = (brief.RULES + brief.taste_block() + "\n\nALREADY_SENT (do not repeat these stories):\n"
              + json.dumps(picked, ensure_ascii=False) + "\n\nCANDIDATES (choose from these only; copy URLs exactly):\n"
              + json.dumps(cands, ensure_ascii=False, indent=2))
    body = {"model": brief.CLAUDE_MODEL, "max_tokens": 5000, "tools": [brief.SUBMIT_TOOL],
            "tool_choice": {"type": "tool", "name": "submit_selection"},
            "messages": [{"role": "user", "content": prompt}]}
    r = requests.post("https://api.anthropic.com/v1/messages", json=body, timeout=180,
                      headers={"x-api-key": key, "anthropic-version": brief.ANTHROPIC_VERSION, "content-type": "application/json"})
    d = r.json()
    return json.dumps({"status": r.status_code, "stop": d.get("stop_reason"), "usage": d.get("usage"),
                       "content": d.get("content")}, ensure_ascii=False)[:3000]

SOFT = """

CALIBRATION FOR THE FOCUS MARKETS (Brazil, Poland, Romania):
  For these three markets the bar is: "would a strategist who covers this
  country's food market want to know this today?" A concrete LOCAL story
  qualifies even if it is not global-scale:
  - a deal / acquisition / divestment of any meaningful size in food, drinks or
    food retail;
  - a leading retailer's or food/drink brand's results, store expansion or
    closures, price cuts, or strategy shift;
  - official food-price, food-retail-sales or consumer-confidence data;
  - food regulation (sugar / "sin" taxes, levies, margin caps, deposit systems);
  - signs of intense competition, or damage to local agriculture;
  - coffee harvest, export or price news for Brazil.
  Still REJECT for these markets: routine product launches, PR, lifestyle,
  health / diet tips, opinion columns, and non-food retail (fashion,
  electronics, malls, real estate).
"""

def main():
    key = os.environ["ANTHROPIC_API_KEY"]
    sources = [s for s in json.loads((Path(__file__).parent / "sources.json").read_text(encoding="utf-8"))
               if s["name"].startswith(NEW_PREFIXES)]
    print(f"Backtest {START} → {END} on {len(sources)} new sources\n")
    picked, total_cands = [], 0
    picked_soft, soft_total = [], [0]
    a = START
    while a < END:
        b = min(a + timedelta(days=int(os.environ.get("BT_DAYS", "2"))), END)   # ~production window
        cands, seen = [], set()
        for s in sources:
            try:
                items = fetch(s["name"], windowed(s["url"], a, b))
            except Exception as ex:  # noqa: BLE001
                print(f"  ⚠️ {s['name']}: {ex}")
                continue
            items = [i for i in items if i["url"] not in seen]
            seen.update(i["url"] for i in items)
            print(f"  {s['name']}: {len(items)}")
            cands += items
        total_cands += len(cands)
        for kw in ("abka", "Napolact", "Maguary", "Carlsberg", "Couche", "kofein", "Britvic", "Dino", "Assa"):
            hits = [c["title"][:100] for c in cands if kw.lower() in c["title"].lower()]
            if hits:
                print(f"  [diag] '{kw}' in candidates: {hits[:3]}")
        if os.environ.get("BT_DEBUG"):
            raw = debug_call(cands, picked, key)
            print("  [diag] raw:", raw)
        src_by_url_pre = {c["url"]: c["source"] for c in cands}
        cands = brief.number_candidates(cands)
        base_rules = brief.RULES
        res = brief.judge(cands, picked, key) if cands else {"selected": []}
        sel = brief.resolve_ids(res.get("selected", []), cands)
        brief.RULES = base_rules + SOFT
        res2 = brief.judge(cands, picked_soft, key) if cands else {"selected": []}
        brief.RULES = base_rules
        sel2 = brief.resolve_ids(res2.get("selected", []), cands)
        base_urls = {i["url"] for i in sel}
        extra = [i for i in sel2 if i["url"] not in base_urls]
        lost = [i for i in sel if i["url"] not in {j["url"] for j in sel2}]
        soft_total[0] += len(sel2)
        picked_soft += [{"story_key": i.get("story_key", ""), "title": i.get("title", "")} for i in sel2]
        print(f"  SOFT: {len(sel2)} selected (+{len(extra)} new, -{len(lost)} dropped vs base)")
        for it in extra:
            print(f"  + SOFT-ONLY [{it.get('category','')}] {it.get('title','')}\n"
                  f"      {it.get('summary','')}\n      ({src_by_url_pre.get(it['url'], '?')})")
        for it in lost:
            print(f"  - BASE-ONLY {it.get('title','')}")
        src_by_url = {c["url"]: c["source"] for c in cands}
        print(f"\n=== {a} → {b}: {len(cands)} candidates, {len(sel)} selected ===")
        for it in sel:
            print(f"  • [{it.get('category','')}] {it.get('title','')}\n"
                  f"    {it.get('summary','')}\n    ({src_by_url.get(it.get('url'), '?')})")
        picked += [{"story_key": i.get("story_key", ""), "title": i.get("title", "")} for i in sel]
        print()
        a = b
    print(f"TOTAL: {total_cands} candidates → base {len(picked)} selected, soft {soft_total[0]} selected")

if __name__ == "__main__":
    main()
