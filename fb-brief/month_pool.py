#!/usr/bin/env python3
"""
One-off / on-demand: build the newsletter site's 'Suggest articles' pool for the
WHOLE current month — everything worth considering for the monthly newsletter
that passed the filter, not only what reached WhatsApp (some days nothing was
sent: outages, quiet days). Reads the feeds with a month-long window, asks the
same filter (in a broader 'monthly pick-list' mode) in batches, and merges the
picks into monthly/suggest-pool-<month>.json. Sends nothing to WhatsApp.
"""
import os
import re
import sys
import json
from datetime import datetime, timezone

os.environ.setdefault("LOOKBACK_HOURS", str(24 * 31))
sys.path.insert(0, os.path.dirname(__file__))
import brief as B  # noqa: E402

BATCH = 140
MONTH_BLOCK = (
    "\n\nMONTHLY PICK-LIST RUN (not the WhatsApp brief): these candidates cover the whole "
    "month. Build a pick-list for the editor of the MONTHLY newsletter: select EVERY "
    "candidate that is a concrete, in-scope development worth considering for it (deals, "
    "regulation or reforms, competitor/retailer moves, notable market or commodity data, "
    "real innovation). Still reject noise (the REJECT list: roundups, opinion, price blips, "
    "PR, market-research reports) and keep only one per story. Skip stories in ALREADY_SENT.\n")


def month_sources(month_start):
    out = []
    only = os.environ.get("ONLY_SOURCES", "").lower()
    for s in B.load_json(B.SOURCES_FILE, []) + B.methodology_sources():
        if only and not any(w.strip() and w.strip() in s["name"].lower() for w in only.split(",")):
            continue
        s = dict(s)
        url = s["url"]
        if "news.google.com/rss/search" in url and "after%3A" not in url:
            url = re.sub(r"(\?q=[^&]*)", lambda m: m.group(1) + "%20after%3A" + month_start, url, count=1)
        s["url"], s["max"] = url, 40
        out.append(s)
    return out


def main():
    key = os.environ["ANTHROPIC_API_KEY"]
    month = B.current_month()
    sent = B.load_json(B.SENT_FILE, [])
    B.log(f"Month pool for {month}")
    cands = B.collect_candidates(month_sources(month + "-01"))
    cands = B.drop_known_urls(cands, sent)
    cands = B.number_candidates(cands)
    B.log(f"   → {len(cands)} candidate(s) for the month\n")
    if os.environ.get("ONLY_SOURCES"):
        for c in cands:
            B.log(f"     · [{c['source'][:22]}] {c['title'][:110]}")

    picks = []
    for i in range(0, len(cands), BATCH):
        chunk = cands[i:i + BATCH]
        B.log(f"② batch {i // BATCH + 1}: {len(chunk)} candidates")
        r = B.judge(chunk, sent, key, extra=MONTH_BLOCK)
        picks += B.resolve_ids(r["selected"], chunk)
    picks, dropped = B.dedupe_selected(picks, sent)
    B.log(f"   → {len(picks)} pick(s) after dedup ({len(dropped)} dropped)")

    path = B.MONTHLY_DIR / f"suggest-pool-{month}.json"
    pool = B.load_json(path, [])
    pool = pool if isinstance(pool, list) else []
    have = {p.get("url") for p in pool} | {p.get("feed_url") for p in pool}
    keys = {p.get("story_key") for p in pool if p.get("story_key")}
    now = datetime.now(timezone.utc).isoformat()
    added = 0
    for a in picks:
        feed = a.get("url", "")
        if feed in have or (a.get("story_key") and a["story_key"] in keys):
            continue
        link = B.publisher_url(feed)
        if link in have:
            continue
        pool.append({
            "url": link, "feed_url": feed, "title": a.get("title", ""),
            "summary": a.get("summary", "")[:300], "source": a.get("source", ""),
            "category": a.get("category") or "market", "story_key": a.get("story_key", ""),
            "reason": "", "image": B.fetch_og_image(link) if added < 30 else "",
            "seen_at": now, "origin": "month-scan",
        })
        have.add(link)
        added += 1
        B.log(f"   + [{a.get('category')}] {a.get('title', '')[:90]}")
    B.MONTHLY_DIR.mkdir(exist_ok=True)
    path.write_text(json.dumps(pool[-300:], ensure_ascii=False, indent=2), encoding="utf-8")
    B.log(f"\n✓ {added} added to {path.name} (pool now {len(pool[-300:])})")


if __name__ == "__main__":
    main()
