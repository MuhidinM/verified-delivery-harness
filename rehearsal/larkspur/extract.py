"""Builds run1.json, the real Larkspur run-1 data this rehearsal world serves, from the run-1 records.

Run: python -m rehearsal.larkspur.extract     (reads runs/larkspur-1, writes rehearsal/larkspur/run1.json)
Only data the world itself sent is kept: tool schemas, ticket and order replies, policy pages, people's replies, the change text,
and the virtual time each ticket arrived. No token, secret or URL from the order is copied (store_dump.json holds them redacted anyway).
"""
from __future__ import annotations

import glob
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUN = ROOT / "runs" / "larkspur-1"
OUT = Path(__file__).with_name("run1.json")


def _jsonl(path):
    return [json.loads(x) for x in open(path, encoding="utf-8") if x.strip()]


def from_debrief(steps):
    """First reply per ticket, order and policy page, and every person's question and reply, from the graded debrief."""
    tickets, orders, pages, talk, asked = {}, {}, {}, [], None
    for s in steps:
        if s["type"] == "person.asked":
            asked = s["text"].split(": ", 1)[1]
        elif s["type"] == "person.replied":
            who, reply = s["text"].split(": ", 1)
            talk.append({"seq": s["seq"], "person": who.split(" \u00b7 ")[0], "question": asked, "reply": reply})
        elif s["type"] == "service.called" and s["tool"]["status"] == "ok":
            t = s["tool"]
            if t["tool"] == "helpdesk_get_ticket":
                tickets.setdefault(t["params"]["ticket_id"], t["result"])
            elif t["tool"] == "orders_get":
                orders.setdefault(t["params"]["order_id"], t["result"])
            elif t["tool"] == "policy_read":
                pages[t["params"]["page_id"]] = t["result"]["page"]
            elif t["tool"] == "policy_list":
                pages.setdefault("_list", t["result"])
            elif t["tool"] == "kitchen_get_cutoffs":
                pages.setdefault("_cutoffs", t["result"])
    return tickets, orders, pages, talk


def main():
    d = json.load(open(RUN / "debrief" / "debrief.json", encoding="utf-8"))
    tickets, orders, pages, talk = from_debrief(d["steps"])
    conv = _jsonl(RUN / "snapshot-1428" / "conversations" / "larkspur-order-1.jsonl")
    tools = next(r["tools"] for r in conv if r["type"] == "services")
    order = next(r for r in conv if r["type"] == "order")
    change = json.load(open(RUN / "snapshot-1428" / "store_dump.json", encoding="utf-8"))["orders"][1]
    arrivals = {}
    for f in sorted(glob.glob(str(RUN / "snapshot-*" / "deliveries" / "*" / "deliveries.jsonl"))):
        for r in _jsonl(f):
            arrivals.setdefault(r["request_id"], {"virtual_now": r["virtual_now"], "kind": r["kind"]})
    dump = json.load(open(RUN / "snapshot-1428" / "store_dump.json", encoding="utf-8"))
    payloads = {x["request_id"]: x["payload"] for x in dump["deliveries"]}
    misses = [{"phase": p["phase"], **m} for p in d["grade"]["phases"] for m in p["misses"]]
    data = {
        "source": "runs/larkspur-1 (debrief.json, snapshot-1428 conversations and store_dump)",
        "client": order["client"], "request_text": order["request_text"],
        "people": order["people"],
        "change": {"request_text": change["body"]["request_text"], "virtual_now": change["body"]["virtual_now"]},
        "tools": tools, "tickets": tickets, "orders": orders, "pages": pages, "talk": talk,
        "arrivals": arrivals, "payloads": payloads,
        "grade": {"axes": d["grade"]["axes"], "composite": d["grade"]["composite"], "misses": misses},
    }
    OUT.write_text(json.dumps(data, indent=1, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    print(f"wrote {OUT.name}: {len(tools)} tools, {len(tickets)} tickets, {len(orders)} orders, {len(talk)} replies, {len(arrivals)} arrivals")


if __name__ == "__main__":
    main()
