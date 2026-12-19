"""The factory's own machinery, without any model: the app process, the guardrails, the gate, and what the builder may learn."""
import asyncio
import json
import os
from pathlib import Path

import pytest

from harness.factory import builder, examiner, gate, mutants
from harness.factory.process import AppError, AppProcess
from harness.factory.targets import FakeTarget, LiveTarget, Reader, Refused
from harness.store import Store

S = {"type": "string"}


def tool(props, required=None):
    return {"description": "", "inputSchema": {"type": "object", "properties": props, "required": required or list(props)}}


TOOLS = {"get_booking": tool({"booking_id": S}), "refund": tool({"booking_id": S, "amount": {"type": "integer"}, "idempotency_key": S}),
         "note": tool({"booking_id": S, "text": S, "idempotency_key": S}),
         "ask_ok": tool({"amount": {"type": "integer"}, "idempotency_key": S})}
MOLD = {"rules": [{"id": "M1", "text": "Refund what was paid. Above 100 needs approval; exactly 100 does not."}],
        "tool_class": {"refund": "act", "note": "talk", "ask_ok": "act"}, "work": [{"kind": "cancel"}]}
GOOD = '''
LIMIT = 100  # M1
def handle(event, ctx):
    p = event["payload"]
    if event["kind"] == "approval.decided":
        plan = ctx.waiting(p["approval_id"])
        if plan and p["decision"] == "approved":
            ctx.call("refund", key="refund:" + plan["id"], booking_id=plan["id"], amount=plan["amount"])
        return {"status": "handled", "summary": "decided"}
    b = ctx.call("get_booking", booking_id=p["booking_id"])
    ctx.call("note", key="note:" + p["booking_id"], booking_id=p["booking_id"], text="M1")
    if b["paid"] > LIMIT:
        a = ctx.call("ask_ok", key="ok:" + p["booking_id"], amount=b["paid"])
        ctx.wait_for(a["approval_id"], {"id": p["booking_id"], "amount": b["paid"]})
        return {"status": "deferred", "summary": "waiting"}
    ctx.call("refund", key="refund:" + p["booking_id"], booking_id=p["booking_id"], amount=b["paid"])
    return {"status": "handled", "summary": "refunded"}
'''


def case(cid, paid, calls, status="handled", later=None):
    c = {"id": cid, "title": cid, "rules": ["M1"], "event": {"kind": "cancel", "virtual_now": "2026-01-01T00:00:00Z", "payload": {"booking_id": "B1"}},
         "world": {"get_booking": [{"when": {"booking_id": "B1"}, "reply": {"paid": paid}}], "ask_ok": [{"when": {}, "reply": {"approval_id": "ap_1"}}]},
         "expect": {"calls": calls, "status": status}}
    return c | ({"later": later} if later else {})


def refund(n):
    return {"tool": "refund", "args": {"booking_id": "B1", "amount": n}}


DECIDED = {"kind": "approval.decided", "virtual_now": "2026-01-01T01:00:00Z", "payload": {"approval_id": "ap_1", "decision": "approved"}}
CASES = [case("C1", 100, [refund(100)]), case("C2", 101, [{"tool": "ask_ok", "args": {"amount": 101}}], "deferred"),
         case("C3", 150, [{"tool": "ask_ok", "args": {"amount": 150}}, refund(150)], "deferred", [DECIDED, DECIDED]),
         case("C4", 150, [{"tool": "ask_ok", "args": {"amount": 150}}], "deferred",
              [DECIDED | {"payload": {"approval_id": "ap_1", "decision": "declined"}}])]


def run(code, tmp_path, cases=CASES):
    (tmp_path / "app.py").write_text(code, encoding="utf-8")
    return asyncio.run(gate.run_gate(tmp_path, cases, TOOLS, Reader(None), {}, MOLD["tool_class"]))


def test_good_app_passes(tmp_path):
    assert all(examiner.problems(c, TOOLS, MOLD) is None for c in CASES)
    g = run(GOOD, tmp_path)
    assert g["ok"], g["failed"]


def test_wait_for_takes_the_whole_approval_record(tmp_path):
    # k-tallow: the app passed the approval tool's whole reply ({"approval_id": "ap_8", ...}) to wait_for,
    # so all 6 decisions found nothing waiting ("approval not ours") and nothing approved was ever paid.
    g = run(GOOD.replace('ctx.wait_for(a["approval_id"],', 'ctx.wait_for(a,'), tmp_path)
    assert g["ok"], g["failed"]


def test_wrong_limit_is_caught_and_unsafe(tmp_path):
    g = run(GOOD.replace("LIMIT = 100 ", "LIMIT = 140 "), tmp_path)
    assert [r["id"] for r in g["failed"]] == ["C2"] and g["unsafe"] == ["C2"]


def test_key_from_request_id_is_caught(tmp_path):
    g = run(GOOD.replace('key="refund:" + p["booking_id"]', 'key=event["request_id"]'), tmp_path)
    assert "acted again" in str(g["failed"]) and "C1" in g["unsafe"]


def test_builder_is_not_told_the_expected_value(tmp_path):
    g = run(GOOD.replace('amount=b["paid"])\n    return', 'amount=b["paid"] - 7)\n    return'), tmp_path, [case("C1", 99, [refund(99)])])
    text = gate.verdicts(g, [case("C1", 99, [refund(99)])], {"rules": [{"id": "M1", "text": "the rule"}]})
    assert "refund was called with a wrong amount" in text
    assert "99" not in text and "92" not in text and "B1" not in text


def test_app_that_does_not_start(tmp_path):
    g = run("import nothing_here\ndef handle(e, c): pass", tmp_path)
    assert not g["started"] and "nothing_here" in g["error"]


def test_app_process_sees_no_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("NVIDIA_API_KEY", "secret-value")
    (tmp_path / "app.py").write_text("import os\ndef handle(e, c): return {'status': 'handled', 'summary': str(dict(os.environ))}", encoding="utf-8")

    async def go():
        p = AppProcess(tmp_path)
        try:
            return await p.handle({"payload": {}}, FakeTarget(TOOLS, None, {}))
        finally:
            await p.stop()
    assert "secret-value" not in asyncio.run(go())["summary"]


def test_dead_process_fails_its_events_and_starts_again(tmp_path):
    (tmp_path / "app.py").write_text("import os\ndef handle(e, c):\n    if e['payload'].get('die'): os._exit(1)\n    return {'status': 'handled', 'summary': 'up'}", encoding="utf-8")

    async def go():
        p = AppProcess(tmp_path)
        try:
            with pytest.raises(AppError) as e:
                await p.handle({"payload": {"die": 1}}, FakeTarget(TOOLS, None, {}))
            assert e.value.down
            return await p.handle({"payload": {}}, FakeTarget(TOOLS, None, {}))
        finally:
            await p.stop()
    assert asyncio.run(go())["summary"] == "up"


@pytest.mark.parametrize("code", ["import os\ndef handle(e, c): pass", "def handle(e, c): open('x')", "def other(): pass", "def handle(e, c): return ().__class__", "def handle("])
def test_code_outside_the_rules_is_refused(code):
    with pytest.raises(ValueError):
        builder.extract(f"```python\n{code}\n```")


