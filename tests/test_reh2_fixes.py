"""Fixes from the second set of Larkspur rehearsals (reh-full-2: 7 of 29, reh-pess-2: change never live). No model is called."""
import asyncio
import time

import pytest

from harness.factory import builder, discovery, examiner, gate
from harness.factory.factory import Factory, _blocks, _score
from harness.factory.targets import Reader
from harness.router import Router
from harness.store import Store
from tests.test_factory import CASES, GOOD, MOLD, TOOLS, case, refund

# ------------------------------------------------------------ a name set on one branch only (reh-full-2 v1.0.0, `reason`)
REH2 = '''
def refund_items(ctx, order_id, items, whole_box):
    if whole_box:
        amount = 100
        reason = "Whole box"
    else:
        amount = 0
        for it in items:
            amount += it
    ctx.call("refund", key=f"r:{order_id}", booking_id=order_id, amount=amount, reason=reason)


def handle(event, ctx):
    return {"status": "handled", "summary": "x"}
'''


def test_a_name_set_in_one_branch_only_is_found_before_the_gate():
    assert [(f, n) for f, n, _ in builder.unbound(REH2)] == [("refund_items", "reason")]
    with pytest.raises(ValueError, match="UnboundLocalError"):
        builder.extract("```python\n" + REH2 + "```")


@pytest.mark.parametrize("body", [
    "    if a:\n        x = 1\n    else:\n        x = 2\n    return x",
    "    if a:\n        x = 1\n    else:\n        return 0\n    return x",
    "    x = None\n    for i in a:\n        x = i\n    return x",
    "    while True:\n        x = a\n        if x:\n            break\n    return x",
    "    try:\n        x = int(a)\n    except ValueError:\n        x = 0\n    return x",
    "    try:\n        x = int(a)\n    except ValueError:\n        raise\n    return x",
    "    ys = [y for y in a if y]\n    f = lambda z: z + 1\n    return ys, f",
    "    if (n := len(a)) > 1:\n        pass\n    return n",
    "    with open_it(a) as fh:\n        x = fh\n    return x",
    "    def inner():\n        return a\n    return inner()",
    "    for i in a:\n        if i:\n            continue\n        y = i\n        print(y)\n    return 0",
])
def test_code_that_always_sets_its_names_passes(body):
    assert builder.unbound(f"def f(a):\n{body}\n") == []


@pytest.mark.parametrize("body", [
    "    if a:\n        x = 1\n    return x",
    "    for i in a:\n        x = i\n    return x",
    "    try:\n        x = int(a)\n    except ValueError:\n        pass\n    return x",
    "    if a:\n        x = 1\n    elif a == 2:\n        x = 2\n    print(x)",
    "    print(c)\n    c = 1",
])
def test_code_that_may_read_a_name_before_it_is_set_is_refused(body):
    assert builder.unbound(f"def f(a):\n{body}\n")


def test_the_builder_is_told_to_name_the_lines_and_to_reply_on_a_hand_over():
    for words in ("exactly one of: chicken tagine", "never by substring", "in every branch", "never the hand-over alone",
                  "the number in its id is smaller", "ticket_id is the record being handled now"):
        assert words in builder.SYSTEM, words
    assert "two lunches" in examiner.WRITE


# ------------------------------------------------------------ release selection
CRASHY = GOOD.replace('    b = ctx.call("get_booking", booking_id=p["booking_id"])\n',
                      '    b = ctx.call("get_booking", booking_id=p["booking_id"])\n    if b["paid"] == 100:\n        raise KeyError("paid")\n')


def loop(tmp_path, answers, deadline_in=-1):
    st = Store(tmp_path / "s.db")
    f = Factory(st, Router(st), {}, tmp_path, lambda *a, **k: None, None)
    f._checks_dir("shop").mkdir(parents=True)
    asked = []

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
    H().write("app.py", CRASHY)
    mold = {**MOLD, "rules": [r | {"default": False} for r in MOLD["rules"]]}
    out = asyncio.run(f._loop({"order_id": "o1"}, "shop", H(), 1, mold, TOOLS, {}, E(), CRASHY, CASES, time.time() + deadline_in, "1.0.0"))
    return out, asked


def test_a_version_that_crashes_is_repaired_before_it_can_go_live(tmp_path):
    """reh-full-2: time ran out, and the only version with nothing unsafe crashed on 7 of 15 checks; it went live with them waived."""
    (code, cases, waived), asked = loop(tmp_path, [GOOD])
    assert code.strip() == GOOD.strip() and waived == []
    assert "Only these" in asked[0] and "crashed" in asked[0]


