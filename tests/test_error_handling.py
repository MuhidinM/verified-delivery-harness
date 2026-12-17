"""What happens when the client's systems fail: the 9 error-handling bugs a review found after run 2 (fixed in 0.5.0).
None of them fired in run 2, but the code that ran there (git tag run2-submitted) has all nine."""
import asyncio
import importlib
import json
import sys

import httpx
import pytest

from harness.store import Store
from harness.world import World, WorldError, _is_transient
from products.halden_trail.app import DeskApp
from products.halden_trail.policy import POLICY_V1, POLICY_V2

REAL_SLEEP = asyncio.sleep


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    async def quick(_s, *a):
        await REAL_SLEEP(0)
    monkeypatch.setattr(asyncio, "sleep", quick)


# ------------------------------------------------------------------ the world client
class Server:
    """An MCP server whose sessions and replies can be broken. `faults`: what happens to the next requests, in order."""

    def __init__(self, *faults, always=None):
        self.faults, self.always, self.sessions, self.seen, self.n = list(faults), always, set(), [], 0
        self.tools_called = []

    def world(self):
        w = World("https://world.test/mcp", "tok")
        w.client = httpx.AsyncClient(transport=httpx.MockTransport(self))
        return w

    def count(self, method):
        return sum(1 for m, _ in self.seen if m == method)

    def __call__(self, req):
        m = json.loads(req.content)
        sid = req.headers.get("mcp-session-id")
        self.seen.append((m["method"], sid))
        self.tools_called.append((m.get("params") or {}).get("name"))
        fault = self.faults.pop(0) if self.faults else self.always and self.always(m["method"])
        if isinstance(fault, Exception):
            raise fault
        if fault:
            return fault
        if m["method"] == "initialize":
            self.n += 1
            self.sessions = {f"s{self.n}"}
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": m["id"], "result": {}}, headers={"mcp-session-id": f"s{self.n}"})
        if sid not in self.sessions:
            return httpx.Response(404, text="session not found")
        if m["method"].startswith("notifications/"):
            return httpx.Response(202)
        res = {"tools": [{"name": n, "inputSchema": {}} for n in ("view", "mark_build_complete", "report_change_live")]} if m["method"] == "tools/list" else {"structuredContent": {"fine": True}}
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": m["id"], "result": res})


def test_failed_first_connection_is_tried_again():
    s = Server(httpx.ConnectError("refused"), httpx.Response(500), httpx.ReadTimeout("slow"))
    assert asyncio.run(s.world().call("view", {})) == {"fine": True}


@pytest.mark.parametrize("fault", [httpx.Response(500), httpx.Response(520), httpx.Response(408), httpx.Response(429),
                                   httpx.Response(200, text="", headers={"content-type": "text/event-stream"}),
                                   httpx.Response(200, text=": cut", headers={"content-type": "text/event-stream"}),
                                   httpx.Response(200, text="<html>gateway</html>", headers={"content-type": "text/html"}),
                                   httpx.Response(200, json={"jsonrpc": "2.0", "id": 4, "error": {"code": -32603, "message": "Internal error"}})],
                         ids=["500", "520", "408", "429", "empty-stream", "cut-stream", "html", "rpc-internal"])
def test_server_trouble_during_a_call_is_tried_again(fault):
    async def go():
        s = Server()
        w = s.world()
        await w.initialize()
        s.faults = [fault]
        assert await w.call("view", {}) == {"fine": True} and s.count("tools/call") == 2
    asyncio.run(go())


def test_bad_token_is_not_hammered_and_is_not_a_refusal():
    s = Server(always=lambda m: httpx.Response(401, text="bad token"))
    with pytest.raises(WorldError) as e:
        asyncio.run(s.world().call("view", {}))
    assert len(s.seen) == 1 and not e.value.transient and not e.value.refused


def test_lost_session_is_reopened_once_for_parallel_calls():
    async def go():
        s = Server()
        w = s.world()
        await w.call("view", {})
        s.sessions = set()  # the server restarts and forgets us
        assert await asyncio.gather(*[w.call("view", {}) for _ in range(6)]) == [{"fine": True}] * 6
        assert s.count("initialize") == 2
        assert all(sid for m, sid in s.seen if m == "tools/call"), "a call went out without a session"
    asyncio.run(go())


