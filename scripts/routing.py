"""How each model did in each role, from the model-call logs alone: python scripts/routing.py evidence/rehearsals/*/model-calls.jsonl

"cancelled" is a second model that was started because the first was slow, and lost. Its tokens are unknown and not counted.
"""
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

g = defaultdict(list)
for f in sys.argv[1:]:
    for line in Path(f).read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        g[r["role"], r["model"].split("/")[-1], {True: "yes", False: "no"}.get(r.get("think"), "not logged")].append(r)
print("| Role | Model | Thinks | Calls | Good | Failed | Cancelled | Middle seconds | Middle tokens out |\n|---|---|---|---|---|---|---|---|---|")
for (role, model, think), rs in sorted(g.items(), key=lambda x: (x[0][0], -len(x[1]))):
    ok = [r for r in rs if r["outcome"] == "ok"]
    off = sum(r["outcome"] == "cancelled" for r in rs)
    mid = lambda k: f"{statistics.median(r[k] for r in ok):,.0f}" if ok else "-"
    print(f"| {role} | {model} | {think} | {len(rs)} | {len(ok)} | {len(rs) - len(ok) - off} | {off} | {mid('seconds')} | {mid('tokens_out')} |")
