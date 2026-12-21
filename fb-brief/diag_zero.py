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
run("A production memory + taste", sent)
run("B no memory", [])
orig = brief.taste_block
brief.taste_block = lambda limit=45: ""
run("C production memory, no taste", sent)
brief.taste_block = orig
run("D memory last 7 days only", [x for x in sent if x.get("sent_at","") >= "2026-12-14"])