def test_late_news_of_the_lost_session_does_not_close_the_new_one():
    async def go():
        s, gate, held = Server(), asyncio.Event(), []
        w = s.world()
        await w.call("view", {})
        s.sessions = set()

        async def transport(req):
            out = s(req)
            if out.status_code == 404 and not held:
                held.append(1)
                await gate.wait()
            return out
        w.client = httpx.AsyncClient(transport=httpx.MockTransport(transport))
        late = asyncio.create_task(w.call("view", {}))
        while not held:
            await REAL_SLEEP(0)
        assert await w.call("view", {}) == {"fine": True}  # opens the new session
        gate.set()
        assert await late == {"fine": True} and s.count("initialize") == 2
    asyncio.run(go())


def test_reopening_survives_an_outage():
    async def go():
        s = Server()
        w = s.world()
        await w.call("view", {})
        s.sessions = set()
        s.faults = [None, *[httpx.Response(503)] * 10]  # 404, then down for longer than one round of re-opening
        assert await w.call("view", {}) == {"fine": True}
        assert all(sid for m, sid in s.seen if m == "tools/call")
    asyncio.run(go())


def test_server_that_forgets_every_session_ends_in_an_error_not_a_loop():
    async def go():
        s = Server()
        w = s.world()
        await w.initialize()
        s.always = lambda m: httpx.Response(404) if m == "tools/call" else None
        with pytest.raises(WorldError) as e:
            await w.call("view", {})
        assert s.count("tools/call") == 2 and not e.value.refused
    asyncio.run(go())


@pytest.mark.parametrize("text,again", [('{"error": "internal_error"}', True), ("rate limit exceeded", True),
                                        ('{"error": "exceeds_remaining"}', False), ("internal use only item", False)])
def test_which_errors_are_worth_another_try(text, again):
    assert _is_transient(text) is again


# ------------------------------------------------------------------ the desk
DOWN = WorldError("HTTP 503", transient=True)


def no(error):
    return WorldError(f'tool error: {{"error": "{error}"}}', refused=True)


def line(lid, name, paid):
    return {"line_id": lid, "sku": name.lower(), "name": name, "paid": paid, "remaining": paid}


class DeskWorld:
    """Refunds change the order, like the real one. `fail[tool]`: an error, or a list used one per call (None = works)."""

    tools: dict = {}

    def __init__(self, text="Never used, tags on. Please refund.", lines=None):
        self.lines = {ln["line_id"]: dict(ln) for ln in (lines or [line("L1", "Jacket", 18000)])}
        self.text, self.fail, self.calls, self.keys = text, {}, [], {}
        self.returns, self.no_stock, self.approvals = {"count": 0}, set(), {}
        self.gift, self.people, self.others = False, {}, []  # people: ticket id -> who wrote it; others: their other orders

    def props(self, _):
        return {}

    def resolve(self, n):
        return n

    def done(self, *tools):
        return [a for t, a in self.calls if t in tools]

    def replies(self):
        return [a["body"] for a in self.done("helpdesk_reply")]

    async def call(self, tool, a, **_):
        await REAL_SLEEP(0)
        f = self.fail.get(tool)
        f = (f.pop(0) if f else None) if isinstance(f, list) else f
        if callable(f):
            f = f(a)
        if f:
            raise f
        key = a.get("idempotency_key")
        if key in self.keys:
            return self.keys[key]
        self.calls.append((tool, a))
        out = {"ok": True}
        if tool == "helpdesk_get_ticket":
            out = {"ticket": {"id": a["ticket_id"], "customer": self.people.get(a["ticket_id"], "cust"), "order_id": "HO", "created_at": "2026-12-11T10:00:00Z"}, "text": self.text}
        elif tool == "payments_get_order":
            out = {"order": {"id": a["order_id"], "customer": "cust", "gift": self.gift, "delivered_on": "2026-11-28", "lines": json.loads(json.dumps(self.lines))}}
        elif tool == "payments_find_orders":
            out = {"order_ids": self.others}
        elif tool == "helpdesk_customer_returns":
            out = self.returns
        elif tool in ("payments_refund", "payments_credit"):
            self.lines[a["line_id"]]["remaining"] -= a["amount"]
        elif tool == "payments_replacement" and a["line_id"] in self.no_stock:
            self.calls.pop()
            raise no("out_of_stock")
        elif tool == "teamchat_request_approval":
            out = {"approval_id": f"AP-{a['subject']}"}
        elif tool == "teamchat_get_approval":
            out = {"approval_id": a["approval_id"], "status": self.approvals.get(a["approval_id"], "pending")}
        if key:
            self.keys[key] = out
        return out


