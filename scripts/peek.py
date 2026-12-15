"""Print a short view of a fetched run: python scripts/peek.py <label> [factory|world|deliveries|orders|events|convo] [n]"""
import glob
import json
import sys
from pathlib import Path

base = Path(__file__).resolve().parent.parent / "runs" / sys.argv[1]
what = sys.argv[2] if len(sys.argv) > 2 else "deliveries"
n = int(sys.argv[3]) if len(sys.argv) > 3 else 60


def jl(pattern):
    for f in glob.glob(str(base / pattern)):
        for line in open(f, encoding="utf-8"):
            yield json.loads(line)


if what in ("factory", "world"):
    for r in list(jl(f"deliveries/*/{what}_calls.jsonl"))[-n:]:
        out = r.get("result") if "result" in r else r.get("error") or r.get("names")
        print(r.get("request_id"), r.get("op"), r.get("tool"), json.dumps(r.get("args"), default=str)[:200], "->",
              json.dumps(out, default=str)[:600])
elif what == "deliveries":
    for r in list(jl("deliveries/*/deliveries.jsonl"))[-n:]:
        print(r.get("virtual_now"), r.get("kind"), r.get("request_id"), r.get("status"), r.get("served_by_version"),
              r.get("ms"), (r.get("summary") or "")[:200])
elif what == "convo":
    for r in jl("conversations/*.jsonl"):
        print(json.dumps(r, default=str)[:1500])
else:
    d = json.load(open(base / "store_dump.json", encoding="utf-8"))
    if what == "orders":
        for o in d["orders"]:
            print(o["order_id"], o["kind"], o["state"], o["stage"], str(o["note"])[:300])
        print(d["router"])
    else:
        for e in d["events"][-n:]:
            print(e["kind"], json.dumps(e["data"], default=str)[:400])
