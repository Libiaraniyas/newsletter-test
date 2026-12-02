#!/usr/bin/env python3
"""Read-only experiment: single selection call vs. split by region (global vs.
Brazil/Poland/Romania), each run twice per window to measure consistency.
No WhatsApp, no memory, no repo writes. Prints one 'PICK\t{json}' line per pick."""
import json, os, sys, time
from datetime import date, timedelta
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import brief  # noqa: E402
from backtest_new_sources import windowed, fetch  # noqa: E402

START = date.fromisoformat(os.environ.get("BT_START", "2026-11-01"))
END = date.fromisoformat(os.environ.get("BT_END", "2026-12-01"))
DAYS = int(os.environ.get("BT_DAYS", "2"))
FOCUS = ("Mercado&Consumo", "Brazil Journal", "Exame", "Coffee Brazil",
         "portalspozywczy", "Wiadomości Handlowe", "Ziarul Financiar", "Magazinul Progresiv")

def run(cands, key):
    c = brief.number_candidates(cands)
    if not c:
        return []
    return brief.resolve_ids(brief.judge(c, [], key).get("selected", []), c)

def main():
    key = os.environ["ANTHROPIC_API_KEY"]
    srcs = [s for s in json.loads((Path(__file__).parent / "sources.json").read_text(encoding="utf-8"))
            if "news.google.com" in s["url"]]
    stats = {"single": [0, 0, 0], "split": [0, 0, 0]}   # picks A, picks B, overlap
    a = START
    while a < END:
        b = min(a + timedelta(days=DAYS), END)
        glob, foc, seen = [], [], set()
        for s in srcs:
            try:
                items = fetch(s["name"], windowed(s["url"], a, b))[: int(s.get("max", 8))]
            except Exception as ex:  # noqa: BLE001
                print(f"  ⚠️ {s['name']}: {ex}"); continue
            items = [i for i in items if i["url"] not in seen]
            seen.update(i["url"] for i in items)
            (foc if s["name"].startswith(FOCUS) else glob).extend(items)
        src = {i["url"]: i["source"] for i in glob + foc}
        res = {}
        for tag in ("A", "B"):
            res[("single", tag)] = run(glob + foc, key)
            res[("split", tag)] = run(glob, key) + run(foc, key)
        line = f"=== {a} → {b}: {len(glob)} global + {len(foc)} focus candidates"
        for m in ("single", "split"):
            ua = {i["url"] for i in res[(m, "A")]}; ub = {i["url"] for i in res[(m, "B")]}
            stats[m][0] += len(ua); stats[m][1] += len(ub); stats[m][2] += len(ua & ub)
            line += f" | {m}: A={len(ua)} B={len(ub)} both={len(ua & ub)}"
            for tag in ("A", "B"):
                for it in res[(m, tag)]:
                    print("PICK\t" + json.dumps(dict(it, method=m, run=tag, window=str(a),
                                                     source=src.get(it["url"], "?")), ensure_ascii=False))
        print(line)
        a = b
    for m, (x, y, z) in stats.items():
        union = x + y - z
        print(f"SUMMARY {m}: runA={x} runB={y} in-both={z} union={union} consistency={z / union if union else 0:.0%}")

if __name__ == "__main__":
    main()