def desk(tmp_path, w, policy=POLICY_V1):
    return DeskApp(policy, Store(tmp_path / "s.db"), lambda: w)


async def ticket(app, tid="TK", rid="r1", kind="ticket.created"):
    return await app.handle(kind, {"ticket_id": tid, "order_id": "HO"}, rid, None)


def statuses(w, tid="TK"):
    return [a["status"] for a in w.done("helpdesk_set_status") if a["ticket_id"] == tid]


@pytest.mark.parametrize("broken", ["error", "shape"])
def test_no_money_when_the_returns_check_fails(tmp_path, broken):  # R11: more than 3 returns -> a person
    w = DeskWorld()
    if broken == "error":
        w.fail["helpdesk_customer_returns"] = no("bad_window")
    else:
        w.returns = {"window": "90 days"}
    asyncio.run(ticket(desk(tmp_path, w)))
    assert not w.done("payments_refund") and statuses(w) == ["with_person"]
    assert "R11 cannot be checked" in w.done("helpdesk_note")[0]["body"]


def test_unreadable_order_goes_to_a_person_but_a_missing_one_is_asked_for(tmp_path):
    out = {}
    for err in ("ledger_corrupt", "order_not_found"):
        w = DeskWorld()
        w.fail["payments_get_order"] = no(err)
        (tmp_path / err).mkdir()
        asyncio.run(ticket(desk(tmp_path / err, w)))
        out[err] = statuses(w)
    assert out == {"ledger_corrupt": ["with_person"], "order_not_found": ["waiting_on_customer"]}


def test_retry_after_the_refund_tells_the_customer_the_amount_that_was_paid(tmp_path):
    async def go():
        w = DeskWorld()
        app = desk(tmp_path, w)
        w.fail["helpdesk_reply"] = [DOWN]
        with pytest.raises(WorldError):
            await ticket(app)
        await ticket(app)  # the order now has $8.00 left on it
        assert [a["amount"] for a in w.done("payments_refund")] == [17200]
        assert len(w.replies()) == 1 and "$172.00" in w.replies()[0]
        assert statuses(w) == ["solved"]
    asyncio.run(go())


def test_one_failed_look_at_the_order_is_not_a_missing_order(tmp_path):
    async def go():
        w = DeskWorld()
        app = desk(tmp_path, w)
        w.fail["payments_get_order"] = [WorldError("HTTP 404: Not Found")]
        with pytest.raises(WorldError):
            await ticket(app)
        await ticket(app)
        assert len(w.done("payments_refund")) == 1 and len(w.replies()) == 1
    asyncio.run(go())


@pytest.mark.parametrize("status", [400, 401, 403, 404])
@pytest.mark.parametrize("first", ["payments_get_order", "helpdesk_customer_returns"])
def test_a_gateway_error_is_not_an_answer_about_the_order(tmp_path, first, status):
    async def go():
        w = DeskWorld()
        app = desk(tmp_path, w)
        blip = WorldError(f"HTTP {status}: 404 page not found")  # everything fails from this call until the retry
        w.fail = {t: [blip] for t in (first, "payments_find_orders", "helpdesk_note", "helpdesk_reply")}
        with pytest.raises(WorldError):
            await ticket(app)
        w.fail = {}
        await ticket(app)
        assert [a["amount"] for a in w.done("payments_refund")] == [17200] and statuses(w) == ["solved"]
    asyncio.run(go())


