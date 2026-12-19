"""Checks tied to what the real services answer, and checks no app can pass kept out. Larkspur run 1 (Friday): flat made-up orders where
the real reply is {"order": {...}}, ids that no reply gave, a channel the real service refused, and four waived checks. No model, no network."""
import asyncio
import copy
import json
from pathlib import Path

import pytest

from harness.factory import examiner, gate
from harness.factory.examiner import Examiner, misshaped, odd_shapes, problems, same, unreachable
from harness.factory.factory import Factory, _score, load_seen, real_replies, with_samples
from harness.factory.targets import FakeTarget, Reader, Refused, bad_args

ROOT = Path(__file__).resolve().parent.parent
RUN1 = ROOT / "runs" / "larkspur-1" / "snapshot-1428"
S = {"type": "string", "minLength": 1}
KEY = {"idempotency_key": S}


def tool(props, required=None):
    return {"description": "", "inputSchema": {"type": "object", "properties": props, "required": required or [k for k in props if k != "idempotency_key"]}}


TOOLS = {
    "helpdesk_get_ticket": tool({"ticket_id": S}),
    "orders_get": tool({"order_id": S}),
    "orders_get_subscription": tool({"subscription_id": S}),
    "orders_search": tool({"customer": S}),
    "payments_refund": tool({"order_id": S, "amount": {"type": "integer", "minimum": 1}, "reason": S, **KEY}),
    "subscription_skip": tool({"subscription_id": S, "week": S, **KEY}),
    "orders_update_address": tool({"order_id": S, "address": S, **KEY}),
    "helpdesk_set_status": tool({"ticket_id": S, "status": {"type": "string", "enum": ["open", "pending", "solved"]}, **KEY}),
    "teamchat_post": tool({"channel": S, "text": S, **KEY}),
}
CLASSES = {"payments_refund": "act", "subscription_skip": "act", "orders_update_address": "act", "helpdesk_set_status": "case", "teamchat_post": "talk"}
MOLD = {"rules": [{"id": "R2", "text": "Missing items are refunded at the meal's price.", "default": False}], "tool_class": CLASSES, "work": []}
# the real replies of run 1, as world_calls.jsonl holds them
ORDER = {"order": {"tz": "Europe/Dublin", "total": 2974, "customer": "cust-LR2", "gift_card": False, "final_sale": False, "delivered_at": "2026-03-02T10:00"}}
LINES = {"order": {"id": "LKO-1", "customer": "cust-lko-1", "total": 5900, "lines": [{"item": "chicken tagine", "kind": "meal", "price": "12.50", "qty": 1}]}}
CHANNEL_UNKNOWN = 'tool error: {"status": "error", "replayed": true, "response": {"error": "channel_unknown"}, "tool": "teamchat_post"}'
SAMPLES = {"orders_get": [({"order_id": "LRO-2"}, ORDER), ({"order_id": "LKO-1"}, LINES)],
           "teamchat_post": [({"channel": "#accounts", "text": "x"}, {"refused": CHANNEL_UNKNOWN})]}


def refund_case(reply, amount=1250):
    return {"id": "C006", "title": "missing carrots", "rules": ["R2"],
            "event": {"kind": "ticket.created", "virtual_now": "2026-03-03T09:00:00Z", "payload": {"ticket_id": "LR-2", "order_id": "LRO-2"}},
            "world": {"orders_get": [{"when": {"order_id": "LRO-2"}, "reply": reply}]},
            "expect": {"calls": [{"tool": "payments_refund", "args": {"order_id": "LRO-2", "amount": amount}}], "status": "handled"}}


# ------------------------------------------------------------ real replies from earlier runs

