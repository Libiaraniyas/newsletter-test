#!/usr/bin/env python3
"""One-off check of the send-time path: Google News link -> publisher URL -> og:image."""
import sys, json
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import brief
links = json.loads((Path(__file__).parent / "monthly" / "links.json").read_text(encoding="utf-8"))
g = [v["url"] for v in links.values() if "news.google.com" in v.get("url", "")][-4:]
for u in g:
    real = brief.publisher_url(u)
    img = brief.fetch_og_image(real)
    print("OK " if img else "NO ", real[:90], "|", img[:80])