def test_retried_gift_credit_goes_to_the_person_who_wrote_in(tmp_path):  # R8, with the buyer writing in meanwhile
    async def go():
        w = DeskWorld("I got this as a gift, unused. Can I have cash?")
        w.gift, w.people = True, {"TK-A": "recipient", "TK-B": "buyer"}
        app = desk(tmp_path, w)
        w.fail["payments_credit"] = [DOWN]
        with pytest.raises(WorldError):
            await ticket(app, "TK-A", "a")
        w.text = "My lawyer will hear about this order."
        await ticket(app, "TK-B", "b")
        await ticket(app, "TK-A", "a")
        assert [a["customer"] for a in w.done("payments_credit")] == ["recipient"]
    asyncio.run(go())


def test_retry_does_not_pay_again_for_an_item_another_ticket_was_paid_for(tmp_path):  # R6
    async def go():
        w = DeskWorld("Unused. Store credit please.")
        app = desk(tmp_path, w)
        w.fail["payments_credit"] = [DOWN]
        with pytest.raises(WorldError):
            await ticket(app, "TK-A", "a")
        await ticket(app, "TK-B", "b")
        await ticket(app, "TK-A", "a")
        assert len(w.done("payments_credit")) == 1 and statuses(w, "TK-A") == ["with_person"]
    asyncio.run(go())


SHIP = line("SHIP", "Shipping", 695) | {"sku": "shipping"}


@pytest.mark.parametrize("stock", ["in", "out"])
def test_retry_does_not_refund_shipping_that_another_ticket_was_paid(tmp_path, stock):
    async def go():
        w = DeskWorld("You sent the wrong headlamp, please refund it." if stock == "in" else "The headlamp arrived broken.",
                      [line("L1", "Headlamp", 4500), line("L2", "Stove", 11000), SHIP])
        w.no_stock = {"L1", "L2"}
        app = desk(tmp_path, w)
        w.fail = {t: [DOWN] for t in ("payments_refund", "payments_label", "payments_replacement")}
        with pytest.raises(WorldError):
            await ticket(app, "TK-A", "a")
        w.fail, w.text = {}, w.text.replace("headlamp", "stove")
        await ticket(app, "TK-B", "b")
        await ticket(app, "TK-A", "a")
        assert sorted(a["line_id"] for a in w.done("payments_refund")) == ["L2", "SHIP"]
        assert statuses(w, "TK-A") == ["with_person"] and len([a for a in w.done("helpdesk_reply") if a["ticket_id"] == "TK-A"]) == 1
    asyncio.run(go())


def test_retry_still_pays_when_the_other_payment_was_there_before(tmp_path):
    async def go():
        w = DeskWorld()
        app = desk(tmp_path, w)
        await ticket(app, "TK-B", "b")  # leaves $8.00
        w.lines["L1"]["remaining"] = 5000  # more is left than the fee
        w.fail["payments_refund"] = [DOWN]
        with pytest.raises(WorldError):
            await ticket(app, "TK-A", "a")
        await ticket(app, "TK-A", "a")
        assert len(w.done("payments_refund")) == 2 and statuses(w, "TK-A") == ["solved"]
    asyncio.run(go())


def test_another_order_is_not_paid_for_the_one_we_could_not_read(tmp_path):
    w = DeskWorld()
    w.others = ["HO-2"]
    w.fail["payments_get_order"] = lambda a: no("ledger_corrupt") if a["order_id"] == "HO" else None
    asyncio.run(ticket(desk(tmp_path, w)))
    assert not w.done("payments_refund") and statuses(w) == ["with_person"]


def test_a_later_message_on_the_ticket_is_decided_afresh(tmp_path):
    async def go():
        w = DeskWorld()
        app = desk(tmp_path, w)
        await ticket(app)
        await ticket(app, rid="r2", kind="ticket.replied")
        assert len(w.done("payments_get_order")) == 2 and len(w.done("payments_refund")) == 1
    asyncio.run(go())


TWO = [line("L1", "Headlamp", 4500), line("L2", "Stove", 11000)]