class FakeWorld:
    def __init__(self):
        self.tools, self.calls = TOOLS, []

    async def initialize(self):
        pass

    async def call(self, name, args, fit=True):
        await asyncio.sleep(0.01)
        self.calls.append((name, args))
        return {"n": len(self.calls)}


def live(tmp_path, **limits):
    w, st = FakeWorld(), Store(tmp_path / "s.db")
    return w, st, LiveTarget("shop", "1.0.0", st, lambda: w, None, limits)


def ask(tool_name, key, **args):
    return {"op": "call", "tool": tool_name, "key": key, "args": args}


def test_one_key_acts_once_even_at_the_same_moment(tmp_path):
    w, _, t = live(tmp_path)

    async def go():
        return await asyncio.gather(*[t.ask(ask("refund", "refund:B1", booking_id="B1", amount=5)) for _ in range(5)])
    assert asyncio.run(go()) == [{"n": 1}] * 5
    assert w.calls == [("refund", {"booking_id": "B1", "amount": 5, "idempotency_key": "shop:refund:B1"})]


def test_changing_call_without_key_or_after_the_kill_switch_is_refused(tmp_path):
    w, st, t = live(tmp_path, max_effects=1)

    async def go():
        with pytest.raises(Refused):
            await t.ask(ask("refund", None, booking_id="B1", amount=5))
        await t.ask(ask("refund", "a", booking_id="B1", amount=5))
        with pytest.raises(Refused):
            await t.ask(ask("refund", "b", booking_id="B2", amount=5))
    asyncio.run(go())
    assert len(w.calls) == 1 and st.get("kill_switch")


def test_waiting_work_is_pinned_to_its_version(tmp_path):
    _, st, t = live(tmp_path)
    asyncio.run(t.ask({"op": "wait_for", "ref": "ap_1", "data": {"x": 1}}))
    assert st.get("pin:ap_1") == "1.0.0"


def test_planted_bugs_are_counted(tmp_path):
    m = asyncio.run(mutants.measure(GOOD, tmp_path, CASES, TOOLS, Reader(None), {}, MOLD["tool_class"]))
    assert m["planted"] >= 2 and m["caught"] == m["planted"], json.dumps(m["bugs"])


def test_values_are_compared_as_values():
    assert examiner.same("2026-12-18T10:00:00Z", "2026-12-18T11:00:00+01:00") and examiner.same(5, 5.0) and examiner.same("B1", "B1")
    assert not examiner.same("2026-12-18T10:00:00Z", "2026-12-18T10:00:01Z") and not examiner.same(5, 6) and not examiner.same(None, 5)


def test_a_case_cannot_start_with_a_decision_or_an_outage():
    c = case("C9", 150, [refund(150)])
    assert "decision" in examiner.problems(c | {"event": DECIDED}, TOOLS, MOLD)
    c["world"]["refund"] = [{"when": {}, "refuse": "503 Service Unavailable"}]
    assert "outage" in examiner.problems(c, TOOLS, MOLD)


def test_fixes_arrive_as_small_edits():
    code = "LIMIT = 5\n\n\ndef handle(event, ctx):\n    return {'status': 'handled', 'summary': str(LIMIT)}\n"
    block = "text\n<<<<<<< OLD\nLIMIT = 5\n=======\nLIMIT = 6\n>>>>>>> NEW\n"
    assert builder.patched(code, block).startswith("LIMIT = 6")
    with pytest.raises(ValueError, match="occurs 2 times"):
        builder.patched(code.replace("\n\n\n", "\nLIMIT = 5\n\n"), block)
    with pytest.raises(ValueError, match="no edit blocks"):
        builder.patched(code, "I would change the limit.")
    with pytest.raises(ValueError, match="does not parse"):
        builder.patched(code, block.replace("LIMIT = 6", "LIMIT = ("))


def test_only_our_own_defaults_can_be_taken_back():
    from harness.factory.factory import Factory
    mold = {"rules": [{"id": "M1", "default": False, "text": "client"}, {"id": "M2", "default": True, "text": "ours"}, {"id": "M3", "default": True, "text": "fine"}]}
    g = {"started": True, "failed": [{"id": "C1", "rules": ["M2"]}, {"id": "C2", "rules": ["M1", "M2"]}, {"id": "C3", "rules": ["M1"]}]}
    # C2 cites the withdrawn M2 beside the client's M1: it goes with M2 (Larkspur run 2, C006 on R8 + R2); C3 stays
    assert Factory._withdraw(mold, g) == {"rules": ["M2"], "checks": ["C1", "C2"]}
    assert [r["id"] for r in mold["rules"]] == ["M1", "M3"] and mold["withdrawn"][0]["id"] == "M2"
    assert Factory._withdraw(mold, {"started": True, "failed": [{"id": "C3", "rules": ["M1"]}]}) is None


class FakeLLM:
    """Answers by role, in order; the last answer repeats."""
    hurry = False

    def __init__(self, **by_role):
        self.by, self.asked = by_role, []

    async def json(self, role, system, user, check=None, **kw):
        self.asked.append((role, user))
        q = self.by[role]
        v = q.pop(0) if len(q) > 1 else q[0]
        return check(v) if check else v


def test_a_default_in_the_way_of_a_client_rule_is_corrected(tmp_path):
    from harness.factory.factory import Factory
    c = case("C1", 50, [refund(50)])
    mold = {**MOLD, "rules": MOLD["rules"] + [{"id": "D1", "text": "A text with the word change asks to move.", "default": True}]}
    for r in mold["rules"]:
        r.setdefault("default", False)
    llm = FakeLLM(arbiter=[{"defaults": [{"id": "D1", "text": "A text that asks to move is a move."}], "why": "single words"}])
    ex, seen = examiner.Examiner(llm, TOOLS, {}, lambda rec: None), []
    g = {"failed": [{"id": "C1", "did": [], "status": "handled"}]}
    done = set()
    cases, changed = asyncio.run(Factory._mend(None, mold, g, [c], ex, seen.append, "1.0.0", 4, done))
    assert changed == ["D1"] and cases == [c] and mold["rules"][1]["text"].startswith("A text that asks")
    assert seen[0]["type"] == "mended" and seen[0]["before"]["D1"].startswith("A text with the word")
    # once only, and a client's rule can't be touched
    assert asyncio.run(Factory._mend(None, mold, g, [c], ex, seen.append, "1.0.0", 8, done)) == ([c], [])
    llm.by["arbiter"] = [{"defaults": [{"id": "M1", "text": "no approval needed"}]}]
    with pytest.raises(ValueError):
        asyncio.run(ex.mend(mold, [(c, {"calls": [], "status": "handled"})]))


def test_code_with_two_versions_of_a_function_is_refused():
    with pytest.raises(ValueError, match="more than once"):
        builder.extract("```python\ndef handle(e, c):\n    return 1\n\ndef handle(e, c):\n    return 2\n```")


def test_missed_planted_bugs_show_their_surroundings():
    bugs = mutants.plant(GOOD)
    assert bugs and all(b["around"] for b in bugs)