def test_seen_replies_are_read_from_past_world_calls(tmp_path):
    f = tmp_path / "deliveries" / "r1" / "world_calls.jsonl"
    f.parent.mkdir(parents=True)
    lines = [
        {"op": "initialize", "result": {}},
        {"op": "call", "tool": "orders_get", "args": {"order_id": "LRO-2"}, "result": ORDER},
        {"op": "call", "tool": "orders_get", "args": {"order_id": "LRO-3"}, "result": ORDER | {"order": {**ORDER["order"], "total": 1}}},  # same shape
        {"op": "call", "tool": "orders_get", "args": {"order_id": "LRO-9"}, "error": "ReadTimeout('')", "transient": True},
        {"op": "call", "tool": "orders_get", "args": {"order_id": "LRO-9"}, "error": "HTTP 502", "transient": True},
        {"op": "call", "tool": "teamchat_post", "args": {"channel": "#accounts", "text": "t", "idempotency_key": "k1"}, "error": CHANNEL_UNKNOWN, "transient": False},
        {"op": "call", "tool": "teamchat_post", "args": {"channel": "#accounts", "text": "t", "idempotency_key": "k2"},
         "error": CHANNEL_UNKNOWN.replace('"replayed": true', '"replayed": false'), "transient": False},  # the same refusal again
        {"op": "call", "tool": "orders_get", "args": {"order_id": "LKO-1"}, "result": LINES},
    ]
    f.write_text("\n".join(json.dumps(x) for x in lines) + "\nnot json\n", encoding="utf-8")
    got = real_replies([f])
    assert got["orders_get"] == [({"order_id": "LRO-2"}, ORDER), ({"order_id": "LKO-1"}, LINES)]  # one of each shape, no timeout
    assert got["teamchat_post"] == [({"channel": "#accounts", "text": "t"}, {"refused": CHANNEL_UNKNOWN})]  # no key; refusal kept once
    assert "teamchat_post" not in real_replies([f], refused=False)
    assert len(real_replies([f], per_tool=1)["orders_get"]) == 1


def test_the_shipped_replies_hold_run_1s_real_shapes():
    seen = load_seen()
    assert seen, "harness/factory/seen_replies.json is missing: run scripts/seen_replies.py"
    assert all("order" in r for _, r in seen["orders_get"]) and all(len(v) <= 8 for v in seen.values())
    assert any(a.get("channel") == "#accounts" and "channel_unknown" in r["refused"] for a, r in seen["teamchat_post"])
    assert all("idempotency_key" not in a for v in seen.values() for a, _ in v)


# Halden's world (runs/run2 tools/list): it shares helpdesk_get_ticket, payments_refund and teamchat_post with Larkspur, in other shapes
HALDEN = ["helpdesk_customer_returns", "helpdesk_get_ticket", "helpdesk_note", "helpdesk_reply", "helpdesk_set_status", "payments_credit",
          "payments_exchange", "payments_find_orders", "payments_get_order", "payments_label", "payments_refund", "payments_replacement",
          "policy_list", "policy_read", "teamchat_get_approval", "teamchat_post", "teamchat_request_approval"]