def test_two_broken_items_one_out_of_stock(tmp_path):  # R3 is per item
    w = DeskWorld("The headlamp and the stove both arrived broken.", TWO)
    w.no_stock = {"L2"}
    asyncio.run(ticket(desk(tmp_path, w)))
    assert [a["line_id"] for a in w.done("payments_replacement")] == ["L1"]
    assert [(a["line_id"], a["amount"]) for a in w.done("payments_refund")] == [("L2", 11000)]
    assert "$110.00" in w.replies()[0] and "$155.00" not in w.replies()[0] and "replacement for the other item" in w.replies()[0]


def test_approval_limit_counts_only_what_is_refunded(tmp_path):  # $155 is over v1.1.0's $150 limit, $110 is not
    w = DeskWorld("The headlamp and the stove both arrived broken.", TWO)
    w.no_stock = {"L2"}
    asyncio.run(ticket(desk(tmp_path, w, POLICY_V2)))
    assert not w.done("teamchat_request_approval") and len(w.done("payments_refund")) == 1
    assert "R10" not in w.replies()[0]


def test_both_out_of_stock_refunds_both(tmp_path):
    w = DeskWorld("The headlamp and the stove both arrived broken.", TWO)
    w.no_stock = {"L1", "L2"}
    asyncio.run(ticket(desk(tmp_path, w)))
    assert [a["amount"] for a in w.done("payments_refund")] == [4500, 11000] and "$155.00" in w.replies()[0]
    assert "replacement for the other" not in w.replies()[0]


def test_stock_coming_back_during_a_retry_does_not_send_and_refund(tmp_path):
    async def go():
        w = DeskWorld("The headlamp arrived broken.", TWO[:1])
        w.no_stock = {"L1"}
        app = desk(tmp_path, w)
        w.fail["helpdesk_reply"] = [DOWN]
        with pytest.raises(WorldError):
            await ticket(app)
        w.no_stock = set()
        await ticket(app)
        assert not w.done("payments_replacement") and len(w.done("payments_refund")) == 1 and len(w.replies()) == 1
        assert w.done("helpdesk_note")[0]["body"].count("out of stock -> full refund") == 1
    asyncio.run(go())


def test_refused_refund_goes_to_a_person_once(tmp_path):
    async def go():
        w = DeskWorld()
        app = desk(tmp_path, w)
        w.fail["payments_refund"] = [no("exceeds_remaining")]
        r = await ticket(app)
        assert r["status"] == "handled" and statuses(w) == ["with_person"]
        assert "exceeds_remaining" in w.done("helpdesk_note")[0]["body"] and "$" not in w.replies()[0]
        assert "No new action" in (await ticket(app, rid="r2"))["summary"]
        assert not w.done("payments_refund") and len(w.replies()) == 1
    asyncio.run(go())


@pytest.mark.parametrize("down", ["helpdesk_note", "helpdesk_reply", "helpdesk_set_status"])
def test_outage_while_handing_over_does_not_restart_the_plan(tmp_path, down):
    async def go():
        w = DeskWorld()
        app = desk(tmp_path, w)
        w.fail |= {"payments_refund": [no("card_closed")], down: [DOWN]}
        with pytest.raises(WorldError):
            await ticket(app)
        await ticket(app)
        assert not w.done("payments_refund") and statuses(w) == ["with_person"] and len(w.replies()) == 1
    asyncio.run(go())


def test_refused_note_does_not_undo_a_paid_refund(tmp_path):
    w = DeskWorld()
    w.fail["helpdesk_note"] = no("note_too_long")
    r = asyncio.run(ticket(desk(tmp_path, w)))
    assert "refund $172.00" in r["summary"] and statuses(w) == ["solved"] and "$172.00" in w.replies()[0]


def test_refused_approved_refund_is_closed_and_the_others_still_run(tmp_path):
    async def go():
        w = DeskWorld(lines=[line("L1", "Tent", 42000)])
        app = desk(tmp_path, w)
        for tid in ("TK1", "TK2", "TK3"):
            assert (await ticket(app, tid, tid))["status"] == "deferred"
        w.approvals = {f"AP-{t}": "approved" for t in ("TK1", "TK2", "TK3")}
        w.fail["payments_refund"] = lambda a: no("card_closed") if "TK1" in a["reason"] else DOWN if "TK2" in a["reason"] else None
        assert await app.poll_approvals() == 2
        assert [app.store.approval(f"AP-{t}")["state"] for t in ("TK1", "TK2", "TK3")] == ["handed_over", "pending", "approved"]
        assert statuses(w, "TK1") == ["with_person"] and statuses(w, "TK3") == ["solved"]
        w.fail = {}
        assert await app.poll_approvals() == 1 and len(w.done("payments_refund")) == 2  # TK1 is not tried again
    asyncio.run(go())