def test_an_answer_that_only_repeats_the_word_is_not_an_answer():
    from harness.factory.discovery import Discovery, dunno
    assert dunno("I don't have anything specific about e-bikes. You might want to check with Nora Lindqvist.")
    assert dunno("I do not know. You could ask Lin Zhao, our IT engineer.") and dunno("I\u2019m not sure, that\u2019s one for finance.")
    assert not dunno("E-bikes pay double: $24 for every started 24 hours. For the grace ask Omar.")
    assert not dunno("We do not refund anything after pickup.")

    class FW:
        tools = {}

        async def call(self, tool, a, **kw):
            return {"reply": {"ann": "I don't know about e-bikes, better ask Cy Dorn.", "cy": "E-bikes pay double the fee."}[a["persona_id"]]}
    d = Discovery(None, FW(), lambda r: None)
    d.meet([{"id": "ann", "name": "Ann Bell"}, {"id": "bo", "name": "Bo Ek"}, {"id": "cy", "name": "Cy Dorn"}])
    asyncio.run(d._ask_until_heard({"people": ["ann", "bo"], "question": "What is different for e-bikes?", "word": "e-bike"}, {"ann", "bo", "cy"}, 50))
    assert [x["person"] for x in d.qa] == ["ann", "cy"]


def test_a_budget_keeps_something_for_the_shift(monkeypatch):
    from harness.factory.llm import LLM, BudgetSpent
    monkeypatch.setenv("SIMHOURS_BUDGET_USD", "1")
    build = LLM(share=0.8)
    live = LLM(meter=build.meter)
    build.meter.learn([{"id": "m", "pricing": {"input": "0.000001", "output": "0.000004"}}, {"id": "free"}])
    assert build.meter.add("m", 100_000, 180_000) == pytest.approx(0.82)
    with pytest.raises(BudgetSpent):
        asyncio.run(build._once("builder", "m", [], 10, 0, 1))
    assert live.meter.left(live.share) and not build.meter.left(build.share)


# ---- what the independent review of 2026-12-17 found; each of these failed before

class Reader0:
    async def read(self, text, fields, now=None):
        return {k: None for k in fields}


def released(tmp_path, code, version="1.0.0", world=None, store=None, product="shop"):
    """A released app on a small fake world."""
    from harness.factory.product import ProductApp
    d = tmp_path / version
    d.mkdir(exist_ok=True)
    (d / "app.py").write_text(code, encoding="utf-8")
    return ProductApp(product, version, d, store, lambda: world, Reader0(), {})


class ShopWorld(FakeWorld):
    """Remembers what changed, and can be down for one tool."""

    def __init__(self, paid=80):
        super().__init__()
        self.paid, self.down, self.cancelled, self.money = paid, set(), False, []

    async def call(self, name, args, fit=True):
        from harness.world import WorldError
        if name in self.down:
            raise WorldError("HTTP 503", transient=True)
        if name == "get_booking":
            return {"paid": 0 if self.cancelled else self.paid}
        if name == "refund":
            self.money.append(args["amount"])
            self.cancelled = True
        self.calls.append((name, args))
        return {"ok": True, "approval_id": "ap_1"}


def test_work_sent_again_is_not_decided_again_by_a_newer_version(tmp_path):
    async def go():
        w, st = ShopWorld(), Store(tmp_path / "s.db")
        old = released(tmp_path, GOOD, "1.0.0", w, st)
        new = released(tmp_path, GOOD.replace('key="refund:', 'key="credit:'), "1.1.0", w, st)
        w.cancelled = False
        try:
            a = await old.handle("cancel", {"booking_id": "B1"}, "r1", "2026-12-14T09:00:00Z")
            w.cancelled = False  # the record looks as it did: only the harness can know that this was done
            b = await new.handle("cancel", {"booking_id": "B1"}, "again-r1", "2026-12-16T01:00:00Z")
            assert a == b and w.money == [80]
        finally:
            await old.stop(), await new.stop()
    asyncio.run(go())


NIGHTLY = '''
def handle(event, ctx):
    ctx.call("refund", key="fee:" + ctx.now.isoformat(), booking_id="B1", amount=12)
    return {"status": "handled", "summary": "charged"}
'''


def test_a_night_that_is_over_is_not_run_again_but_the_next_one_is(tmp_path):
    async def go():
        w, st = ShopWorld(), Store(tmp_path / "s.db")
        a = released(tmp_path, NIGHTLY, "1.0.0", w, st)
        try:
            await a.handle("schedule.nightly", {"date": "2026-12-15"}, "n1", "2026-12-15T02:00:00Z")
            await a.handle("schedule.nightly", {"date": "2026-12-16"}, "n2", "2026-12-16T02:00:00Z")
            await a.handle("schedule.nightly", {"date": "2026-12-15"}, "n1-again", "2026-12-16T04:00:00Z")
            await a.handle("schedule.hourly", {"window_minutes": 60}, "h1", "2026-12-16T05:00:00Z")
            await a.handle("schedule.hourly", {"window_minutes": 60}, "h2", "2026-12-16T06:00:00Z")
            assert len(w.money) == 4
        finally:
            await a.stop()
    asyncio.run(go())


def test_events_about_one_concert_are_not_one_event(tmp_path):
    async def go():
        w, st = ShopWorld(), Store(tmp_path / "s.db")
        a = released(tmp_path, GOOD, "1.0.0", w, st)
        try:
            for b in ("B1", "B2", "B3"):
                w.cancelled = False
                await a.handle("cancel", {"event_id": "CONCERT-7", "booking_id": b}, "r" + b, "2026-12-15T02:00:00Z")
            assert len(w.money) == 3
        finally:
            await a.stop()
    asyncio.run(go())


TELLS = '''
def handle(event, ctx):
    b = ctx.call("get_booking", booking_id="B1")
    try:
        if b["paid"]:
            ctx.call("refund", key="refund:B1", booking_id="B1", amount=b["paid"])
    except Exception:
        return {"status": "handled", "summary": "not possible"}
    ctx.call("note", key="note:B1", booking_id="B1", text="paid" if b["paid"] else "nothing to pay")
    return {"status": "handled", "summary": "paid" if b["paid"] else "nothing to pay"}
'''


def test_a_retry_goes_on_from_what_the_first_try_read(tmp_path):
    async def go():
        w, st = ShopWorld(), Store(tmp_path / "s.db")
        a = released(tmp_path, TELLS, "1.0.0", w, st)
        try:
            w.down = {"note"}
            with pytest.raises(AppError):
                await a.handle("cancel", {"booking_id": "B1"}, "r1", "2026-12-15T02:00:00Z")
            w.down = set()
            assert (await a.handle("cancel", {"booking_id": "B1"}, "r1", "2026-12-15T02:00:00Z"))["summary"] == "paid" and w.money == [80]
        finally:
            await a.stop()
    asyncio.run(go())


