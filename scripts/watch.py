"""Show a run's deliveries, first reply of each world tool, errors and notable events from its fetched records.
Usage: .venv/Scripts/python scripts/watch.py run2 [only_after_request_id]"""
import glob
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
base = Path(__file__).resolve().parent.parent / "runs" / sys.argv[1]
skip = sys.argv[2] if len(sys.argv) > 2 else None
for f in glob.glob(str(base / "deliveries/*/deliveries.jsonl")):
    for line in open(f, encoding="utf-8"):
        r = json.loads(line)
        if skip:
            skip = None if r["request_id"] == skip else skip
            continue
        print(r["at"][11:19], str(r["virtual_now"])[5:16], r["kind"], r["ms"], r["request_id"], r["status"],
              r["served_by_version"], "|", r["summary"][:170], r.get("note", ""))
seen = set()
for f in glob.glob(str(base / "deliveries/*/world_calls.jsonl")):
    for line in open(f, encoding="utf-8"):
        r = json.loads(line)
        k = r.get("tool")
        if r.get("error") or (k and k not in seen):
            seen.add(k)
            print("CALL", json.dumps(r)[:700])
d = json.load(open(base / "store_dump.json", encoding="utf-8"))
quiet = ("order.shape", "deploy", "switch", "order.rec", "delivery.duplicate", "webhook_id")
for e in d["events"]:
    if not any(q in json.dumps(e)[:120] for q in quiet):
        print("EVENT", json.dumps(e)[:400])
