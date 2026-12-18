"""Review of plan items 1 and 8 after Larkspur run 1.

- The answer Sim Hours got first stays the case's answer for a re-send under a new request_id, also after the case finishes, as a
  repeat of the same request_id already does (t_deliver). Run 1: 0 of 12 re-sent cases (LK-1, LK-2, ...) were consistent.
- The final answer of a hash-keyed case is stored under the key of the payload that was sent, not the one fit() filled in.
- A give_up hand-over does not set a ticket pending that is already solved.
No model, no network.
"""
import asyncio

from harness.factory.product import ProductApp, case_key, recall, remember
from harness.store import Store
from harness.world import WorldError

from tests.test_consistency import (PRODUCT, REAL_SLEEP, FakeApp, HANDOVER_TOOLS, Reader0, door, go_live, no_waiting,  # noqa: F401
                                    ticket)


def test_the_first_sent_answer_stays_after_the_case_finishes(door):
    """LK-1 in run 1: first answer "deferred" (world slow), finished later. A re-send must still read "deferred", same summary."""
    async def go():
        app = FakeApp(door, error=WorldError("ReadTimeout", transient=True))
        go_live(door, app)
        first = await door.t_deliver(ticket("LK-1"))
        assert first["status"] == "deferred"
        app.error = None  # the world is back: the background retry finishes the case
        for _ in range(500):
            await REAL_SLEEP(0.01)
            if door.store.get("retry:LK-1") is None:
                break
        assert door.store.get("retry:LK-1") is None and app.runs.count("LK-1") >= 2
        again = await door.t_deliver(ticket("LK-1-resend"))
        assert (again["status"], again["summary"], again["served_by_version"]) == (
            first["status"], first["summary"], first["served_by_version"])
        assert "LK-1-resend" not in app.runs
        rec = door.store.get(case_key(PRODUCT, "ticket.created", ticket("x")["payload"]))
        assert rec["sent"] and rec["status"] == "deferred"  # the answer that went out is kept (FakeApp stores no final record)
        door._end_run()
    asyncio.run(go())


def test_an_unsent_placeholder_is_replaced_by_the_final_answer(tmp_path):
    """Nothing went out yet (the first delivery died before its answer): the final answer is what a re-send gets."""
    st = Store(tmp_path / "s.db")
    p = {"ticket_id": "LK-4"}
    remember(st, PRODUCT, "ticket.created", p, "r1", {"status": "deferred", "summary": "Accepted"}, "1.0.0")
    remember(st, PRODUCT, "ticket.created", p, "r1", {"status": "handled", "summary": "done"}, "1.0.0", final=True)
    assert recall(st, PRODUCT, "ticket.created", p, "r2", None) == ({"status": "handled", "summary": "done"}, "1.0.0")
    remember(st, PRODUCT, "ticket.created", p, "r1", {"status": "deferred", "summary": "late"}, "1.1.0", sent=True)
    assert recall(st, PRODUCT, "ticket.created", p, "r2", None) == ({"status": "deferred", "summary": "late"}, "1.1.0")


APP = """
def handle(event, ctx):
    return {'status': 'handled', 'summary': 'Credited ' + str(event['payload'].get('customer'))}
"""


def test_the_final_answer_is_kept_under_the_key_of_the_payload_that_was_sent(tmp_path):
    """fit() adds fields to the payload; the key must not move with them, or a re-send would run the app again."""
    async def go():
        d = tmp_path / "app"
        d.mkdir()
        (d / "app.py").write_text(APP, encoding="utf-8")
        st = Store(tmp_path / "s.db")
        a = await ProductApp(PRODUCT, "1.0.0", d, st, lambda: None, Reader0(), {},
                             {"credit.requested": {"order_id": "str", "customer": "str"}}).start()
        try:
            p = {"order_id": "LKO-7", "customer_id": "cust-7"}
            r = await a.handle("credit.requested", p, "c1", "2026-03-09T07:00:00Z")
            assert r["status"] == "handled"
            rec = st.get(case_key(PRODUCT, "credit.requested", p))
            assert rec and rec["final"] and rec["status"] == "handled"
            assert (await a.handle("credit.requested", p, "c2", "2026-03-09T07:00:00Z")) == r  # no second run, same answer
        finally:
            await a.stop()
    asyncio.run(go())


class SolvedWorld:
    tools = HANDOVER_TOOLS | {"helpdesk_get_ticket": {"inputSchema": {
        "type": "object", "properties": {"ticket_id": {"type": "string"}}, "required": ["ticket_id"]}}}

    def __init__(self, status):
        self.status, self.calls = status, []

    async def initialize(self, **kw):
        pass

    async def call(self, name, args, fit=True, **kw):
        self.calls.append((name, args))
        if name == "helpdesk_get_ticket":
            return {"ticket_id": args["ticket_id"], "ticket": {"status": self.status}}
        return {"ok": True}


def test_a_hand_over_does_not_reopen_a_solved_ticket(tmp_path):
    async def go():
        w = SolvedWorld("solved")
        a = ProductApp(PRODUCT, "1.0.0", tmp_path, Store(tmp_path / "p.db"), lambda: w, Reader0(), {})
        await a.give_up("ticket.created", {"ticket_id": "LK-7"}, "LK-7", "AppError: channel_unknown")
        assert [n for n, _ in w.calls] == ["helpdesk_get_ticket"]
    asyncio.run(go())


def test_a_hand_over_sets_an_open_ticket_pending(tmp_path):
    async def go():
        w = SolvedWorld("open")
        a = ProductApp(PRODUCT, "1.0.0", tmp_path, Store(tmp_path / "p.db"), lambda: w, Reader0(), {})
        await a.give_up("ticket.created", {"ticket_id": "LK-19"}, "LK-19", "AppError: refused")
        assert [n for n, _ in w.calls] == ["helpdesk_get_ticket", "helpdesk_set_status"]
        assert not any(n.startswith("payments") for n, _ in w.calls)
    asyncio.run(go())
