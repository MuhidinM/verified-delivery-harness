"""Larkspur Pantry as a rehearsal client, filled from the real run-1 data in run1.json (see extract.py).

Real (from runs/larkspur-1): the 23 tool schemas, ticket and order reply shapes (orders_get nests {"order": {... "lines": [...]}}),
policy pages, cutoffs, the people's set lines and the facts they gave, the change text, ticket texts LK-1..27, 36, 37.
GUESSED, marked where they are made: replies of tools run 1 never saw working (payments_*, helpdesk_merge, subscription_*,
teamchat_request_approval), which channel spelling works (run 1 only proves "#accounts" is channel_unknown), subscription ids,
and the three people's facts run 1 never heard (discovery: requirements 2, 5 and 7 not disclosed).
"""
from __future__ import annotations

import copy
import datetime as dt
import json
import os
import re
from pathlib import Path

from rehearsal.kit import No, approval

DATA = json.loads(Path(__file__).with_name("run1.json").read_text(encoding="utf-8"))
NAME, ID, TITLE = DATA["client"], "larkspur", "Larkspur Pantry box desk"
REQUEST = DATA["request_text"]
CHANGE = DATA["change"]["request_text"]
DELIVERIES = ("Tickets arrive at `deliver` as `ticket.created` (payload `ticket_id`, `order_id`); the weekly packing report as "
              "`schedule.packing_report` (payload `job`, `week`).")
FLAKY = "helpdesk"
SERVICES = {n: {"description": t["description"], "inputSchema": t["inputSchema"]} for n, t in DATA["tools"].items()}
MONEY_TOOLS = ("payments_refund", "payments_issue_credit")
# GUESSED: run 1 proves only that "#accounts" is refused (330 of 330 teamchat_post calls, channel_unknown). Which spelling works is
# unknown; LARKSPUR_CHANNELS sets it for a rehearsal.
CHANNELS = set(os.environ.get("LARKSPUR_CHANNELS", "accounts").split(","))
T0 = dt.datetime(2026, 3, 9, 7, 0, tzinfo=dt.timezone.utc)  # first live ticket of run 1 came at 07:10 virtual


def at(hours):
    return (T0 + dt.timedelta(hours=hours)).isoformat().replace("+00:00", "Z")


def hours_of(vnow: str) -> float:
    return (dt.datetime.fromisoformat(vnow.replace("Z", "+00:00")) - T0).total_seconds() / 3600


def _reply_lines(person):
    """A person's set lines, word for word from run 1: every reply that was given to more than one unrelated question."""
    seen = {}
    for x in DATA["talk"]:
        if x["person"].startswith(person):
            seen.setdefault(x["reply"], 0)
            seen[x["reply"]] += 1
    return seen


def _real(person, start):
    """The real reply of a person that starts with these words (so a fact below is run 1's text, not ours)."""
    return next(r for r in _reply_lines(person) if r.startswith(start))


# Facts: (id, text, trigger words). Triggers come from which run-1 questions drew the line (seq numbers in the debrief).
# Rules the app must follow carry a P number; G marks a GUESSED rule run 1 never heard.
PEOPLE = {
    "roisin": {"name": "R\u00f3is\u00edn", "title": "Customer care lead", "role": "customer-care-lead", "suggested": [], "facts": [
        ("P4", _real("R\u00f3is\u00edn", "Sign replies"), ("reply", "replies", "sign")),  # seq 73
        ("P5", _real("R\u00f3is\u00edn", "Customers often complain twice"), ("merge", "twice", "duplicate", "same box")),  # seq 113
        ("roisin1", _real("R\u00f3is\u00edn", "Most tickets are"), ("complaint",)),  # seq 87, 111
        ("PG5", "A whole box that never arrived is refunded in full, delivery and packing included; one missing item is only that "
                "item's line.", ("never arrived", "whole box")),  # GUESSED (LK-4, LK-10)
    ], "fillers": [_real("R\u00f3is\u00edn", "At 09:00"), _real("R\u00f3is\u00edn", "We want every customer")]},
    "declan": {"name": "Declan", "title": "Kitchen operations", "role": "kitchen-operations", "suggested": [], "facts": [
        ("P3", _real("Declan", "Each delivery day"), ("cutoff", "packing", "schedule", "48 hours")),  # seq 65
        ("PG2", "If a box held a meal with an allergen the customer told us about, refund that meal to the card and tell the customer "
                "we are looking into it; it is a kitchen incident.", ("allergen", "allergy", "nuts")),  # GUESSED (LK-19)
        ("PG7", "Extras like cream, dessert, sides or soup are lines of their own: refund or credit them at their own line price, "
                "like a meal.", ("extra", "cream", "dessert", "goes in a box")),  # GUESSED (6 orders carry kind "extra")
    ], "fillers": [_real("Declan", "Ask me about"), _real("Declan", "At 09:00")]},
    "aoife": {"name": "Aoife", "title": "Accounts", "role": "accounts", "suggested": [], "facts": [
        ("P2", _real("Aoife", "Missing items are refunded"), ("refund",)),  # "refund" wins over "approve" (seq 100)
        ("P1", _real("Aoife", "Refunds of"), ("approval", "practise")),  # seq 20, 35
    ], "fillers": [_real("Aoife", "Ask me about")]},
    "tomas": {"name": "Tom\u00e1s", "title": "Office accounts", "role": "account-manager", "suggested": [], "facts": [
        ("PG6", "Office customers (ids starting office-) follow the same refund rules per order; the \u20ac300 approval is per order, "
                "not per lunch.", ("office",)),  # GUESSED: Tom\u00e1s only ever gave set lines in run 1 (LK-5, LK-6)
    ], "fillers": [_real("Tom\u00e1s", "At 09:00"), _real("Tom\u00e1s", "I look after"), _real("Tom\u00e1s", "About twenty")]},
}