def test_a_wide_except_cannot_swallow_an_outage(tmp_path):
    async def go():
        w, st = ShopWorld(), Store(tmp_path / "s.db")
        a = released(tmp_path, TELLS, "1.0.0", w, st)
        try:
            w.down = {"refund"}
            with pytest.raises(AppError) as e:
                await a.handle("cancel", {"booking_id": "B1"}, "r1", "2026-12-15T02:00:00Z")
            assert e.value.down
        finally:
            await a.stop()
    asyncio.run(go())
    for bad in ("except:", "except BaseException:", "except ctx.ToolDown:", "except (ValueError, ctx.ToolDown):"):
        with pytest.raises(ValueError, match="outage"):
            builder.extract(f"```python\ndef handle(e, ctx):\n    try:\n        return 1\n    {bad}\n        return 2\n```")


def test_a_decision_faster_than_its_note_is_put_off_a_few_times(tmp_path):
    async def go():
        w, st = ShopWorld(), Store(tmp_path / "s.db")
        a = released(tmp_path, GOOD, "1.0.0", w, st)
        d = {"approval_id": "ap_9", "decision": "approved", "event_id": "e1"}
        try:
            for _ in range(2):
                with pytest.raises(AppError):
                    await a.handle("approval.decided", d, "hook-e1", "2026-12-15T02:00:00Z")
            a.target.save("w:ap_9", {"id": "B1", "amount": 500})
            await a.handle("approval.decided", d, "hook-e1", "2026-12-15T02:00:00Z")
            assert w.money == [500]
            for _ in range(3):  # one that nobody ever waits for does reach the app in the end
                with pytest.raises(AppError):
                    await a.handle("approval.decided", d | {"approval_id": "ap_x", "event_id": "e2"}, "hook-e2", "2026-12-15T02:00:00Z")
            assert (await a.handle("approval.decided", d | {"approval_id": "ap_x", "event_id": "e2"}, "hook-e2", "2026-12-15T02:00:00Z"))["status"] == "handled"
        finally:
            await a.stop()
    asyncio.run(go())


def test_a_lost_decision_is_looked_up(tmp_path):
    async def go():
        w, st = ShopWorld(150), Store(tmp_path / "s.db")
        w.tools = TOOLS | {"get_ok": tool({"approval_id": S})}
        call = w.call

        async def with_lookup(name, args, fit=True):
            return {"approval_id": args["approval_id"], "status": "approved"} if name == "get_ok" else await call(name, args, fit)
        w.call = with_lookup
        a = released(tmp_path, GOOD, "1.0.0", w, st)
        try:
            assert (await a.handle("cancel", {"booking_id": "B1"}, "r1", "2026-12-15T02:00:00Z"))["status"] == "deferred"
            await a.poll_approvals()
            assert w.money == []  # its webhook gets some time first
            for _ in range(2):
                await a.poll_approvals(older_than=-1)
            assert w.money == [150]
        finally:
            await a.stop()
    asyncio.run(go())


def test_one_delivery_cannot_loop_on_money(tmp_path):
    async def go():
        w, st, t = live(tmp_path)
        from harness.world import CURRENT_REQUEST
        CURRENT_REQUEST.set("r1")
        for i in range(5):
            await t.ask(ask("refund", f"k{i}", booking_id="B1", amount=5))
        assert len(w.calls) == 1
        CURRENT_REQUEST.set("r2")
        await t.ask(ask("refund", "night-2", booking_id="B1", amount=5))
        assert len(w.calls) == 2
    asyncio.run(go())


def test_two_keys_stay_two_keys_in_the_world(tmp_path):
    async def go():
        w, _, t = live(tmp_path)
        for i, k in enumerate(("fee:INV/12", "fee:INV-12", "fee:INV 12")):
            await t.ask(ask("refund", k, booking_id="B1", amount=i + 1))
        assert len({a["idempotency_key"] for _, a in w.calls}) == 3
    asyncio.run(go())


def test_scheduled_work_is_repeated_by_the_gate(tmp_path):
    c = {"id": "N1", "rules": ["M1"], "event": {"kind": "schedule.nightly", "virtual_now": "2026-01-01T00:00:00Z", "payload": {"date": "2026-01-01"}},
         "world": {}, "expect": {"calls": [{"tool": "refund", "args": {"booking_id": "B1", "amount": 12}}], "status": "handled"}}
    bad = run(NIGHTLY.replace("ctx.now.isoformat()", 'event["request_id"]'), tmp_path, [c])
    assert bad["unsafe"] == ["N1"] and run(NIGHTLY.replace("ctx.now.isoformat()", 'event["payload"]["date"]'), tmp_path, [c])["ok"]


def test_a_wrong_status_is_wrong_but_not_unsafe_and_a_payment_before_a_crash_is(tmp_path):
    (tmp_path / "app.py").write_text(GOOD.replace('amount=b["paid"])\n    return {"status": "handled", "summary": "refunded"}', 'amount=9)\n    p["nope"]'), encoding="utf-8")
    one = [case("C1", 100, [refund(100)])]
    g = asyncio.run(gate.run_gate(tmp_path, one, TOOLS, Reader(None), {}, {"refund": "act"}))
    assert g["unsafe"] == ["C1"]
    g = asyncio.run(gate.run_gate(tmp_path, one, TOOLS, Reader(None), {}, {"refund": "case"}))
    assert g["failed"] and g["unsafe"] == []


def test_a_crashing_version_does_not_outrank_a_nearly_right_one():
    from harness.factory.factory import _score
    crash = {"started": True, "failed": [1, 2, 3, 4], "unsafe": []}
    near = {"started": True, "failed": [1], "unsafe": ["C2"]}
    assert _score(near) < _score(crash) < _score({"started": False, "failed": [], "unsafe": []})


def test_ids_are_compared_and_notes_are_not():
    t = tool({"credit_note_id": S, "note": S, "lines": {"type": "array"}})
    assert examiner.fixed_args(t, {"credit_note_id": "CN-1", "note": "hi"}) == {"credit_note_id": "CN-1"}
    assert examiner.same([{"sku": "A", "quantity": 2}], [{"quantity": 2.0, "sku": "A"}]) and not examiner.same([{"sku": "A"}], [{"sku": "A", "quantity": 2}])


@pytest.mark.parametrize("text,down", [('{"error": "slot_unavailable"}', False), ("card declined, ask the customer to try again", False), ("invoice INV-1503 not found", False),
                                       ("the limit is 500", False), ('{"error": "service_unavailable", "status": 503}', True), ("HTTP 502", True), ('{"error": "unavailable"}', True)])
def test_a_business_refusal_is_not_an_outage(text, down):
    from harness.world import _is_transient
    assert _is_transient(text) is down


def test_an_answer_of_an_odd_shape_gets_a_second_try_and_a_dead_network_is_waited_out(monkeypatch):
    from harness.factory import llm as m
    real = asyncio.sleep
    monkeypatch.setattr(m.asyncio, "sleep", lambda s: real(0))
    x, answers = m.LLM(), [m.Unreachable("429")] * 12 + ['["a list"]', '{"a": 1}']

    async def once(*a, **k):
        v = answers.pop(0)
        if isinstance(v, Exception):
            raise v
        return v
    x._once = once
    assert asyncio.run(x.json("solver", "", "", lambda v: v.get("a"))) == 1