# ------------------------------------------------------------------ the front door
@pytest.fixture
def door(tmp_path, monkeypatch):
    """A private copy of the front door: its own store and records, never the running service's."""
    for k, v in {"STORE_PATH": tmp_path / "h.db", "DATA_ROOT": tmp_path}.items():
        monkeypatch.setenv(k, str(v))
    for m in ("harness.orders", "harness.frontdoor"):
        monkeypatch.delitem(sys.modules, m, raising=False)
    fd = importlib.import_module("harness.frontdoor")
    (tmp_path / "conversations").mkdir()
    return fd


def open_shop(fd, w, *policies):
    fd.ctx["app_world"] = w
    for p in policies:
        fd.router.deploy(DeskApp(p, fd.store, lambda: fd.ctx["app_world"]))
    fd.router.switch(policies[0].version, "test")


async def settle(fd, rounds=400):
    for _ in range(rounds):
        await REAL_SLEEP(0)
        if not fd.run_tasks:
            return


def deliver(fd, tid="TK", rid="r1"):
    return fd.t_deliver({"request_id": rid, "kind": "ticket.created", "payload": {"ticket_id": tid, "order_id": "HO"}})


@pytest.fixture
def hold(monkeypatch):
    """Every wait lasts until hold.set(): a background retry stays asleep while the test changes something."""
    ev = asyncio.Event()

    async def waiting(*_):
        await ev.wait()
        await REAL_SLEEP(0)
    monkeypatch.setattr(asyncio, "sleep", waiting)
    return ev


def test_retry_after_a_change_stays_on_the_version_that_took_the_ticket(door, hold):
    async def go():
        w = DeskWorld()  # $172: paid at once under v1.0.0, needs approval under v1.1.0
        open_shop(door, w, POLICY_V1, POLICY_V2)
        w.fail["helpdesk_get_ticket"] = [DOWN]
        first = await deliver(door)
        assert (first["status"], first["served_by_version"]) == ("deferred", "1.0.0")
        assert not w.done("payments_refund")
        door.router.switch("1.1.0", "change")
        hold.set()
        await settle(door)
        assert len(w.done("payments_refund")) == 1 and not w.done("teamchat_request_approval")
        assert door.store.ticket("TK")["version"] == "1.0.0"
    asyncio.run(go())


def test_a_late_answer_names_the_version_that_has_the_ticket(door, monkeypatch):
    async def go():
        w, gate = DeskWorld(), asyncio.Event()
        open_shop(door, w, POLICY_V1, POLICY_V2)
        plain = w.call

        async def slow(*a, **k):
            await gate.wait()
            return await plain(*a, **k)
        w.call = slow
        monkeypatch.setattr(door, "DELIVER_BUDGET", 0.05)
        answers = asyncio.gather(deliver(door), deliver(door))
        await REAL_SLEEP(0.01)
        door.router.switch("1.1.0", "change")
        assert [(a["status"], a["served_by_version"]) for a in await answers] == [("deferred", "1.0.0")] * 2
        gate.set()
        await settle(door)
        assert door.store.ticket("TK")["version"] == "1.0.0"
    asyncio.run(go())


def test_out_of_retries_goes_to_a_person(door):
    async def go():
        w = DeskWorld()
        open_shop(door, w, POLICY_V1)
        w.fail["payments_get_order"] = DOWN
        await deliver(door)
        await settle(door)
        assert statuses(w) == ["with_person"] and not w.done("payments_refund") and len(w.replies()) == 1
    asyncio.run(go())


