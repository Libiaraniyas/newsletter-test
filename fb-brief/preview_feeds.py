#!/usr/bin/env python3
"""One-off: preview the last 14 days of candidate feeds (titles only)."""
import feedparser, requests, time
from urllib.parse import quote
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/126 Safari/537.36"}
def g(q, hl="en-US", gl="US", ceid="US:en"): return f"https://news.google.com/rss/search?q={quote(q + ' when:14d')}&hl={hl}&gl={gl}&ceid={ceid}"
BR = ("pt-BR", "BR", "BR:pt-419")
feeds = {
 "WATER BIZ (business news)": g('("water purifier" OR "water dispenser" OR "water filtration" OR "point-of-use water" OR "bottleless water cooler") (acquisition OR acquires OR merger OR revenue OR sales OR "market share" OR IPO OR investment OR expands OR partnership) -"market size" -CAGR -"market report" -forecast -review'),
 "WATER TRADE (wqpmag + watertechonline)": g('site:wqpmag.com OR site:watertechonline.com'),
 "WATER BRANDS (Culligan/Brita/Coway/Waterlogic/Zip/Primo/Bevi)": g('(Culligan OR Brita OR Coway OR Waterlogic OR "Zip Water" OR "Primo Brands" OR Bevi OR Elkay OR "Strauss Water") -review -deal -sale -"Black Friday"'),
}
for name, url in feeds.items():
    time.sleep(2)
    r = requests.get(url, headers=UA, timeout=20)
    f = feedparser.parse(r.content)
    print(f"\n===== {name}: {len(f.entries)} items (HTTP {r.status_code})")
    for e in f.entries[:25]:
        print("  -", e.get("published", "")[5:16], "|", e.get("title", "")[:120])