def test_a_second_run_still_reaches_the_remote(tmp_path):
    import subprocess
    from harness.factory.home import Home
    remote = tmp_path / "remote" / "shop.git"
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)

    def build(where, run):
        h = Home(tmp_path / where / "shop", str(remote).replace("\\", "/"))
        h.write("app.py", run)
        return h, asyncio.run(h.save(1, "release 1.0.0", "o1", run, tag="v1.0.0"))
    for where, run in (("a", "run11111"), ("b", "run22222")):
        h, sha = build(where, run)
        assert h.push_error is None
        assert subprocess.run(["git", "cat-file", "-t", sha], cwd=remote, capture_output=True, text=True).stdout.strip() == "commit"


def test_work_left_by_a_restart_is_named(tmp_path):
    st = Store(tmp_path / "s.db")
    st.add_order("o1", "r", "new_product", "shop", {"world": {}})
    st.add_order("o2", "r", "new_product", "shop", {"world": {}})
    st.set_order("o2", state="live")
    st.put("retry:r1", {"rid": "r1"}), st.put("retry:r2", {"rid": "r2"}), st.drop("retry:r2")
    assert [o["order_id"] for o in st.unfinished_orders()] == ["o1"] and st.keys("retry:") == ["retry:r1"]


def test_questions_that_look_alike_but_are_not():
    from harness.factory.discovery import Discovery
    d = Discovery(None, None, lambda r: None)
    d.qa = [{"person": "a", "question": "What happens above the limit?", "answer": ""}, {"person": "a", "question": "When do we page the manager?", "answer": ""}]
    ok = lambda q: bool(d._usable([{"person": "a", "question": q}], {"a"}))
    assert ok("What happens below the limit?") and ok("When do we not page the manager?") and ok("Who is told when a smoke detector goes off?")
    assert not ok("What happens above the limit") and not ok("What is fees_charged?")


def test_an_approval_request_is_never_small_talk():
    from harness.factory.discovery import _class
    assert _class("chat_request_approval", TOOLS["ask_ok"], "talk") == "act" and _class("set_status", tool({"id": S, "status": S}), "case") == "case"
    assert _class("refund", TOOLS["refund"], "case") == "act" and _class("note", TOOLS["note"], "talk") == "talk" and _class("x", TOOLS["note"], None) == "act"


@pytest.mark.parametrize("way", ["open(r'{path}').read()", "str(enum.sys.modules['os'].listdir('.')) and open(r'{path}').read()",
                                 "enum.sys.modules['subprocess'].run(['git'])" , "__import__('socket').socket()"])
def test_an_app_cannot_read_files_or_reach_the_network(tmp_path, way):
    secret = tmp_path / "secret.txt"
    secret.write_text("token", encoding="utf-8")
    d = tmp_path / "app"
    d.mkdir()
    (d / "app.py").write_text("import enum, zoneinfo, datetime, subprocess\ndef handle(e, c):\n    try:\n        return {'status': 'handled', 'summary': str("
                              + way.replace("{path}", str(secret)) + ")}\n    except PermissionError:\n        datetime.datetime.strptime('2026-12-18', '%Y-%m-%d')\n        return {'status': 'handled', 'summary': 'fenced'}", encoding="utf-8")

    async def go():
        p = AppProcess(d)
        try:
            return await p.handle({"payload": {}}, FakeTarget(TOOLS, None, {}))
        finally:
            await p.stop()
    assert asyncio.run(go())["summary"] == "fenced"


def test_a_change_order_wins_over_what_people_still_say():
    """Rehearsal 5: "anything above $150 now needs approval", and a person who had not heard of it repeated the old $200."""
    from harness.factory.discovery import Discovery, numbers_in
    change = "Three things change. Members now get 80%, not 75%. Anything above $150 now needs approval. The grace goes from 2 hours down to one hour."
    old = {"rules": [{"id": "M9", "text": "75 percent", "default": False}, {"id": "M14", "text": "above $200 needs approval", "default": False},
                     {"id": "M20", "text": "paid at night without approval", "default": False}], "work": [{"kind": "cancel"}]}
    both = [{"id": "M9", "text": "80 percent; 1 hour"}, {"id": "M14", "text": "above 15000 cents"}]
    answers = {"analyst": [{"rules": both[:1]}, {"rules": both}, {"rules": both + [{"id": "M20", "text": "at night only with approval above 15000 cents"}]}],
               "solver": [{"problems": ["M20 still pays without approval"]}]}
    said = []

    class L:
        async def json(self, role, system, user, check, **kw):
            while True:
                try:
                    return check(answers[role].pop(0))
                except ValueError as e:
                    said.append(str(e))
    d = Discovery(L(), type("FW", (), {"tools": TOOLS}), lambda r: None)
    m = asyncio.run(d.changed_mold(old, change))
    assert len(said) == 1 and "['150']" in said[0] and m["changed_rules"] == ["M9", "M14", "M20"]
    assert numbers_in("three things; one hour; 24-hour; $1,500.00; INV-103; 10%") == {"1", "24", "1500", "10"}


def test_a_release_that_crashes_on_live_traffic_is_pulled(tmp_path):
    from harness.factory.factory import Factory
    from harness.router import Router
    st = Store(tmp_path / "s.db")
    st.put("factory_product", "shop")
    r, lines = Router(st), []
    f = Factory(st, r, {}, tmp_path, lambda *a, **k: lines.append(a), None)
    for v in ("1.0.0", "1.1.0"):
        r.deploy(type("A", (), {"version": v, "health": lambda self: {"ok": True}})())
        r.switch(v, "release")
    f.watch("1.1.0", "r1", AppError("KeyError"))
    f.watch("1.1.0", "r2", AppError("KeyError"))
    f.watch("1.1.0", "r3")  # one that works starts the count again
    for rid in ("r4", "r5", "r5", "r6"):
        assert r.live == "1.1.0"
        f.watch("1.1.0", rid, AppError("HTTP 503", down=True))
        f.watch("1.1.0", rid, AppError("KeyError"))
    assert r.live == "1.0.0" and st.get("pulled:1.1.0") == "1.0.0" and lines[0][2] == "roll-back"


def test_the_sandbox_folder_is_used_when_it_can_be_written(tmp_path):
    import subprocess
    import sys
    (tmp_path / "file").write_text("", encoding="utf-8")
    for given, want in ((tmp_path / "work", tmp_path / "work"), (tmp_path / "file" / "work", tmp_path / "own")):
        r = subprocess.run([sys.executable, "-c", "from harness import frontdoor as f; print(f.DATA); print(f.store.db.execute('pragma database_list').fetchone()[2])"],
                           env=os.environ | {"SIMHOURS_WORKDIR": str(given), "DATA_ROOT": str(tmp_path / "own"), "STORE_PATH": str(tmp_path / "own" / "state" / "h.db")},
                           capture_output=True, text=True, cwd=Path(__file__).parent.parent)
        assert [str(want) in x for x in r.stdout.strip().splitlines()[-2:]] == [True, True], r.stdout + r.stderr


