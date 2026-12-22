import json, sys
sys.path.insert(0, "fb-brief")
import brief, backfill_images
for u in json.load(open("tools/img-test/urls.json")):
    a = brief.fetch_og_image(u)
    b = backfill_images.resolve_image(u)
    print(("brief:OK " if a else "brief:-- ") + ("backfill:OK " if b else "backfill:-- ") + u[:80])
