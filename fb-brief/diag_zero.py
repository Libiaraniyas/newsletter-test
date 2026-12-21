#!/usr/bin/env python3
"""One-off: why does selection return 0? Same candidates, vary memory/taste."""
import json, os, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import brief
key = os.environ["ANTHROPIC_API_KEY"]
sources = json.loads((Path(__file__).parent / "sources.json").read_text(encoding="utf-8"))
sent = brief.load_json(brief.MEMORY_FILE if hasattr(brief, "MEMORY_FILE") else Path(__file__).parent / "sent.json", [])
c = brief.number_candidates(brief.drop_known_urls(brief.collect_candidates(sources), sent))
print("candidates", len(c), "memory", len(sent))
def run(tag, s):
    r = brief.resolve_ids(brief.judge(c, s, key).get("selected", []), c)
    print(f"\n== {tag}: {len(r)} picked")
    for x in r: print("   -", x["title"][:100])
run("E memory without 2026-12-18", [x for x in sent if not x.get("sent_at","").startswith("2026-12-18")])
run("F only 2026-12-18 items", [x for x in sent if x.get("sent_at","").startswith("2026-12-18")])
run("G memory titles only up to 2026-12-10", [x for x in sent if x.get("sent_at","") < "2026-12-11"])