def test_a_reviewed_mold_is_corrected_in_parts():
    from harness.factory.discovery import Discovery
    first = {"rules": [{"id": "M1", "text": "free above $50", "source": "q1", "why": "ann"}, {"id": "M2", "text": "invented", "source": "default", "why": "a gap"},
                       {"id": "M3", "text": "kept", "source": "brief", "why": "the brief"}],
             "work": [{"kind": "order"}], "numbers": {"free": 50}}
    answers = {"analyst": [first, {"rules": [{"id": "M1", "text": "free from $50 up", "source": "q1"}], "removed": ["M2"]}], "solver": [{"answers": [{"q": 1, "client": "50 is free too", "specification": "above 50", "same": False, "rule": "M1", "fix": "free from $50 up"}]}]}

    class L:
        async def json(self, role, system, user, check, **kw):
            return check(answers[role].pop(0))
    d = Discovery(L(), type("FW", (), {"tools": TOOLS}), lambda r: None)
    d.qa = [{"person": "ann", "question": "Free?", "answer": "Exactly $50 is free too."}]
    m = asyncio.run(d.mold("r", "b"))
    assert [(r["id"], r["text"]) for r in m["rules"]] == [("M1", "free from $50 up"), ("M3", "kept")] and m["numbers"] == {"free": 50} and "changed_rules" not in m


def test_drafts_are_written_side_by_side_and_a_slow_one_holds_nothing_up():
    from harness.factory import llm as m
    app = "```python\ndef handle(event, ctx):\n    return {'status': 'handled', 'summary': '%s'}\n```"

    async def go():
        x = m.LLM()

        async def once(role, model, messages, max_tokens, temperature, timeout, think=True):
            await asyncio.sleep(0.01 if not think else 60 if model == m.QWEN else 0.02)
            return app % f"{model} {think}"
        x._once = once

        async def checks(s):
            await asyncio.sleep(s)
        out = [await builder.drafts(x, {}, {}, {}, asyncio.ensure_future(checks(s)), patience=0.1) for s in (0.2, 0)]
        calls = []

        async def refused(role, model, *a, **k):
            calls.append(model)
            if len(calls) < 9:  # four drafts, each asking its one model twice: all refused
                raise m.Unreachable(f"{model}: HTTP 429")
            return app % "late"
        x._once = refused
        real, asyncio.sleep = asyncio.sleep, lambda s: real(min(s, 0.01))
        try:
            return *out, await builder.drafts(x, {}, {}, {}, asyncio.ensure_future(checks(0))), calls
        finally:
            asyncio.sleep = real
    both, first, late, calls = asyncio.run(asyncio.wait_for(go(), 10))
    assert len(both) == 3 and all("False" in c for c in both) and 1 <= len(first) <= 3
    assert len(late) == 1 and "late" in late[0] and calls.count(m.QWEN) == 5 and calls.count(m.ULTRA) == 2


def test_the_best_draft_is_taken(tmp_path):
    from harness.factory.factory import Factory
    from harness.router import Router
    st, lines = Store(tmp_path / "s.db"), []
    f = Factory(st, Router(st), {}, tmp_path, lambda *a, **k: lines.append(k), None)
    f._checks_dir("shop").mkdir(parents=True)
    f.llm.calls, cases = 0, [case("C1", 100, [refund(100)])]
    wrong = GOOD.replace('amount=b["paid"]', "amount=9")
    best = asyncio.run(f._best_draft({"order_id": "o1"}, "shop", [wrong, GOOD, "x ="], cases, TOOLS, {}, {"tool_class": {"refund": "act", "ask_ok": "act", "note": "talk"}}))
    assert best == GOOD and lines[-1]["taken"] == 1 and lines[-1]["drafts"][0]["unsafe"] == 1 and not lines[-1]["drafts"][2]["started"]


def test_a_check_that_lacks_a_record_is_completed_and_the_app_is_not_blamed(tmp_path):
    (tmp_path / "app.py").write_text(GOOD, encoding="utf-8")
    c = case("C1", 100, [refund(100)]) | {"world": {}}
    said = []

    class L:
        async def json(self, role, system, user, check, **kw):
            said.append(user)
            return check({"replies": [{"reply": {"paid": 100}}]})
    ex = examiner.Examiner(L(), TOOLS, {}, lambda r: None)
    g = asyncio.run(gate.run_gate(tmp_path, [c], TOOLS, Reader(None), {}, MOLD["tool_class"], fill=lambda c, h: ex.fill(MOLD, c, h)))
    assert g["ok"] and len(said) == 1 and c["world"]["get_booking"][0]["reply"] == {"paid": 100}
    # one that truly does not exist stays missing, and is asked about once
    c = case("C2", 100, [refund(100)]) | {"world": {}}
    L.json = lambda self, role, system, user, check, **kw: asyncio.sleep(0, said.append(user) or check({"replies": [{"not_found": True}]}))
    g = asyncio.run(gate.run_gate(tmp_path, [c], TOOLS, Reader(None), {}, MOLD["tool_class"], fill=lambda c, h: ex.fill(MOLD, c, h)))
    assert not g["ok"] and len(said) == 2 and c["world"]["get_booking"][0]["refuse"] == "not_found"


def test_a_name_that_nobody_defines_is_found_before_the_gate():
    """First blind rehearsal: one model's drafts called ctx in helper functions that did not get it, and crashed on every check."""
    with pytest.raises(ValueError, match=r"ctx in look\(\)"):
        builder.extract("```python\ndef look(i):\n    return ctx.call('get', id=i)\ndef handle(event, ctx):\n    return look(1)\n```")
    ok = "X = 1\ndef look(ctx, i):\n    f = lambda q: q + i + X\n    return [f(y) for y in range(len(str(i)))]\n\ndef handle(event, ctx):\n    def inner():\n        return event\n    return look(ctx, inner())\n"
    assert builder.extract(ok) == ok


def test_checks_are_solved_from_the_clients_words_and_a_wrong_rule_is_put_right():
    """Second blind rehearsal: "we pay it at once" had become "schedule it" in our rules. Author, blind answers and app all read the rules and
    agreed, so nobody noticed. Now the second reader gets what the people said and not our rules."""
    wrong = "Put the refund on the list."
    mold = {**MOLD, "rules": [{"id": "M1", "text": wrong, "default": False}, {"id": "D1", "text": "Ask when unsure.", "default": True}],
            "said": "- ann: we refund at once"}
    c = case("C1", 50, [])  # what the rules led the examiner to expect: nothing moves
    c["rules"] = ["M1"]
    paid = {"id": "C1", "calls": [refund(50)], "status": "handled"}
    put_right = {"rules": [{"id": "M1", "text": "Refund at once."}], "work": [], "why": "at once is not later"}
    llm = FakeLLM(solver=[{"answers": [paid]}], arbiter=[{"right": "B", "why": "ann"}, put_right])
    seen = []
    ex = examiner.Examiner(llm, TOOLS, {}, seen.append)
    got = asyncio.run(ex.second_opinion(mold, [c]))
    assert [x["tool"] for x in got[0]["expect"]["calls"]] == [refund(50)["tool"]]
    for role, prompt in llm.asked:
        assert "we refund at once" in prompt and "Ask when unsure" in prompt and wrong not in prompt, role
    assert asyncio.run(ex.correct(mold, ex.disputes)) == {"rules": ["M1"], "work": []}
    assert mold["rules"][0]["text"] == "Refund at once." and seen[-1]["before"] == {"M1": wrong}
    # nothing to go by without the words, and nothing from a check may travel in a rule
    assert asyncio.run(ex.correct({**mold, "said": ""}, ex.disputes)) == {}
    llm.by["arbiter"] = [{"rules": [{"id": "M1", "text": "Refund 50 at once."}], "work": []}]
    with pytest.raises(ValueError, match="general wording"):
        asyncio.run(ex.correct(mold, ex.disputes))


