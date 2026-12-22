import json, sys
sys.path.insert(0, "fb-brief")
import brief
ok = 0
urls = json.load(open("tools/img-test/urls.json"))
for u in urls:
    a = brief.fetch_og_image(u)
    ok += bool(a)
    print(("OK  " if a else "--  ") + u[:75] + ("  ->  " + a[:70] if a else ""))
print(f"\n{ok}/{len(urls)} images found")
