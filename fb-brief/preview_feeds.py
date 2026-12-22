#!/usr/bin/env python3
"""One-off: preview the last 14 days of candidate feeds (titles only)."""
import feedparser, requests, time
from urllib.parse import quote
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/126 Safari/537.36"}
def g(q, hl="en-US", gl="US", ceid="US:en"): return f"https://news.google.com/rss/search?q={quote(q + ' when:14d')}&hl={hl}&gl={gl}&ceid={ceid}"
BR = ("pt-BR", "BR", "BR:pt-419")
feeds = {
 "VALOR (Brazil business daily)": g('site:valor.globo.com (alimentos OR bebidas OR supermercado OR atacarejo OR varejo OR café OR aquisição OR consumo)', *BR),
 "EXAME (current)": g('site:exame.com (supermercado OR atacarejo OR alimentos OR bebidas OR chocolate OR "indústria de alimentos" OR "preço do café")', *BR),
 "WATER BARS (industry)": g('("water purifier" OR "water dispenser" OR "water bar" OR "point-of-use water" OR "drinking water system") (Culligan OR Brita OR Tami4 OR "Strauss Water" OR Xiaomi OR Midea OR Coway OR Waterlogic OR "Zip Water" OR "Primo Brands" OR Bevi OR Angel OR Haier OR acquisition OR launch OR sales) -"market size" -CAGR -"market report" -forecast'),
}
for name, url in feeds.items():
    time.sleep(2)
    r = requests.get(url, headers=UA, timeout=20)
    f = feedparser.parse(r.content)
    print(f"\n===== {name}: {len(f.entries)} items (HTTP {r.status_code})")
    for e in f.entries[:25]:
        print("  -", e.get("published", "")[5:16], "|", e.get("title", "")[:120])