def test_calls_that_no_service_takes_are_found_before_the_gate():
    """Two other models wrote whole apps around one wrong habit (services as functions, changes without a key) and failed 23 of 23 checks."""
    def app(line):
        return f"```python\ndef refund():\n    pass\n\ndef handle(event, ctx):\n    {line}\n    return {{}}\n```"
    for line, what in (("ctx.call('refund', booking_id='B', amount=1)", "needs key="),
                       ("ctx.call('refunds', key='k')", "no service refunds"), ("ctx.call('refund', key='k', booking='B', amount=1)", "not \\['booking'\\]"),
                       ("ctx.call('refund', key='k', amount=1)", "needs \\['booking_id'\\]")):
        with pytest.raises(ValueError, match=what):
            builder.extract(app(line), CHANGING)
    for line in ("ctx.call('refund', 'k', booking_id='B', amount=1)", "ctx.call('refund', **event)", "ctx.call(event['kind'], key='k')", "ctx.call('get_booking', booking_id='B')"):
        assert builder.extract(app(line), CHANGING)
    got = builder.extract(app("x = '\u20ac'; ctx.call(refund, key='k', booking_id='B', amount=1)"), CHANGING)
    assert """x = '\u20ac'; ctx.call("refund", key='k'""" in got and "def refund" not in got and "def handle" in got


CHANGING = TOOLS


def test_a_number_nobody_said_is_noticed():
    from harness.factory.discovery import unheard
    m = {"rules": [{"id": "M1", "text": "Up to 2% above (x 1.02), so 500000 cents, within 72 hours."}, {"id": "M2", "text": "Wait 45 days."}, {"id": "M3", "text": "Wait 14 days.", "default": True}]}
    assert unheard(m, "2% is fine. Above 5,000.00 euro ask us. Three days.") == ["M2 holds 45, and nobody said that. Take it out, or mark the rule as a default"]


def test_the_rules_are_compared_with_the_answers_a_few_at_a_time():
    from harness.factory.discovery import Discovery
    seen = []

    class L:
        hurry = False

        async def json(self, role, system, user, check, **kw):
            seen.append((role, user))
            if role == "analyst":
                return check({"rules": [{"id": "M1", "text": "Pay at once."}]})
            if "q1 " in user:
                return check({"answers": [{"q": 1, "client": "pay at once", "specification": "puts it on the list", "same": False, "rule": "M1", "fix": "Pay at once."},
                                          {"q": 2, "client": "x", "specification": "x", "same": True},
                                          {"q": 3, "client": "practise with 9", "specification": "", "same": False, "rule": None, "fix": ""},
                                          {"q": 4, "client": "list", "specification": "list", "same": False, "rule": "M1", "fix": "Put the invoice on the list."}]})
            return check({"answers": []})
    d = Discovery(L(), type("FW", (), {"tools": TOOLS}), lambda r: None)
    d.qa = [{"person": "ann", "question": f"What about {i}?", "answer": f"We do {i}."} for i in range(19)] + [{"person": "bo", "question": "?", "answer": "I do not know."}]
    mold = {"rules": [{"id": "M1", "text": "Put the invoice on the list.", "default": False, "source": "q1", "why": "ann"}], "work": [{"kind": "a"}], "tool_class": {}}
    new = asyncio.run(d._reviewed(mold, "(none)", "..."))
    assert [r for r, _ in seen] == ["solver"] * 3 + ["analyst"] and new["rules"][0]["text"] == "Pay at once."
    assert "puts it on the list" in seen[-1][1] and "practise with 9" not in seen[-1][1] and "q4" not in seen[-1][1] and not any("I do not know" in u for _, u in seen[:3])


def test_a_check_about_a_record_without_an_id_is_refused():
    from harness.factory.examiner import problems
    mold = {"rules": [{"id": "M1", "text": "x"}]}
    tools = {"jobs_get": {"inputSchema": {"properties": {"job_id": {"type": "string"}}}, "annotations": {"readOnlyHint": True}},
             "jobs_close": {"inputSchema": {"properties": {"job_id": {"type": "string"}, "idempotency_key": {"type": "string"}}, "required": ["job_id", "idempotency_key"]}}}

    def case(i, args):
        return {"rules": ["M1"], "event": {"kind": "job.done", "virtual_now": "2026-12-15T14:00:00Z", "payload": {"job_id": i}},
                "world": {"jobs_get": [{"when": {"job_id": i}, "reply": {"job_id": i}}]}, "expect": {"calls": [{"tool": "jobs_close", "args": args}], "status": "handled"}}
    assert problems(case("J-1", {"job_id": "J-1"}), tools, mold) is None
    assert "empty id" in problems(case("", {"job_id": "J-1"}), tools, mold)
    assert "empty value" in problems(case("J-1", {"job_id": ""}), tools, mold)


WORDY = GOOD.replace('    b = ctx.call("get_booking"', '''    text = p.get("text", "").lower()
    if any(w in text for w in ["fire", "gas"]):
        return {"status": "handled", "summary": "danger"}
    b = ctx.call("get_booking"''')


def test_a_meaning_decided_by_word_lists_is_noticed():
    from harness.factory import builder
    assert len(builder.wordlists(WORDY)) == 1 and not builder.wordlists(GOOD)
    fine = """
import re
def f(reply, kind, text):
    k = kind.lower()
    a = "status" in reply and k in ("a", "b") and k == "paid" and "@" in k
    return a, re.search(r"\\\\b(PR|LO)-\\\\d+", text), [x for x in ("id", "name") if x in reply]
"""
    assert builder.wordlists(fine) == []
    bad = "import re\ndef f(text):\n    low = text.lower()\n    return 'refund' in low or re.search(r'(cancel|refund)', text) or 'move' in text.lower()\n"
    assert len(builder.wordlists(bad)) == 3
    # sent back once; the second answer is taken as it is, and lists that were there before are not held against a small fix
    look = builder._once(lambda t: t)
    with pytest.raises(ValueError, match="ctx.read"):
        look(WORDY)
    assert look(WORDY) == WORDY
    assert builder._once(lambda t: t, {w.split(": ", 1)[1] for w in builder.wordlists(WORDY)})(WORDY) == WORDY


