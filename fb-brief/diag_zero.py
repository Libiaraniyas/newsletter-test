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
d18 = [x for x in sent if x.get("sent_at", "").startswith("2026-12-18")]
nap = [x for x in d18 if "Ignore" in x.get("title", "")]
run("H only the 'Ignore Romanian Farmers' item", nap)
run("I Dec-18 items minus that one", [x for x in d18 if x not in nap])
run("J full memory minus that one", [x for x in sent if x not in nap])
