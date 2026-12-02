#!/usr/bin/env python3
"""One-off: for a month's selection, turn Google News article links into the
original publisher URL (via googlenewsdecoder), then fill the og:image from the
real page. Updates 'added' and 'starred' consistently. Failures are skipped."""
import json, sys, time
from pathlib import Path
from googlenewsdecoder import gnewsdecoder
sys.path.insert(0, str(Path(__file__).parent))
from backfill_images import resolve_image  # noqa: E402

month = sys.argv[1]
p = Path(__file__).parent / "monthly" / f"selection-{month}.json"
sel = json.loads(p.read_text(encoding="utf-8"))
fixed = imgs = 0
for a in sel.get("added", []):
    old = a.get("url", "")
    if "news.google.com" in old:
        try:
            r = gnewsdecoder(old, interval=1)
            if r.get("status") and r.get("decoded_url"):
                a["url"] = r["decoded_url"]
                sel["starred"] = [a["url"] if u == old else u for u in sel.get("starred", [])]
                for k in list(sel.get("category_overrides", {})):
                    if k == old:
                        sel["category_overrides"][a["url"]] = sel["category_overrides"].pop(k)
                fixed += 1
                print("✓ url  ", a["url"][:110])
            else:
                print("✗ url  ", a.get("title", "")[:70], r.get("message", ""))
        except Exception as e:  # noqa: BLE001
            print("✗ url  ", a.get("title", "")[:70], e)
        time.sleep(1)
    if not a.get("image") and "news.google.com" not in a["url"]:
        try:
            img = resolve_image(a["url"])
        except Exception:  # noqa: BLE001
            img = ""
        if img:
            a["image"] = img; imgs += 1
            print("  ✓ img", img[:100])
        else:
            print("  ✗ img", a.get("title", "")[:70])
p.write_text(json.dumps(sel, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"done: {fixed} links resolved, {imgs} images filled, "
      f"{sum(1 for a in sel['added'] if a.get('image'))}/{len(sel['added'])} have images")
