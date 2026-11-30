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
PER_SOURCE_WEEK = int(os.environ.get("BT_CAP", "25"))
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

def main():
    key = os.environ["ANTHROPIC_API_KEY"]
    sources = [s for s in json.loads((Path(__file__).parent / "sources.json").read_text(encoding="utf-8"))
               if s["name"].startswith(NEW_PREFIXES)]
    print(f"Backtest {START} → {END} on {len(sources)} new sources\n")
    picked, total_cands = [], 0
    a = START
    while a < END:
        b = min(a + timedelta(days=7), END)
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
        res = brief.judge(cands, picked, key) if cands else {"selected": []}
        sel = res.get("selected", [])
        src_by_url = {c["url"]: c["source"] for c in cands}
        print(f"\n=== Week {a} → {b}: {len(cands)} candidates, {len(sel)} selected ===")
        for it in sel:
            print(f"  • [{it.get('category','')}] {it.get('title','')}\n"
                  f"    {it.get('summary','')}\n    ({src_by_url.get(it.get('url'), '?')})")
        picked += [{"story_key": i.get("story_key", ""), "title": i.get("title", "")} for i in sel]
        print()
        a = b
    print(f"TOTAL: {total_cands} candidates → {len(picked)} selected")

if __name__ == "__main__":
    main()