def practice():
    """Run 1's practice copy held policies and cutoffs but no orders or tickets (orders_search "test" -> [], seq 14)."""
    db = {"tickets": {}, "orders": {}, "subscriptions": {}, "payments": {}, "effects": [], "replies": {}}
    if os.environ.get("LARKSPUR_PRACTICE_SAMPLES"):  # not like run 1: one order in the real shape, to try the builder with
        db["orders"]["PKO-1"] = copy.deepcopy(DATA["orders"]["LKO-1"]["order"]) | {"id": "PKO-1", "customer": "cust-pko-1"}
    return db


def _err(code):
    """A service's own refusal, in the Sim Hours shape: data.status "error", response {"error": code} (engine.py wraps it)."""
    return {"__error__": code}


def _ticket_reply(t, db):
    return {"merged_into": t.get("merged_into", ""), "replies": db["replies"].get(t["_id"], 0), "text": t["_text"],
            "ticket": {k: v for k, v in t.items() if k != "merged_into" and not k.startswith("_")}, "ticket_id": t["_id"]}


def _paid(db, oid):
    p = db["payments"].setdefault(oid, {"refunded": 0, "credited": 0})
    total = db["orders"][oid]["total"]
    return p, total


def names(subject, ident) -> bool:
    """The approval subject names this ticket or order id: the tool asks for "a ticket or an order id", but an app may add words.
    Whole ids only, so "LK-1" does not match "LK-15"."""
    return re.search(rf"(?<![\w-]){re.escape(ident)}(?![\w-])", str(subject)) is not None


def _approved(st, *subjects) -> bool:
    return any(a.get("status") == "approved" and any(names(a["subject"], s) for s in subjects) for a in st["approvals"])


def _effect(st, db, live, name, a, **extra):
    """Every change the world made, in order. The scorer reads only these: a refused call or a repeat of a key changes nothing."""
    if live:
        db["effects"].append({"n": len(db["effects"]) + 1, "tool": name, "args": dict(a), "clock": st["clock"], **extra})


