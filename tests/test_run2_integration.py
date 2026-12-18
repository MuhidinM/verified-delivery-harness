"""The three groups of run-1 fixes meet here: the real replies shipped in seen_replies.json (factory), the practice probes and the
interview (discovery), and the checks and fakes held to the real replies (examiner, targets). Larkspur run 1 (Fri 2026-12-18) records,
no model, no network."""
import asyncio
import json

from harness.factory.discovery import Discovery, describe_tools
from harness.factory.examiner import problems
from harness.factory.factory import load_seen, with_samples
from harness.factory.targets import FakeTarget, Refused

S = {"type": "string", "minLength": 1}
KEY = {"idempotency_key": S}


def tool(props):
    return {"description": "", "inputSchema": {"type": "object", "properties": props, "required": [k for k in props if k != "idempotency_key"]}}


SERVICES = {
    "orders_get": tool({"order_id": S}),
    "orders_search": tool({"customer": S}),
    "payments_refund": tool({"order_id": S, "amount": {"type": "integer", "minimum": 1}, "reason": S, **KEY}),
    "helpdesk_set_status": tool({"ticket_id": S, "status": {"type": "string", "enum": ["open", "pending", "solved"]}, **KEY}),
    "kitchen_file_packing_report": tool({"week": S, "summary": S, **KEY}),
    "teamchat_post": tool({"channel": S, "text": S, **KEY}),
}
TOOLS = SERVICES | {"view": {"inputSchema": {}}, "ask_person": {"inputSchema": {}}, "practice_reset": tool(KEY)}
# run 1's world_calls.jsonl, as scripts/seen_replies.py ships it: the live order is nested; '#accounts' came back channel_unknown 177 times
ORDER = {"order": {"tz": "Europe/Dublin", "total": 2237, "customer": "cust-LR1", "gift_card": False, "final_sale": False,
                   "delivered_at": "2026-03-02T10:00"}}
CHANNEL_UNKNOWN = ('tool error: {"status": "error", "replayed": false, "response": {"error": "channel_unknown"}, '
                   '"tool": "teamchat_post"}')
SEEN = {"worlds": [{"tools": sorted(SERVICES), "samples": {
    "orders_get": [[{"order_id": "LRO-1"}, ORDER]],
    "kitchen_file_packing_report": [[{"week": "2026-W10", "summary": "Packing report"}, {"ok": True, "week": "2026-W10"}]],
    "teamchat_post": [[{"channel": "#accounts", "text": "Ticket LR-3: approval"}, {"refused": CHANNEL_UNKNOWN}]]}}]}
APPROVAL = "Refunds of \u20ac300.00 or more need my approval in #accounts before money moves."


class Refusal(Exception):
    transient = False


class Practice:
    """The practice copy: it knows the channel 'accounts' (no '#'), and no record."""

    tools = TOOLS

    def __init__(self):
        self.calls = []

    async def call(self, name, args, **kw):
        self.calls.append((name, args))
        if name == "practice_reset":
            return {"ok": True}
        if name == "teamchat_post":
            if args["channel"] != "accounts":
                raise Refusal(CHANNEL_UNKNOWN)
            return {"posted": True, "channel": "accounts"}
        if name == "kitchen_file_packing_report":
            return {"ok": True, "week": args["week"]}
        raise Refusal('tool error: {"error": "not_found"}')


class NoCalls:
    """An analyst that has nothing more to try, as in run 1 at 12:09:09."""

    async def json(self, role, system, user, check, **kw):
        return check({"calls": []})


def started(tmp_path):
    """A new order's discovery as factory.new_product sets it up: the shipped replies of this world behind practice."""
    path = tmp_path / "seen_replies.json"
    path.write_text(json.dumps(SEEN), encoding="utf-8")
    fw = Practice()
    d = Discovery(NoCalls(), fw, lambda r: None)
    d.samples = with_samples(d.samples, load_seen(fw.tools, path), fw.tools)
    return d, fw