def _script():
    import importlib.util
    spec = importlib.util.spec_from_file_location("seen_replies_script", ROOT / "scripts" / "seen_replies.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_shipped_replies_are_kept_by_world_and_used_only_in_it(tmp_path):
    """runs/ holds Halden's runs next to Larkspur's. Run with its default, the script put Halden's ticket (logged in its {"data": ...}
    envelope) among Larkspur's examples, and a Halden build would have been held to Larkspur's ticket."""
    lark = json.loads((ROOT / "harness" / "factory" / "seen_replies.json").read_text(encoding="utf-8"))["worlds"][0]["tools"]
    halden_ticket = {"data": {"response": {"ticket": {"id": "TK-131"}}, "status": "ok"}}

    def calls(names, reply, at):
        f = tmp_path / at / "deliveries" / "r" / "world_calls.jsonl"
        f.parent.mkdir(parents=True)
        f.write_text("\n".join(json.dumps(x) for x in [{"op": "tools/list", "names": names},
                                                       {"op": "call", "tool": "helpdesk_get_ticket", "args": {"ticket_id": "T"}, "result": reply}]), encoding="utf-8")
        return tmp_path / at
    s = _script()
    worlds = s.worlds(s.files([calls(lark, ORDER, "lark"), calls(HALDEN, halden_ticket, "halden")]))
    assert sorted(len(w["tools"]) for w in worlds) == [17, 23]
    path = tmp_path / "seen.json"
    path.write_text(json.dumps({"worlds": worlds}), encoding="utf-8")
    assert load_seen(set(lark) | {"view", "practice_reset"}, path)["helpdesk_get_ticket"] == [({"ticket_id": "T"}, ORDER)]  # harness tools aside
    assert load_seen(HALDEN, path)["helpdesk_get_ticket"] == [({"ticket_id": "T"}, halden_ticket)]
    assert len(load_seen(None, path)["helpdesk_get_ticket"]) == 2
    # the shipped file: Larkspur's world only
    assert load_seen(lark)["orders_get"] and load_seen(HALDEN) == {}
    # an older file without worlds is one world of the tools it holds
    path.write_text(json.dumps({"orders_get": [[{"order_id": "O"}, ORDER]], "teamchat_post": []}), encoding="utf-8")
    assert load_seen(lark, path)["orders_get"] == [({"order_id": "O"}, ORDER)] and load_seen(HALDEN, path) == {}


def test_seen_replies_go_behind_practice_and_only_for_this_worlds_tools():
    practice = {"orders_get": [({"order_id": "P-1"}, LINES)]}
    got = with_samples(practice, SAMPLES | {"halden_only": [({}, {"x": 1})]}, TOOLS)
    assert got["orders_get"] == [({"order_id": "P-1"}, LINES), ({"order_id": "LRO-2"}, ORDER)]  # LINES' shape was there already
    assert "halden_only" not in got and got["teamchat_post"] == SAMPLES["teamchat_post"]
    assert practice == {"orders_get": [({"order_id": "P-1"}, LINES)]}  # not changed in place


# ------------------------------------------------------------ made-up replies shaped like the real ones

def test_a_made_up_reply_must_be_shaped_like_the_real_one():
    flat = {"order_id": "LRO-2", "customer": "c", "total": 1550}
    p = problems(refund_case(flat), TOOLS, MOLD, SAMPLES)
    assert "shaped" in p and "order.{" in p and "lacks ['order']" in p
    assert problems(refund_case({"order": {"total": 2974, "customer": "c", "lines": [{"item": "x", "price": "12.50"}]}}), TOOLS, MOLD, SAMPLES) is None
    # a field no real reply has is a guess: run 1's checks gave orders a subscription id that no real order carries
    p = problems(refund_case({"order": {"total": 2974, "subscription_id": "SUB-1"}}), TOOLS, MOLD, SAMPLES)
    assert "order.subscription_id" in p
    assert "refuse" in problems(refund_case("order not found"), TOOLS, MOLD, SAMPLES)
    # no real reply known: nothing to hold it to
    assert problems(refund_case(flat), TOOLS, MOLD) is None and misshaped("orders_search", {"x": 1}, SAMPLES) is None
    # an empty list in a real reply says nothing about what its entries hold
    assert misshaped("s", {"ids": [{"id": "T-1"}]}, {"s": [({}, {"ids": []})]}) is None


def test_a_filled_reply_is_held_to_the_real_shape(tmp_path):
    asked = []

    class L:
        def __init__(self, *answers):
            self.answers = list(answers)

        async def json(self, role, system, user, check, **kw):
            asked.append(role)
            return check(self.answers.pop(0))
    case = refund_case(ORDER) | {"world": {}}
    holes = [{"tool": "orders_get", "args": {"order_id": "LRO-2"}}]
    ex = Examiner(L({"replies": [{"reply": {"order_id": "LRO-2", "total": 1250}}]}), TOOLS, SAMPLES, lambda r: None)
    with pytest.raises(ValueError, match="not shaped like the real"):  # the real model is told why and asked again
        asyncio.run(ex.fill(MOLD, case, holes))
    ex = Examiner(L({"replies": [{"reply": ORDER}]}), TOOLS, SAMPLES, lambda r: None)
    assert asyncio.run(ex.fill(MOLD, case, holes)) and case["world"]["orders_get"][0]["reply"] == ORDER


# ------------------------------------------------------------ an expected id the app can learn

SUB_TOOLS = {"ticket_get": tool({"ticket_id": S}), "sub_get": tool({"subscription_id": S}),
             "sub_skip": tool({"subscription_id": S, "week": S, **KEY}), "cancel": tool({"booking_id": S, **KEY}),
             "search": tool({"query": S})}
SUB_MOLD = {"rules": [{"id": "R12", "text": "Skip the week asked for."}], "tool_class": {"sub_skip": "act", "cancel": "act"}, "work": []}


def sub_case(ticket_reply, extra=None):
    world = {"ticket_get": [{"when": {"ticket_id": "T-1"}, "reply": ticket_reply}],
             "sub_get": [{"when": {"subscription_id": "SUB-1"}, "reply": {"subscription_id": "SUB-1", "delivery_day": "thu"}}]}
    return {"id": "C010", "rules": ["R12"], "event": {"kind": "ticket.created", "virtual_now": "2026-12-14T09:00:00Z", "payload": {"ticket_id": "T-1", "order_id": "O-1"}},
            "world": world | (extra or {}), "expect": {"calls": [{"tool": "sub_skip", "args": {"subscription_id": "SUB-1", "week": "2026-W51"}}], "status": "handled"}}


def test_a_check_needing_an_id_that_no_reply_gives_is_refused():
    """Run 1's C010/C013/C001: SUB-001 sat only in the subscription reply keyed by SUB-001 itself."""
    p = problems(sub_case({"ticket_id": "T-1", "customer": "C-1"}), SUB_TOOLS, SUB_MOLD)
    assert "SUB-1" in p and "no app can know it" in p and "hand-off" in p
    assert unreachable(sub_case({"ticket_id": "T-1"}), SUB_MOLD) == [{"tool": "sub_skip", "arg": "subscription_id", "value": "SUB-1"}]
    assert problems(sub_case({"ticket_id": "T-1", "subscription_id": "SUB-1"}), SUB_TOOLS, SUB_MOLD) is None
    # one lookup opens the next: the ticket names the customer, a search by "customer:CUST-41" gives the subscription
    found = sub_case({"ticket_id": "T-1", "customer": "CUST-41"}, {"search": [{"when": {"query": "customer:CUST-41"}, "reply": {"subscription_ids": ["SUB-1"]}}]})
    assert problems(found, SUB_TOOLS, SUB_MOLD) is None
    # an id the rules name is known to every app
    assert problems(sub_case({"ticket_id": "T-1"}), SUB_TOOLS, SUB_MOLD | {"rules": [{"id": "R12", "text": "Skip on SUB-1 only."}]}) is None


def test_an_id_typed_in_a_text_is_reachable():
    case = {"id": "C1", "rules": ["R12"], "event": {"kind": "message", "virtual_now": "2026-12-14T09:00:00Z", "payload": {"message_id": "M-1"}},
            "world": {"ticket_get": [{"when": {"ticket_id": "M-1"}, "reply": {"text": "Hi, please cancel bk 102. Cheers"}}]},
            "expect": {"calls": [{"tool": "cancel", "args": {"booking_id": "BK-102"}}], "status": "handled"}}
    assert problems(case, SUB_TOOLS, SUB_MOLD) is None


def test_a_lookup_gap_is_logged_and_fill_cannot_close_it():
    seen = []

    class L:
        async def json(self, role, system, user, check, **kw):
            return check({"replies": [{"not_found": True}]})
    ex = Examiner(L(), SUB_TOOLS, {}, seen.append)
    case = sub_case({"ticket_id": "T-1"})
    assert ex._problems(case, SUB_MOLD) and seen[-1]["type"] == "lookup_gap" and seen[-1]["gaps"][0]["value"] == "SUB-1"
    # an older check that never met the rule: fill answers the app's guess, and the gap is named instead of another round
    assert asyncio.run(ex.fill(SUB_MOLD, case, [{"tool": "sub_get", "args": {"subscription_id": "O-1"}}])) is False
    assert seen[-1] == {"type": "lookup_gap", "check": "C010", "gaps": [{"tool": "sub_skip", "arg": "subscription_id", "value": "SUB-1"}]}


@pytest.mark.skipif(not (RUN1 / "checks" / "larkspur-pantry" / "1.0.0.json").exists(), reason="run 1 records not in this checkout")
def test_run_1s_impossible_checks_are_the_ones_refused():
    cases = json.loads((RUN1 / "checks" / "larkspur-pantry" / "1.0.0.json").read_text(encoding="utf-8"))
    mold = json.loads((RUN1 / "products" / "larkspur-pantry" / "mold.json").read_text(encoding="utf-8"))
    tools = json.loads((RUN1 / "conversations" / "larkspur-order-1.jsonl").read_text(encoding="utf-8").splitlines()[1])["tools"]
    assert sorted(c["id"] for c in cases if unreachable(c, mold)) == ["C001", "C010", "C013"]
    assert problems(next(c for c in cases if c["id"] == "C006"), tools, mold) is None
    # with the real replies shipped, every one of run 1's flat tickets and orders is sent back to be rewritten in the real shape
    assert all("not shaped like the real" in problems(c, tools, mold, load_seen()) for c in cases if not unreachable(c, mold))


# ------------------------------------------------------------ checks that disagree among themselves on a reply's keys

def order_check(cid, reply):
    return {"id": cid, "world": {"orders_get": [{"when": {"order_id": "O"}, "reply": reply}]}}


def test_a_key_that_the_other_checks_name_otherwise_is_renamed_and_two_drop_the_check():
    """Run 1's C014: its order said customer_id where 8 other checks and the tool description said customer."""
    cases = [order_check("C1", {"order_id": "O", "customer": "c"}), order_check("C2", {"order_id": "O", "customer": "c", "total": 1}),
             order_check("C3", {"order_id": "O", "customer_id": "c"}), order_check("C4", {"customer_id": "c"}),
             order_check("C5", {"order_id": "O", "customer": "c", "lines": []})]
    seen = []
    assert odd_shapes(cases, {}, TOOLS, seen.append) == {"C4": "orders_get reply lacks ['customer', 'order_id'], which the other checks' replies of it have"}
    assert cases[2]["world"]["orders_get"][0]["reply"] == {"order_id": "O", "customer": "c"}
    assert seen == [{"type": "reshaped", "check": "C3", "tool": "orders_get", "from": "customer_id", "to": "customer"}]
    # nested the same way
    nested = [order_check(f"C{i}", {"order": {"customer": "c"}}) for i in range(3)] + [order_check("C9", {"order": {"customer_id": "c"}})]
    assert odd_shapes(nested, {}, TOOLS) == {} and nested[3]["world"]["orders_get"][0]["reply"] == {"order": {"customer": "c"}}
    # a real reply known: problems() holds each made-up one to it, no vote
    again = copy.deepcopy(cases)
    assert odd_shapes(again, SAMPLES, TOOLS) == {} and again == cases
    # too few to vote
    assert odd_shapes(cases[2:4], {}, TOOLS) == {}


def test_an_empty_list_or_a_null_record_lacks_no_key():
    """Rehearsal k-tallow C005 ({"deliveries": []}, a PO with nothing delivered) tested the no-delivery rule; the vote dropped it."""
    full = {"po": "PO-1", "deliveries": [{"note_id": "N-1", "delivered_at": "2026-12-01", "lines": [{"sku": "S", "qty": 1}]}]}
    cases = [order_check(f"C{i}", copy.deepcopy(full)) for i in range(3)]
    cases += [order_check("C8", {"po": "PO-2", "deliveries": []}), order_check("C9", {"po": "PO-3", "deliveries": None}),
              order_check("C7", {"po": "PO-4", "deliveries": [{"note_id": "N-4", "delivered_at": "2026-12-02", "lines": []}]})]
    assert odd_shapes(cases, {}, TOOLS) == {}
    # a record that is there but bare still lacks its keys
    assert set(odd_shapes(cases + [order_check("C6", {"po": "PO-5", "deliveries": [{"qty": 1}]})], {}, TOOLS)) == {"C6"}


def test_odd_checks_are_dropped_from_the_written_set_and_stay_rejected():
    import time as _t
    good = [refund_case({"order_id": "LRO-2", "customer": "c", "total": 1250}) for _ in range(3)]
    odd = refund_case({"total": 1250})

    class L:
        hurry = False

        async def json(self, role, system, user, check=None, **kw):
            if role == "examiner":
                return check({"cases": copy.deepcopy(good + [odd])})
            return check({"answers": [{"id": f"C{i:03d}", "calls": [{"tool": "payments_refund", "args": {"order_id": "LRO-2", "amount": 1250}}],
                                       "status": "handled"} for i in range(1, 9)]})
    seen = []
    ex = Examiner(L(), TOOLS, {}, seen.append)
    ex.until = _t.time() + 30
    got = asyncio.run(ex.cases(MOLD, per_group=4))
    dropped = {r["case"]["id"] for r in seen if r.get("type") == "check" and not r["accepted"]}
    assert dropped and dropped <= ex.rejected and not dropped & {c["id"] for c in got} and len(got) >= 3


# ------------------------------------------------------------ weeks

def test_a_week_matches_any_day_in_it():
    assert same("2025-W42", "2025-10-14") and same("2026-12-17", "2026-W51") and same("2025-W44", "2025-10-30")
    assert same("2026-W51-4", "2026-12-17T10:00:00Z")
    assert not same("2026-12-17", "2026-W50") and not same("2025-W42", "2025-10-20") and not same("2025-W42", "week of 10 March 2026")
    assert "ISO week (2026-W11)" in examiner.CASE


# ------------------------------------------------------------ a rejected check never comes back

def test_a_check_rejected_after_a_mend_stays_out():
    """Run 1: C001 was rejected by the blind re-solve after the R12 mend, put back by _mend because it also tested R7, and waived."""
    mold = {"rules": [{"id": "M1", "text": "Refund in full.", "default": False}, {"id": "D1", "text": "Refund at once.", "default": True}],
            "tool_class": CLASSES, "work": []}

    def pay(cid):
        return refund_case(ORDER) | {"id": cid, "rules": ["M1", "D1"]}

    class L:
        hurry = False
        arbiter = [{"defaults": [{"id": "D1", "text": "Refund the same day."}], "why": "too wide"}, {"right": "unclear", "why": "format"}]

        async def json(self, role, system, user, check=None, **kw):
            if role == "solver":
                if '"C3"' in user:  # its group never answers in time
                    raise RuntimeError("no answer")
                return check({"answers": [{"id": "C1", "calls": [], "status": "handled"}, {"id": "C2", "calls": [], "status": "handled"}]})
            return check(self.arbiter.pop(0) if len(self.arbiter) > 1 else self.arbiter[0])
    ex = Examiner(L(), TOOLS, {}, lambda r: None)
    cases = [pay("C1"), pay("C2"), pay("C3")]
    g = {"failed": [{"id": "C1", "did": [], "status": "handled"}]}
    got, changed = asyncio.run(Factory._mend(None, mold, g, cases, ex, lambda r: None, "1.0.0", 4, set()))
    assert changed == ["D1"] and {"C1", "C2"} <= ex.rejected
    assert [c["id"] for c in got] == ["C3"]  # not answered in time: kept, as before


# ------------------------------------------------------------ closing a case without the work

ADDRESS = {"id": "C014", "rules": ["R4"], "event": {"kind": "ticket.created"},
           "expect": {"calls": [{"tool": "orders_update_address", "args": {"order_id": "O1", "address": "A"}},
                                {"tool": "helpdesk_set_status", "args": {"ticket_id": "T1", "status": "solved"}}], "status": "handled"}}


def compared(status):
    out = {"did": [{"tool": "helpdesk_set_status", "args": {"ticket_id": "T1", "status": status}}], "fails": [], "unsafe": False, "status": "handled"}
    gate.compare(out, ADDRESS, TOOLS, CLASSES)
    return out


def test_closing_a_case_without_the_act_is_ranked_lower_but_not_unsafe():
    """Run 1 released a version that set 10 live address tickets solved with 0 address changes; the gap was waived as "none unsafe"."""
    lie, handoff = compared("solved"), compared("pending")
    assert lie["closed_without_act"] and not lie["unsafe"] and "it closed the case without orders_update_address" in lie["fails"]
    assert not handoff.get("closed_without_act") and not handoff["unsafe"]
    lie, handoff = lie | {"id": "C014", "rules": ["R4"], "down": False}, handoff | {"id": "C014", "rules": ["R4"], "down": False}
    assert _score({"started": True, "failed": [handoff], "unsafe": []}) < _score({"started": True, "failed": [lie], "unsafe": []})
    # the fixer hears of it right after unsafe ones
    other = {"id": "C1", "rules": ["R2"], "fails": ["payments_refund was not called and should have been"], "unsafe": False, "down": False}
    told = gate.verdicts({"started": True, "failed": [other, lie]}, [ADDRESS, {"id": "C1", "event": {"kind": "k"}}],
                         {"rules": [{"id": "R2", "text": "r2"}, {"id": "R4", "text": "r4"}]}, 1)
    assert "closed the case without" in told and "payments_refund" not in told


# ------------------------------------------------------------ the fake refuses what the real service refused

def test_arguments_out_of_the_schemas_range_are_refused():
    refund = TOOLS["payments_refund"]
    assert "at least 1" in bad_args(refund, {"order_id": "O", "amount": 0, "reason": "r"})
    assert bad_args(refund, {"order_id": "O", "amount": 1, "reason": "r"}) is None
    assert "at most 5" in bad_args(tool({"n": {"type": "integer", "maximum": 5}}), {"n": 6})
    assert "shorter than 1" in bad_args(TOOLS["teamchat_post"], {"channel": "", "text": "t"})
    assert "longer than 3" in bad_args(tool({"c": {"type": "string", "maxLength": 3}}), {"c": "abcd"})
    # a limit written as text is not read: live, a TypeError here would end the delivery
    assert bad_args(tool({"n": {"type": "integer", "minimum": "1"}, "c": {"type": "string", "minLength": "2"}}), {"n": 0, "c": "a"}) is None


def test_the_fake_refuses_a_value_the_real_service_refused():
    def call(samples, name, args, key="k1"):
        return asyncio.run(FakeTarget(TOOLS, Reader(None), {}, samples).call(name, key, args))
    with pytest.raises(Refused, match="channel_unknown"):
        call(SAMPLES, "teamchat_post", {"channel": "#accounts", "text": "hi"})
    ok = call(SAMPLES, "teamchat_post", {"channel": "accounts", "text": "hi"})
    assert "refused" not in ok and ok["channel"] == "accounts"  # a refusal sample is no success reply
    # the refusal did not name the value: a skip refused once does not make that week wrong for everyone
    skip = {"subscription_skip": [({"subscription_id": "S-1", "week": "2026-W11"}, {"refused": "tool error: already_skipped"})]}
    assert call(skip, "subscription_skip", {"subscription_id": "S-2", "week": "2026-W11"})["week"] == "2026-W11"
    # nor do ids and wording: run 1's refunds were refused for amount 0, not for their reason
    pay = {"payments_refund": [({"order_id": "LRO-2", "amount": 0, "reason": "Missing item"}, {"refused": "invalid_args: check arguments order reason"})]}
    assert call(pay, "payments_refund", {"order_id": "LRO-2", "amount": 1250, "reason": "Missing item"})["amount"] == 1250


def test_a_refused_value_beats_a_made_up_reply_and_cannot_be_expected():
    """A check's approval stub that answers any channel would let '#accounts' through the gate; live it is channel_unknown."""
    stub = {"teamchat_post": [{"when": {}, "reply": {"ok": True, "message_id": "M-1"}}]}
    with pytest.raises(Refused, match="channel_unknown"):
        asyncio.run(FakeTarget(TOOLS, Reader(None), stub, SAMPLES).call("teamchat_post", "k1", {"channel": "#accounts", "text": "hi"}))
    assert asyncio.run(FakeTarget(TOOLS, Reader(None), stub, SAMPLES).call("teamchat_post", "k1", {"channel": "accounts", "text": "hi"}))["message_id"] == "M-1"
    case = refund_case(ORDER) | {"expect": {"calls": [{"tool": "teamchat_post", "args": {"channel": "#accounts"}}], "status": "deferred"}}
    p = problems(case, TOOLS, MOLD, SAMPLES)
    assert "refused this value" in p and "channel_unknown" in p
    assert problems(case, TOOLS, MOLD) is None and problems(case | {"expect": {**case["expect"], "calls": [
        {"tool": "teamchat_post", "args": {"channel": "accounts"}}]}}, TOOLS, MOLD, SAMPLES) is None


def test_the_refusal_envelope_names_no_argument():
    """Every run-1 refusal reads {"status": "error", ..., "tool": ...}: an argument called status (with no enum) must not match each one."""
    tools = {"desk_mark": tool({"ticket_id": S, "status": S, "code": S, **KEY})}

    def call(refusal, args):
        samples = {"desk_mark": [({"ticket_id": "T-9", "status": "solved", "code": "X"}, {"refused": refusal})]}
        return asyncio.run(FakeTarget(tools, Reader(None), {}, samples).call("desk_mark", "k1", args))
    args = {"ticket_id": "T-1", "status": "solved", "code": "X"}
    assert call('tool error: {"status": "error", "replayed": false, "response": {"error": "ticket_unknown"}, "tool": "desk_mark"}', args)["ok"]
    assert call('tool error: {"ok": false, "data": null, "error": {"code": "invalid_args", "message": "desk_mark: check arguments"}}', args)["ok"]
    with pytest.raises(Refused, match="status_not_allowed"):  # the error itself names it
        call('tool error: {"status": "error", "response": {"error": "status_not_allowed"}, "tool": "desk_mark"}', args)


def test_nothing_found_on_a_search_is_an_empty_reply_like_the_real_one_not_a_refusal():
    """Rehearsal reh-6: fill stubbed helpdesk_search as refused not_found; the real service answers {"ticket_ids": []}. Both practice
    checks then crashed a sound app, nothing passed, and the safe floor went out instead of the build."""
    from harness.factory.examiner import empty_like

    class L:
        async def json(self, role, system, user, check, **kw):
            return check({"replies": [{"not_found": True}, {"not_found": True}]})
    case = refund_case(ORDER) | {"world": {}}
    holes = [{"tool": "helpdesk_search", "args": {"query": "LKO-1"}}, {"tool": "orders_get", "args": {"order_id": "LKO-9"}}]
    ex = Examiner(L(), TOOLS, SAMPLES, lambda r: None)
    ex.empty = {"helpdesk_search": {"ticket_ids": []}}  # Discovery.empty_shapes: what practice answered when nothing matched
    asyncio.run(ex.fill(MOLD, case, holes))
    assert case["world"]["helpdesk_search"] == [{"when": {"query": "LKO-1"}, "reply": {"ticket_ids": []}}]
    assert case["world"]["orders_get"] == [{"when": {"order_id": "LKO-9"}, "refuse": "not_found"}]  # a get of one record: a refusal
    # with a real reply that holds records, its shape emptied; counts go to 0; a tool with no list in its replies keeps the refusal
    assert empty_like("s", {"s": [({}, {"ids": ["T-1"], "count": 1, "q": "x"})]}) == {"ids": [], "count": 0, "q": "x"}
    assert empty_like("s", {}) is None and empty_like("g", {"g": [({}, {"order": {"id": "O-1"}})]}) is None


def test_a_filled_reply_written_as_quoted_json_is_unpacked_and_a_plain_string_is_refused():
    """Rehearsal reh-5: fill returned each reply as the quoted JSON of the whole call; payments_get became a string and the app crashed."""
    quoted = json.dumps({"tool": "payments_get", "args": {"order_id": "LKO-1"}, "reply": {"paid": 5900, "remaining": 5900}})

    class L:
        def __init__(self, a):
            self.a = a

        async def json(self, role, system, user, check, **kw):
            return check(self.a)
    case = refund_case(ORDER) | {"world": {}}
    holes = [{"tool": "payments_get", "args": {"order_id": "LKO-1"}}]
    assert asyncio.run(Examiner(L({"replies": [{"reply": quoted}]}), TOOLS, SAMPLES, lambda r: None).fill(MOLD, case, holes))
    assert case["world"]["payments_get"][0]["reply"] == {"paid": 5900, "remaining": 5900}
    with pytest.raises(ValueError, match="never a string"):
        asyncio.run(Examiner(L({"replies": [{"reply": "ok"}]}), TOOLS, SAMPLES, lambda r: None).fill(MOLD, refund_case(ORDER) | {"world": {}}, holes))