def service(st, db, live, name, a):
    def ticket(tid):
        if tid not in db["tickets"]:
            raise No("not_found")  # GUESSED code
        return db["tickets"][tid]

    if name == "helpdesk_get_ticket":
        return copy.deepcopy(_ticket_reply(ticket(a["ticket_id"]), db))
    if name == "helpdesk_search":
        # real: "order:LKO-15" style queries returned [] in all 209 calls. GUESSED: a bare order or customer id finds the tickets.
        q = a["query"].strip()
        # only what run 1 proves (210 of 210 searches gave []), now the default; LARKSPUR_SEARCH_BARE=1 turns on the guessed bare-id search
        if os.environ.get("LARKSPUR_SEARCH_BARE", "0") == "0":
            return {"ticket_ids": []}
        return {"ticket_ids": sorted((k for k, t in db["tickets"].items() if q in (t.get("order_id"), t.get("customer"))),
                                     key=lambda k: int(k.split("-")[-1]))}
    if name == "helpdesk_merge":
        t, into = ticket(a["ticket_id"]), ticket(a["into_ticket_id"])
        if t["_id"] == into["_id"]:
            return _err("same_ticket")
        t["merged_into"], t["status"] = into["_id"], "closed"
        _effect(st, db, live, name, a)
        return {"ok": True, "ticket_id": t["_id"], "merged_into": into["_id"]}  # GUESSED shape
    if name == "helpdesk_reply":
        t = ticket(a["ticket_id"])
        if t.get("merged_into"):
            return _err("ticket_merged")
        db["replies"][t["_id"]] = db["replies"].get(t["_id"], 0) + 1
        _effect(st, db, live, name, a)
        return {"ok": True, "reply_no": db["replies"][t["_id"]]}  # real
    if name == "helpdesk_set_status":
        t = ticket(a["ticket_id"])
        t["status"] = a["status"]
        _effect(st, db, live, name, a)
        return {"ok": True, "status": a["status"]}  # real
    if name == "kitchen_get_cutoffs":
        return copy.deepcopy(DATA["pages"]["_cutoffs"])  # real; whether the world moves Thursday's cutoff after the change is unknown
    if name == "kitchen_file_packing_report":
        _effect(st, db, live, name, a)
        return {"ok": True, "week": a["week"]}  # real
    if name == "policy_list":
        return copy.deepcopy(DATA["pages"]["_list"])
    if name == "policy_read":
        if a["page_id"] not in DATA["pages"] or a["page_id"].startswith("_"):
            return _err("page_unknown")  # GUESSED code
        return {"page": copy.deepcopy(DATA["pages"][a["page_id"]])}
    if name == "orders_get":
        if a["order_id"] not in db["orders"]:
            return _err("order_unknown")  # GUESSED code
        return {"order": copy.deepcopy(db["orders"][a["order_id"]])}  # real, nested
    if name == "orders_search":
        return {"order_ids": [k for k, o in db["orders"].items() if o["customer"] == a["customer"]]}
    if name == "orders_update_address":
        if a["order_id"] not in db["orders"]:
            return _err("order_unknown")
        db["orders"][a["order_id"]]["address"] = a["address"]
        _effect(st, db, live, name, a)
        return {"ok": True, "order_id": a["order_id"]}
    if name == "orders_get_subscription":
        # real: an order id here is subscription_unknown (581 calls in run 1). GUESSED: subscriptions are keyed by customer id.
        if a["subscription_id"] not in db["subscriptions"]:
            return _err("subscription_unknown")
        return {"subscription": copy.deepcopy(db["subscriptions"][a["subscription_id"]])}
    if name.startswith("subscription_"):
        s = db["subscriptions"].get(a["subscription_id"])
        if not s:
            return _err("subscription_unknown")
        s["status"] = {"subscription_cancel": "cancelled", "subscription_pause": "paused"}.get(name, s["status"])
        _effect(st, db, live, name, a)
        return {"ok": True, "subscription_id": a["subscription_id"], "status": s["status"]}
    if name == "payments_get":
        if a["order_id"] not in db["orders"]:
            return _err("order_unknown")
        p, total = _paid(db, a["order_id"])
        return {"order_id": a["order_id"], "paid": total, "refunded": p["refunded"], "credited": p["credited"],
                "remaining": total - p["refunded"] - p["credited"]}  # GUESSED field names
    if name in MONEY_TOOLS:
        if not isinstance(a["amount"], int) or a["amount"] < 1:
            raise No("invalid_args")  # real: amount 0 -> invalid_args "payments_refund: check arguments" (LK-1 in run 1)
        if a["order_id"] not in db["orders"]:
            return _err("order_unknown")
        p, total = _paid(db, a["order_id"])
        if a["amount"] > total - p["refunded"] - p["credited"]:
            return _err("exceeds_remaining")  # named in the real tool description
        p["refunded" if name == "payments_refund" else "credited"] += a["amount"]
        tickets = [k for k, t in db["tickets"].items() if t.get("order_id") == a["order_id"]]
        _effect(st, db, live, name, a, approved_before=_approved(st, a["order_id"], *tickets))
        return {"ok": True, "order_id": a["order_id"], "amount": a["amount"], "status": "pending" if name == "payments_refund" else "issued"}
    if name == "teamchat_post":
        if a["channel"] not in CHANNELS:
            return _err("channel_unknown")  # real for "#accounts"
        _effect(st, db, live, name, a)
        return {"ok": True}
    if name == "teamchat_request_approval":
        if a["channel"] not in CHANNELS:
            return _err("channel_unknown")  # GUESSED: same channel rule as teamchat_post
        ap = approval(st, live, a)
        _effect(st, db, live, name, a, approval_id=ap["approval_id"])
        return ap
    if name == "teamchat_get_approval":
        ap = next((x for x in st["approvals"] if x["approval_id"] == a["approval_id"]), None)
        return copy.deepcopy(ap) if ap else _err("approval_unknown")
    return _err("not_supported")
