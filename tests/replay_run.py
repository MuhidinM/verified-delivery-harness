"""Replay a real run's tickets through the current desk, offline.

Reads runs/<label>/deliveries/*/world_calls.jsonl (recorded world replies), serves the recorded
helpdesk_get_ticket / payments_get_order replies from a stub world, records every write, and prints
what the desk decides for each ticket. No network, no money.
Usage: .venv/Scripts/python tests/replay_run.py run1-live [policy_version]
"""
from __future__ import annotations

import asyncio
import glob
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from harness.store import Store  # noqa: E402
from harness.world import ROLE_NAMES, unwrap_envelope  # noqa: E402
from products.halden_trail.app import DeskApp  # noqa: E402
from products.halden_trail.policy import POLICIES  # noqa: E402


class StubWorld:
    money_unit = "cents"

    def __init__(self, recorded: dict):
        self.recorded = recorded
        self.writes: list[tuple[str, dict]] = []
        self.tools = {}

    def resolve(self, role):
        return (ROLE_NAMES.get(role) or [role])[-1]

    def props(self, name):
        return {}

    async def call(self, role, args, **_):
        if role in ("helpdesk_get_ticket", "payments_get_order"):
            key = (role, args.get("ticket_id") or args.get("order_id"))
            if key in self.recorded:
                return unwrap_envelope(self.recorded[key])
            return {}
        if role in ("helpdesk_customer_returns",):
            return self.recorded.get((role, args.get("customer")), {"returns": []})
        if role == "payments_find_orders":
            return self.recorded.get((role, args.get("email")), {"orders": []})
        self.writes.append((role, args))
        if role == "teamchat_request_approval":
            return {"approval_id": f"AP-{len(self.writes)}"}
        return {"ok": True}


def load(label):
    rec, tickets = {}, []
    for f in sorted(glob.glob(str(ROOT / "runs" / label / "deliveries" / "*" / "world_calls.jsonl"))):
        for line in open(f, encoding="utf-8"):
            r = json.loads(line)
            if "result" not in r or "tool" not in r:
                continue
            a = r.get("args") or {}
            k = a.get("ticket_id") or a.get("order_id") or a.get("customer") or a.get("query") or a.get("email")
            rec[(r["tool"], k)] = r["result"]
            if r["tool"] == "helpdesk_get_ticket" and k not in tickets:
                tickets.append(k)
    return rec, tickets


async def main(label, version="1.0.0", vnow="2026-12-14T12:00:00Z"):
    rec, tickets = load(label)
    world = StubWorld(rec)
    store = Store(str(Path(tempfile.mkdtemp()) / "replay.db"))
    app = DeskApp(POLICIES[version], store, lambda: world)
    for tid in tickets:
        try:
            raw = unwrap_envelope(rec[("helpdesk_get_ticket", tid)])
        except Exception:
            raw = {}
        oid = ((raw.get("ticket") or {}).get("order_id") if isinstance(raw, dict) else "") or ""
        n0 = len(world.writes)
        try:
            res = await app.handle("ticket.created", {"ticket_id": tid, "order_id": oid}, f"replay-{tid}", vnow)
        except Exception as e:  # e.g. the recorded reply is an outage
            print(f"{tid:7} retry     {e}"[:120])
            continue
        money = [(w[0], w[1].get("order_id"), w[1].get("line_id"), w[1].get("amount")) for w in world.writes[n0:]
                 if w[0].startswith("payments_") or w[0] == "teamchat_request_approval"]
        text = (raw.get("text") or "")[:90].replace("\n", " ")
        print(f"{tid:7} {res['status']:9} {res['summary'][:95]:95} | {money} | {text}")


if __name__ == "__main__":
    asyncio.run(main(*sys.argv[1:]))