def test_a_first_version_that_still_crashes_after_the_repair_goes_live_with_the_crash_waived(tmp_path, monkeypatch):
    """Rehearsal reh-5: with the crash blocking every version the safe floor went out and handed every money ticket to a person. The
    first version now goes live instead (release.crash_allowed); a ticket it crashes on is handed over (ProductApp.give_up)."""
    monkeypatch.setattr("harness.factory.factory.REPAIR_S", 5)
    (code, cases, waived), _ = loop(tmp_path, [CRASHY])
    assert code.strip() == CRASHY.strip() and waived and any("crashed" in str(w["fails"]) for w in waived)


def test_a_change_that_still_crashes_after_the_repair_never_goes_live(tmp_path, monkeypatch):
    """A change never replaces the live version with one that crashes: the live one keeps serving."""
    monkeypatch.setattr("harness.factory.factory.REPAIR_S", 5)
    st = Store(tmp_path / "s.db")
    f = Factory(st, Router(st), {}, tmp_path, lambda *a, **k: None, None)
    f._checks_dir("shop").mkdir(parents=True)

    async def text(role, system, user, *, check=None, **kw):
        return check("```python\n" + CRASHY + "```")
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
    H().write("app.py", CRASHY)
    mold = {**MOLD, "rules": [r | {"default": False} for r in MOLD["rules"]]}
    with pytest.raises(RuntimeError, match="gate closed"):
        asyncio.run(f._loop({"order_id": "o2"}, "shop", H(), 1, mold, TOOLS, {}, E(), CRASHY, CASES, time.time() - 1, "1.1.0"))


def test_a_crash_counts_like_an_unsafe_failure_and_blocks_a_release():
    crash = {"id": "C1", "fails": ["it crashed: KeyError: paid"], "unsafe": False, "down": False}
    wrong = {"id": "C2", "fails": ["refund was not called and should have been"], "unsafe": False, "down": False}
    outage = {"id": "C3", "fails": ["it crashed: Unreachable"], "unsafe": False, "down": True}
    g = {"started": True, "failed": [crash, wrong, outage], "unsafe": []}
    assert _blocks(g, [{"id": "C1"}, {"id": "C2"}, {"id": "C3"}]) == ["C1"]
    assert _blocks({"started": True, "failed": [wrong], "unsafe": []}, [{"id": "C2", "practice": True}]) == ["C2"]
    too_low = {"id": "C2", "fails": ["refund was called with a wrong amount (too low)"], "unsafe": False, "down": False}
    assert _blocks({"started": True, "failed": [too_low], "unsafe": []}, [{"id": "C2", "practice": True}]) == []
    two_wrong = {"started": True, "failed": [wrong, wrong | {"id": "C4"}], "unsafe": []}
    one_crash = {"started": True, "failed": [crash], "unsafe": []}
    assert _score(two_wrong)[1] == _score(one_crash)[1]


def test_a_slow_reader_or_a_missing_status_call_does_not_block_every_release():
    slow = {"id": "C1", "fails": ["it did not answer in time"], "unsafe": False, "down": False}
    status = {"id": "C2", "fails": ["set_status was not called and should have been"], "unsafe": False, "down": False}
    money = {"id": "C3", "fails": ["refund was not called and should have been"], "unsafe": False, "down": False}
    cases = [{"id": "C1", "practice": True}, {"id": "C2", "practice": True}, {"id": "C3", "practice": True}]
    g = {"started": True, "failed": [slow, status, money], "unsafe": []}
    assert _blocks(g, cases, {"set_status": "case", "refund": "act"}) == ["C3"]


def test_merges_go_one_way_by_id_number_so_two_tickets_never_merge_into_each_other():
    assert "Never merge into a record with a larger number, not even one already handled" in builder.SYSTEM


# ------------------------------------------------------------ the gate
REPLY_TOOLS = TOOLS | {"reply": {"description": "", "inputSchema": {"type": "object", "properties": {
    "booking_id": {"type": "string"}, "text": {"type": "string"}, "idempotency_key": {"type": "string"}}, "required": ["booking_id", "text"]}}}
CLASSES = MOLD["tool_class"] | {"reply": "talk"}
SILENT = GOOD
TALKS = GOOD.replace('    ctx.call("refund", key="refund:" + p["booking_id"], booking_id=p["booking_id"], amount=b["paid"])\n',
                     '    ctx.call("refund", key="refund:" + p["booking_id"], booking_id=p["booking_id"], amount=b["paid"])\n'
                     '    ctx.call("reply", key="reply:" + p["booking_id"], booking_id=p["booking_id"], text="done")\n')