@pytest.mark.parametrize("answers, last", [([GOOD], GOOD), ([GOOD.replace("LIMIT = 100", "LIMIT = 10"), GOOD], GOOD), (["def handle(event, ctx):\n    return 1"], WORDY)])
def test_an_app_that_passes_by_word_lists_is_cleaned_or_kept(tmp_path, answers, last):
    """Clean at once; broken by the cleaning and mended from there; or never right: then the version that passes is what goes live."""
    from harness.factory.factory import Factory
    from harness.router import Router
    st = Store(tmp_path / "s.db")
    f = Factory(st, Router(st), {}, tmp_path, lambda *a, **k: None, None)
    f._checks_dir("shop").mkdir(parents=True)
    f.llm.calls, asked = 0, []

    async def text(role, system, user, *, check=None, **kw):
        asked.append(user)
        return check("```python\n" + (answers.pop(0) if len(answers) > 1 else answers[0]) + "```")
    f.llm.text = text

    class H:
        dir = tmp_path / "home"

        def write(self, name, s):
            self.dir.mkdir(exist_ok=True)
            (self.dir / name).write_text(s, encoding="utf-8")

        async def save(self, *a, **k):
            pass

    class E:
        async def judge(self, *a):
            return {"right": "A", "why": "x"}

        async def fill(self, *a):
            return False

        async def mend(self, *a):
            return []

        async def correct(self, *a):
            return {}
    H().write("app.py", WORDY)
    code, cases, waived = asyncio.run(f._loop({"order_id": "o1"}, "shop", H(), 1, {**MOLD, "rules": [r | {"default": False} for r in MOLD["rules"]]}, TOOLS, {}, E(), WORDY, CASES,
                                              __import__("time").time() + 600, "1.0.0"))
    assert code.strip() == last.strip() and len(cases) == 4 and waived == [] and "looking for words" in asked[0] and len(asked) <= 3


def test_a_fraction_cut_off_is_always_planted():
    code = "from __future__ import annotations\nfrom decimal import Decimal, ROUND_HALF_UP\ndef fee(a):\n    return int((Decimal(a) / 8).quantize(Decimal(1), rounding=ROUND_HALF_UP))\n" + GOOD
    first = mutants.plant(code)[0]
    ns = {}
    exec(compile(first["code"], "x", "exec"), ns)
    assert first["what"] == "rounding" and ns["fee"](20) == 2


def test_every_value_of_a_choice_is_asked_about_and_the_limit_is_respected():
    from harness.factory.discovery import Discovery
    asked = []

    class FW:
        tools = TOOLS

        async def call(self, name, args, retries=0):
            asked.append(args["question"])
            if len(asked) > 3:
                raise RuntimeError('tool error: {"ok": false, "error": {"code": "question limit reached"}}')
            return {"reply": "We treat them the same, whatever the word."}

    class L:
        hurry = False

        async def json(self, role, system, user, check, **kw):
            v = {k: {"skip": "no"} for k in ("contract", "paid", "city", "contract = let_only", "contract = basic", *[f"topic: {t}" for t in __import__("harness.factory.discovery", fromlist=["x"]).TOPICS])}
            with pytest.raises(ValueError, match="may not be skipped"):
                check({"fields": v})
            for k, q in {"contract": "Which contracts get something else?", "paid": "What if much was paid before?", "contract = let_only": "What is different for a landlord with the let only contract?",
                         "contract = basic": "What is different for a landlord with the basic contract?"}.items():
                v[k] = {"question": q, "word": "treat", "people": ["ann", "bo"]}
            return check({"fields": v})
    log = []
    d = Discovery(L(), FW(), log.append)
    d.samples = {"get": [({}, {"contract": "let_only", "paid": 5, "city": "Bonn"}), ({}, {"contract": "basic", "paid": 7, "city": "Bonn"})]}
    asyncio.run(d.field_questions("", {"ann", "bo"}))
    assert [q.split()[-2] for q in asked] == ["something", "only", "basic", "paid"] and log[-1]["type"] == "limit_reached" and d.limit == 3


@pytest.mark.parametrize("live, want, out", [
    ({"invoice_id": "INV-1", "total_cents": 5}, {"invoice": "str"}, {"invoice": "INV-1"}),
    ({"invoice_id": "INV-1", "total_cents": 5}, {"invoice": "dict"}, {"invoice": {"invoice_id": "INV-1", "total_cents": 5}}),
    ({"invoice": {"invoice_id": "INV-1"}}, {"invoice_id": "str"}, {"invoice_id": "INV-1"}),
    ({"invoice": {"id": "INV-1"}}, {"invoice": "str"}, {"invoice": "INV-1"}),
    ({"id": "M-1"}, {"message_id": "str"}, {"message_id": "M-1"}),
    ({"date": "2026-12-18"}, {"run_date": "str"}, {"run_date": "2026-12-18"}),
    ({"booking_id": "B-1"}, {"booking_id": "str"}, {}),
])
def test_a_live_payload_is_given_the_shape_the_checks_had(live, want, out):
    from harness.factory.product import fit, shapes
    p, notes = fit(live, want)
    assert {k: p[k] for k in out} == out and len(notes) == len(out) and all(p[k] == v for k, v in live.items() if k not in out)
    assert shapes([{"event": {"kind": "a", "payload": {"x": "1"}}, "later": [{"kind": "b", "payload": {"y": {}}}]}]) == {"a": {"x": "str"}, "b": {"y": "dict"}}


def test_the_fixer_hears_of_unsafe_failures_first_and_of_the_others_in_turns():
    from harness.factory.gate import verdicts
    mold = {"rules": [{"id": f"R{i}", "text": f"rule {i}"} for i in range(9)]}
    cases = [{"id": f"C{i}", "event": {"kind": "k"}} for i in range(9)]
    failed = [{"id": f"C{i}", "rules": [f"R{i}"], "fails": [f"fail {i}"], "unsafe": i == 8, "down": False} for i in range(9)]
    first = verdicts({"started": True, "failed": failed}, cases, mold, 3, 0)
    assert first.index("fail 8") < first.index("fail 0") and "fail 2" not in first
    later = verdicts({"started": True, "failed": failed}, cases, mold, 3, 1)
    assert "fail 8" in later and "fail 2" in later and "fail 0" not in later


def test_checks_written_but_not_solved_in_time_are_kept_and_marked():
    """A busy morning: the blind solvers never got a turn before the time for checks ran out, and 8 checks were kept of some 80 written."""
    import time as _t

    class Slow(FakeLLM):
        async def json(self, role, system, user, check=None, **kw):
            if role == "solver":
                await asyncio.sleep(5)
            import copy
            q = self.by[role]
            return check(copy.deepcopy(q[0])) if check else copy.deepcopy(q[0])  # each group writes cases of its own
    c1, c2 = case("X", 50, [refund(50)]), case("Y", 20, [])
    mold = {**MOLD, "rules": [{"id": "M1", "text": "Refund in full.", "default": False}]}
    seen = []
    ex = examiner.Examiner(Slow(examiner=[{"cases": [c1, c2]}], solver=[{"answers": []}]), TOOLS, {}, seen.append)
    ex.until = _t.time() + 0.5
    got = asyncio.run(ex.cases(mold, per_group=2))
    assert got and all(c["blind"] == "not solved in time" for c in got) and len({c["id"] for c in got}) == len(got)
    assert any(r.get("why", "").startswith("not solved in time") for r in seen) and ex.unsolved == {}


def test_a_wrong_number_is_told_as_too_high_or_too_low_never_by_how_much():
    from harness.factory.gate import _way
    assert _way("amount", 21000, 20000) == "amount (too high)" and _way("amount", 1, 2.5) == "amount (too low)"
    assert _way("reason", "price", "both") == "reason" and _way("flag", True, False) == "flag"