def test_the_shipped_replies_reach_the_builder_the_checks_and_the_fakes(tmp_path):
    d, _ = started(tmp_path)
    assert set(d.samples) == {"orders_get", "kitchen_file_packing_report", "teamchat_post"}
    block = describe_tools(TOOLS, d.samples).split("## orders_get ")[1].split("## ")[0]
    assert '"order": {' in block and "NEVER SEEN WORKING" not in block  # the builder copies the nested shape
    mold = {"rules": [{"id": "R2", "text": "Missing items are refunded at the meal's price.", "default": False}], "work": [],
            "tool_class": {"payments_refund": "act", "helpdesk_set_status": "case", "teamchat_post": "talk", "kitchen_file_packing_report": "act"}}

    def case(reply):
        return {"id": "C006", "title": "missing carrots", "rules": ["R2"],
                "event": {"kind": "ticket.created", "virtual_now": "2026-03-03T09:00:00Z", "payload": {"ticket_id": "LR-2", "order_id": "LRO-1"}},
                "world": {"orders_get": [{"when": {"order_id": "LRO-1"}, "reply": reply}]},
                "expect": {"calls": [{"tool": "payments_refund", "args": {"order_id": "LRO-1", "amount": 1250}}], "status": "handled"}}
    assert "not shaped like the real" in problems(case({"total": 1550, "customer": "cust-LR1"}), TOOLS, mold, d.samples)  # run 1's C006
    assert problems(case(ORDER), TOOLS, mold, d.samples) is None
    fake = FakeTarget(TOOLS, None, {}, d.samples)
    try:
        asyncio.run(fake.call("teamchat_post", "esc:LR-3", {"channel": "#accounts", "text": "approval please"}))
        raise AssertionError("the gate let '#accounts' through again")
    except Refused as e:
        assert "channel_unknown" in str(e)


def test_many_practice_replies_do_not_hide_the_live_shape_from_the_builder(tmp_path):
    """Practice replies go first, the shipped ones behind them; describe_tools used to show only the first 8 samples."""
    d, _ = started(tmp_path)
    flat = [({"order_id": f"P-{i}"}, {"total": i, "customer": "cust-P"}) for i in range(8)]
    d.samples["orders_get"] = flat + d.samples["orders_get"]
    block = describe_tools(TOOLS, d.samples).split("## orders_get ")[1].split("## ")[0]
    assert block.count("example:") == 2 and '"order": {' in block


def test_a_shipped_refusal_is_not_a_try_on_the_practice_copy(tmp_path):
    """Run 1 shipped only the refused '#accounts' for teamchat_post. Counted as a try, it kept the analyst's fallback from ever posting on
    practice; a shipped reply that worked (the packing report) still needs no probe."""
    d, fw = started(tmp_path)
    history = []
    asyncio.run(d._try_services("r", "b", SERVICES, history, 1))
    tried = [n for n, _ in fw.calls]
    assert tried.count("teamchat_post") == 1 and "kitchen_file_packing_report" not in tried
    assert any("refused" in r for a, r in d.samples["teamchat_post"] if a.get("channel") == "practice")  # the practice answer is kept too
    asyncio.run(d._probe_untried(SERVICES, history))
    assert [n for n, _ in fw.calls].count("teamchat_post") == 1  # once
    # the channel heard in the interview: '#accounts' is decided by the live refusal, 'accounts' is tried on practice and works
    d.qa = [{"person": "aoife", "question": "q", "answer": APPROVAL}]
    fw.calls.clear()
    asyncio.run(d.probe_channels())
    assert [a["channel"] for n, a in fw.calls if n == "teamchat_post"] == ["accounts"]
    assert d.channels["worked"] == ["teamchat_post accounts"] and d.channels["refused"] == ["teamchat_post #accounts"]


def test_the_interview_ends_even_when_the_channel_probe_fails(tmp_path):
    """The factory calls probe_channels inside a try ('a probe is a lesson'); the interview's own call must not undo that."""
    logged = []

    class World:
        tools = {}
    d = Discovery(None, World(), logged.append, rounds=0)

    async def broken():
        raise TypeError("'<' not supported between instances of 'str' and 'int'")
    d.probe_channels = broken
    asyncio.run(d.interview("Build a box desk.", "", [{"id": "aoife", "name": "Aoife"}]))
    assert logged[-1]["type"] == "probe_failed" and "TypeError" in logged[-1]["error"]


def test_a_practice_value_reads_only_a_minimum_that_is_a_number():
    d = Discovery(None, Practice(), lambda r: None)
    odd = tool({"amount": {"type": "integer", "minimum": "one"}, "rate": {"type": "number", "minimum": 1.5}, "n": {"type": "integer"}})
    assert d._fill(odd, {}) == {"amount": 1, "rate": 2, "n": 1}