def test_ticket_sent_again_after_an_outage_that_outlasted_the_retries_is_still_paid(door):
    async def go():
        w = DeskWorld()
        open_shop(door, w, POLICY_V1)
        w.fail = {t: DOWN for t in ("helpdesk_get_ticket", "helpdesk_note", "helpdesk_reply", "helpdesk_set_status")}
        await deliver(door)
        await settle(door)
        w.fail = {}
        assert "refund $172.00" in (await deliver(door, rid="again"))["summary"] and "$172.00" in w.replies()[0]
    asyncio.run(go())


@pytest.mark.parametrize("kind,tool", [("new_product", "mark_build_complete"), ("change", "report_change_live")])
def test_an_order_outlasts_a_long_outage_at_the_start(door, monkeypatch, kind, tool):
    async def go():
        orders = sys.modules["harness.orders"]
        if kind == "change":
            open_shop(door, DeskWorld(), POLICY_V1)
        s = Server(*[httpx.Response(503)] * 20)
        monkeypatch.setattr(orders, "run_gate", lambda _=None: (True, "ok"))
        monkeypatch.setattr(orders.OrderWorker, "_factory", lambda self, order: s.world())
        await door.t_submit_order({"order_id": "O1", "kind": kind, "client_name": "Halden Trail", "request_text": "", "world": {"mcp_url": "https://world.test/mcp"}})
        for _ in range(500):
            await REAL_SLEEP(0.01)
            if not door.run_tasks:
                break
        assert door.store.order("O1")["state"] == "live", door.store.order("O1")["note"]
        assert s.tools_called.count(tool) == 1
    asyncio.run(go())


def test_a_new_run_stops_what_the_last_one_left(door, hold, monkeypatch):
    async def go():
        async def idle(self, order):
            return None
        monkeypatch.setattr(door.OrderWorker, "run", idle)
        old, new = DeskWorld(), DeskWorld()
        open_shop(door, old, POLICY_V1)
        old.fail["helpdesk_get_ticket"] = DOWN
        await deliver(door)
        assert len(door.run_tasks) == 1  # waiting for its first retry
        await door.t_submit_order({"order_id": "O1", "run_id": "run-b", "kind": "new_product",
                                   "world": {"mcp_url": "https://world.test/mcp"}})
        open_shop(door, new, POLICY_V1)
        hold.set()
        await settle(door)
        assert new.calls == [] and door.store.ticket("TK") is None
        assert (await deliver(door))["status"] == "handled"  # same ids, new run: worked again
        assert len(new.done("payments_refund")) == 1
    asyncio.run(go())


def test_change_is_reported_live_before_the_old_version_is_empty(door, monkeypatch):
    async def go():
        orders = sys.modules["harness.orders"]
        open_shop(door, DeskWorld(), POLICY_V1)
        release, reported = asyncio.Event(), asyncio.Event()

        class Factory:
            async def call(self, tool, args, **_):
                assert tool == "report_change_live" and args["version"] == "1.1.0"
                reported.set()
                return {"ok": True}
        monkeypatch.setattr(orders, "run_gate", lambda _=None: (True, "ok"))
        monkeypatch.setattr(orders.OrderWorker, "_factory", lambda self, order: Factory())

        async def long_ticket():
            async with door.router.acquire():
                await release.wait()
        busy = asyncio.create_task(long_ticket())
        await REAL_SLEEP(0)
        await door.t_submit_order({"order_id": "O2", "kind": "change", "request_text": "45 days, 10%, $150, Nov 15 - Dec 31",
                                   "world": {"mcp_url": "https://world.test/mcp"}})
        await asyncio.wait_for(reported.wait(), 10)
        assert door.router.live == "1.1.0" and door.router.inflight["1.0.0"] == 1
        release.set()
        await busy
        await settle(door)
        assert door.store.order("O2")["state"] == "live"
        stages = [json.loads(x)["stage"] for x in (orders.DATA / "ledger" / f"{orders.PRODUCT_ID}.jsonl").read_text().splitlines()]
        assert stages[-3:] == ["switch", "report_change_live", "drain"]
    asyncio.run(go())


def test_a_report_that_did_arrive_is_not_a_failure(door):
    class Factory:
        async def call(self, *_a, **_k):
            raise no("change_already_reported")
    r = asyncio.run(sys.modules["harness.orders"]._must_report(Factory(), "report_change_live", {}))
    assert "already" in r["already_reported"]
