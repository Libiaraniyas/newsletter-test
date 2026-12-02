#!/usr/bin/env python3
"""One-off: check every link in a month's selection (status, final URL, <title>)."""
import json, re, sys, html
from pathlib import Path
import requests
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36",
      "Accept-Language": "en,pl;q=0.8,ro;q=0.7,pt;q=0.6,he;q=0.5"}
sel = json.loads((Path(__file__).parent / "monthly" / f"selection-{sys.argv[1]}.json").read_text(encoding="utf-8"))
for a in sel["added"]:
    try:
        r = requests.get(a["url"], headers=UA, timeout=25, allow_redirects=True)
        t = re.search(r"<title[^>]*>(.*?)</title>", r.text, re.S | re.I)
        t = html.unescape(t.group(1)).strip()[:90] if t else ""
        same = "" if r.url.rstrip("/") == a["url"].rstrip("/") else f" → {r.url}"
        print(f"{r.status_code}\t{a['title'][:50]}\t| {t}{same}")
    except Exception as e:  # noqa: BLE001
        print(f"ERR\t{a['title'][:50]}\t| {e}")