def test_an_event_about_a_persons_record_needs_a_reply(tmp_path):
    """reh-full-2/reh-pess-2: LK-7/8/9/25 handed to a person in silence, and no check failed."""
    assert gate.reply_tools(REPLY_TOOLS, CLASSES) == {"reply": "booking_id"}
    c = case("C1", 100, [refund(100)])
    for code, ok in ((SILENT, False), (TALKS, True)):
        (tmp_path / "app.py").write_text(code, encoding="utf-8")
        g = asyncio.run(gate.run_gate(tmp_path, [c], REPLY_TOOLS, Reader(None), {}, CLASSES))
        assert g["ok"] is ok, g["failed"]
        assert ok or "sent no reply" in g["failed"][0]["fails"][-1]


def test_a_smoke_check_asks_only_for_no_crash_and_a_reply(tmp_path):
    smoke = case("S1", 100, []) | {"smoke": True, "expect": {"calls": [], "status": None}}
    for code, ok in ((TALKS, True), (SILENT, False), (CRASHY, False)):
        (tmp_path / "app.py").write_text(code, encoding="utf-8")
        g = asyncio.run(gate.run_gate(tmp_path, [smoke], REPLY_TOOLS, Reader(None), {}, CLASSES))
        assert g["ok"] is ok and (ok or g["failed"][0]["smoke"])


def test_a_planted_bug_is_caught_only_by_a_check_that_passed_before(tmp_path):
    from harness.factory import mutants
    broken = CASES + [case("C9", 100, [refund(999)])]  # fails on the code as it is
    m = asyncio.run(mutants.measure(GOOD, tmp_path, broken, TOOLS, Reader(None), {}, MOLD["tool_class"]))
    assert m["already_failing"] == ["C9"]
    assert all("C9" not in b["caught_by"] for b in m["bugs"])


# ------------------------------------------------------------ the practice record
def test_the_practice_ticket_becomes_an_event_with_its_world():
    mold = {"work": [{"kind": "ticket.created", "payload": {"ticket_id": "id", "order_id": "id"}}, {"kind": "approval.decided", "payload": {"approval_id": "x"}}]}
    samples = {"helpdesk_get_ticket": [({"ticket_id": "LK-1"}, {"text": "One meal (the chicken tagine) was missing from my box LKO-1.",
                                                               "ticket": {"order_id": "LKO-1"}}),
                                       ({"ticket_id": "XX"}, {"refused": "not_found"})],
               "orders_get": [({"order_id": "LKO-1"}, {"order": {"lines": []}})]}
    got = examiner.practice_events(mold, samples, [{"event": {"virtual_now": "2026-03-10T09:00:00Z"}}])
    assert [e for e, _ in got] == [{"kind": "ticket.created", "virtual_now": "2026-03-10T09:00:00Z", "payload": {"ticket_id": "LK-1", "order_id": "LKO-1"}}]
    world = got[0][1]
    assert world["orders_get"] == [{"when": {"order_id": "LKO-1"}, "reply": {"order": {"lines": []}}}]
    assert world["helpdesk_get_ticket"][1] == {"when": {"ticket_id": "XX"}, "refuse": "not_found"}


# ------------------------------------------------------------ the change
def test_only_rules_whose_text_differs_count_as_altered():
    """reh-pess-2: the model echoed all 14 rules, all counted as changed, no old check was kept and the change had 0 checks."""
    before = {"rules": [{"id": "R1", "text": "Refund over 300 needs approval."}, {"id": "R2", "text": "Missing items are refunded."},
                        {"id": "R3", "text": "Gone"}]}
    v = {"rules": [{"id": "R1", "text": "Refund  over 300 needs approval. "}, {"id": "R2", "text": "Missing items over 20 need approval."},
                   {"id": "R9", "text": "new"}], "removed": ["R3"]}
    assert discovery.altered(before, v) == ["R2", "R9", "R3"]


def test_a_change_without_services_keeps_the_classes_of_the_live_mold():
    class Fw:
        tools = {}
    d = discovery.Discovery.__new__(discovery.Discovery)
    d.fw = Fw()
    m = d._check_mold({"rules": [{"id": "R1", "text": "x", "source": "change", "why": "y"}], "work": [{"kind": "k"}], "tool_class": {"refund": "act"}})
    assert m["tool_class"] == {"refund": "act"}
