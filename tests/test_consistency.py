"""Consistency, versions and restarts: plan items 1, 5, 6 and 8 after Larkspur run 1.

1. A re-sent case (new request_id, same ticket) gets the first answer again and the app does not run again, even when the first
   delivery never finished and even after a restart over the same sqlite file. Run 1: 0 of 12 re-sent cases were consistent.
5. served_by_version is never null. Run 1: 44 output_schema misses from the restarted, empty instance.
6. A webhook-id replay answers under the incoming JSON-RPC id. Run 1: LR-47 was a protocol_error.
8. give_up sets the ticket pending and posts one note, once per ticket, and never moves money.
No model, no network: fake worlds, real app processes.
"""
import asyncio
import base64
import hashlib
import hmac
import importlib
import json
import sys
import time

import httpx
import pytest

from harness.factory.product import ProductApp, case_key, recall, remember
from harness.store import Store
from harness.world import WorldError

REAL_SLEEP = asyncio.sleep
PRODUCT = "larkspur-pantry"


@pytest.fixture
def no_waiting(monkeypatch):
    async def quick(s, *a):
        await REAL_SLEEP(0)
    monkeypatch.setattr(asyncio, "sleep", quick)


def load_door(tmp_path, monkeypatch):
    """A fresh import of the front door over STORE_PATH/DATA_ROOT in tmp_path: a second call is a process restart on the same disk."""
    for k, v in {"STORE_PATH": tmp_path / "h.db", "DATA_ROOT": tmp_path, "SIMHOURS_SIGNING_SECRET": SECRET}.items():
        monkeypatch.setenv(k, str(v))
    monkeypatch.delenv("SIMHOURS_WORKDIR", raising=False)
    for m in ("harness.orders", "harness.frontdoor"):
        monkeypatch.delitem(sys.modules, m, raising=False)
    fd = importlib.import_module("harness.frontdoor")
    (tmp_path / "conversations").mkdir(exist_ok=True)
    return fd


@pytest.fixture
def door(tmp_path, monkeypatch, no_waiting):
    fd = load_door(tmp_path, monkeypatch)
    fd.store.put("factory_product", PRODUCT)
    return fd


class FakeApp:
    """A released version that answers `answer` or raises `error`, and counts its runs."""

    def __init__(self, fd, version="1.0.0", error=None):
        self.fd, self.version, self.error, self.runs, self.product = fd, version, error, [], PRODUCT

    def health(self):
        return {"ok": True}

    async def handle(self, kind, payload, rid, virtual_now):
        had = recall(self.fd.store, PRODUCT, kind, payload, rid, virtual_now)  # as ProductApp.handle does
        if had is not None:
            return had[0]
        if self.fd.store.get(case_key(PRODUCT, kind, payload)) is None:
            remember(self.fd.store, PRODUCT, kind, payload, rid, {"status": "deferred", "summary": "Accepted"}, self.version)
        self.runs.append(rid)
        if self.error:
            raise self.error
        return {"status": "handled", "summary": "Refunded 12.50 for the missing satay."}

    async def give_up(self, kind, payload, rid, error):
        return {"status": "deferred", "summary": f"for a person: {error}"}


def go_live(fd, app):
    fd.router.deploy(app)
    fd.router.switch(app.version, "test")


def ticket(rid, tid="LK-1"):
    return {"request_id": rid, "product_id": PRODUCT, "kind": "ticket.created", "virtual_now": "2026-03-09T07:31:00Z",
            "payload": {"order_id": "LKO-1", "ticket_id": tid}}


# ------------------------------------------------------------------ 1. the same case under a new request_id
def test_a_resent_case_gets_the_first_answer_while_the_world_is_down(door):
    """Run 1: LK-1 was deferred (world down), then handed over; its re-send at seq 2760 found nothing stored."""
    async def go():
        app = FakeApp(door, error=WorldError("ReadTimeout", transient=True))
        go_live(door, app)
        first = await door.t_deliver(ticket("LK-1"))
        door._end_run()  # the background retry is not what this test is about
        again = await door.t_deliver(ticket("LK-1-resend"))
        assert first["status"] == again["status"] == "deferred"
        assert again["summary"] == first["summary"] and again["request_id"] == "LK-1-resend"
        assert isinstance(again["served_by_version"], str)
        assert set(app.runs) == {"LK-1"}  # only the first request_id (and its own background retry) ran the app
    asyncio.run(go())


def test_a_finished_case_is_answered_with_its_final_answer(door):
    async def go():
        app = FakeApp(door)
        go_live(door, app)
        first = await door.t_deliver(ticket("LK-2", "LK-2"))
        again = await door.t_deliver(ticket("LK-2-resend", "LK-2"))
        assert (again["status"], again["summary"]) == (first["status"], first["summary"]) == ("handled", "Refunded 12.50 for the missing satay.")
        assert app.runs == ["LK-2"]
    asyncio.run(go())


def test_the_case_key_holds_when_other_payload_fields_differ():
    a = case_key(PRODUCT, "ticket.created", {"order_id": "LKO-1", "ticket_id": "LK-1"})
    b = case_key(PRODUCT, "ticket.created", {"ticket_id": "LK-1", "order_id": "LKO-1", "resent": True})
    assert a == b and a.endswith("ticket:LK-1")
    assert case_key(PRODUCT, "ticket.updated", {"ticket_id": "LK-1"}) is None  # an update is new work
    assert case_key(PRODUCT, "approval.decided", {"event_id": "e1", "ticket_id": "LK-1"}).endswith(":e1")


def test_a_final_answer_is_not_replaced_by_a_later_deferred_one(tmp_path):
    st = Store(tmp_path / "s.db")
    p = {"ticket_id": "LK-4"}
    remember(st, PRODUCT, "ticket.created", p, "r1", {"status": "deferred", "summary": "first"}, "1.0.0")
    remember(st, PRODUCT, "ticket.created", p, "r1", {"status": "handled", "summary": "done"}, "1.0.0", final=True)
    remember(st, PRODUCT, "ticket.created", p, "r1", {"status": "deferred", "summary": "late"}, "1.0.0")
    remember(st, PRODUCT, "ticket.created", p, "r2", {"status": "deferred", "summary": "other rid"}, "1.0.0")
    assert recall(st, PRODUCT, "ticket.created", p, "r2", None) == ({"status": "handled", "summary": "done"}, "1.0.0")
    assert recall(st, PRODUCT, "ticket.created", p, "r1", None) is not None  # finished: a same-rid retry does not run again


# ------------------------------------------------------------------ restart over the same sqlite file
TICKET_TOOLS = {"helpdesk_get_ticket": {"name": "helpdesk_get_ticket", "inputSchema": {
    "type": "object", "properties": {"ticket_id": {"type": "string"}}, "required": ["ticket_id"]}}}

APP = """
def handle(event, ctx):
    t = event['payload']['ticket_id']
    ctx.call('helpdesk_get_ticket', ticket_id=t)
    return {'status': 'handled', 'summary': 'Refunded 12.50 on ' + t}
"""


class FlakyWorld:
    tools = TICKET_TOOLS

    def __init__(self, up):
        self.up, self.calls = up, []

    async def initialize(self, **kw):
        pass

    async def call(self, name, args, fit=True, **kw):
        self.calls.append((name, args))
        if not self.up:
            raise WorldError("ReadTimeout", transient=True)
        return {"ticket_id": args["ticket_id"], "text": "the satay was missing"}


def released_on_disk(data):
    """What the factory leaves on disk for a released version: Factory.restore deploys it again after a restart."""
    d = data / "state" / "deployed" / PRODUCT / "1.0.0"
    d.mkdir(parents=True, exist_ok=True)
    (d / "app.py").write_text(APP, encoding="utf-8")
    (data / "state" / f"{PRODUCT}.json").write_text(json.dumps({"versions": ["1.0.0"]}), encoding="utf-8")


def test_a_restart_on_the_same_disk_resumes_and_answers_resends_the_same(tmp_path, monkeypatch, no_waiting):
    """Run 1: the restarted instance had no disk and answered every re-send with null. Here the second process opens the same
    sqlite file: the live version comes back, the re-send gets the first answer with no app run, and the held retry finishes."""
    async def go():
        released_on_disk(tmp_path)
        fd1 = load_door(tmp_path, monkeypatch)
        fd1.store.put("factory_product", PRODUCT)
        down = FlakyWorld(up=False)
        fd1.ctx["app_world"] = down
        await fd1._restore_built()
        fd1.router.switch("1.0.0", "first release")
        try:
            first = await fd1.t_deliver(ticket("LK-10", "LK-10"))
            assert first["status"] == "deferred" and fd1.store.get("retry:LK-10") is not None
        finally:
            fd1._end_run()  # the process dies: its tasks go, its disk stays
            for a in list(fd1.router.apps.values()):
                await a.stop()
        calls_before = len(down.calls)

        fd2 = load_door(tmp_path, monkeypatch)  # the restart
        up = FlakyWorld(up=True)
        fd2.ctx["app_world"] = up
        try:
            await fd2._restore_built()
            assert fd2.router.live == "1.0.0" and "1.0.0" in fd2.router.apps
            again = await fd2.t_deliver(ticket("LK-10-resend", "LK-10"))
            assert (again["status"], again["summary"]) == (first["status"], first["summary"])
            assert again["served_by_version"] == "1.0.0" and up.calls == [] and len(down.calls) == calls_before
            for _ in range(2000):  # the held retry of LK-10 resumes on the restarted process and finishes
                await REAL_SLEEP(0.01)
                if fd2.store.get("retry:LK-10") is None:
                    break
            assert fd2.store.get("retry:LK-10") is None and len(up.calls) == 1
            final = await fd2.t_deliver(ticket("LK-10-third", "LK-10"))
            assert (final["status"], final["summary"]) == (first["status"], first["summary"])  # the answer that went out stays
            assert len(up.calls) == 1  # still one run of the app for the case
        finally:
            fd2._end_run()
            for a in list(fd2.router.apps.values()):
                await a.stop()
    asyncio.run(go())


# ------------------------------------------------------------------ 5. never a null version
def test_no_live_version_still_names_a_version(door):
    async def go():
        r = await door.t_deliver(ticket("LK-30", "LK-30"))
        assert r["status"] == "deferred" and isinstance(r["served_by_version"], str)
        door.store.put("last_live_version", "1.1.0")
        r2 = await door.t_deliver(ticket("LK-31", "LK-31"))
        assert r2["served_by_version"] == "1.1.0"
        assert (await door.t_deliver(ticket("LK-30", "LK-30"))) == r  # same request_id: same answer
        door._end_run()
    asyncio.run(go())


def test_a_live_version_that_did_not_come_back_is_not_an_error(door):
    async def go():
        door.store.put("live_version", "1.0.0")
        door.router.live = "1.0.0"  # named live, but its app was not restored
        r = await door.t_deliver(ticket("LK-32", "LK-32"))
        assert r["status"] == "deferred" and r["served_by_version"] == "1.0.0"
        door._end_run()
    asyncio.run(go())


def test_run_ended_names_a_version(door):
    assert isinstance(door._run_ended("x")["served_by_version"], str)


# ------------------------------------------------------------------ 6. webhook replay keeps the JSON-RPC id
SECRET = "whsec_" + base64.b64encode(b"consistency-test-key").decode()


def signed(fd, wid, body):
    raw = json.dumps(body).encode()
    ts = str(int(time.time()))
    return raw, {"webhook-id": wid, "webhook-timestamp": ts, "webhook-signature": fd.sign(SECRET, wid, ts, raw),
                 "content-type": "application/json"}


def test_a_webhook_replay_answers_under_the_new_jsonrpc_id(door):
    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=door.app), base_url="http://t") as c:
            msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "describe", "arguments": {}}}
            raw, h = signed(door, "wid-1", msg)
            one = (await c.post("/mcp", content=raw, headers=h)).json()
            raw, h = signed(door, "wid-1", msg | {"id": 7})
            two = (await c.post("/mcp", content=raw, headers=h)).json()
            assert one["id"] == 1 and two["id"] == 7 and two["result"] == one["result"]
            batch = [msg | {"id": "a"}, {"jsonrpc": "2.0", "method": "notifications/initialized"}, msg | {"id": "b"}]
            raw, h = signed(door, "wid-2", batch)
            await c.post("/mcp", content=raw, headers=h)
            raw, h = signed(door, "wid-2", [m | {"id": m["id"] + "2"} if "id" in m else m for m in batch])
            again = (await c.post("/mcp", content=raw, headers=h)).json()
            assert [r["id"] for r in again] == ["a2", "b2"]
    asyncio.run(go())


def test_the_deliver_budget_is_25_seconds(tmp_path, monkeypatch):
    monkeypatch.delenv("DELIVER_BUDGET_SECONDS", raising=False)
    assert load_door(tmp_path, monkeypatch).DELIVER_BUDGET == 25


# ------------------------------------------------------------------ 8. give_up hands over, once, with no money
HANDOVER_TOOLS = {
    "helpdesk_set_status": {"inputSchema": {"type": "object", "properties": {
        "ticket_id": {"type": "string"}, "status": {"type": "string", "enum": ["open", "pending", "solved", "closed"]},
        "idempotency_key": {"type": "string"}}, "required": ["idempotency_key", "status", "ticket_id"]}},
    "teamchat_post": {"inputSchema": {"type": "object", "properties": {
        "channel": {"type": "string"}, "text": {"type": "string"}, "idempotency_key": {"type": "string"}},
        "required": ["channel", "idempotency_key", "text"]}},
    "payments_refund": {"inputSchema": {"type": "object", "properties": {
        "order_id": {"type": "string"}, "amount": {"type": "integer", "minimum": 1}, "reason": {"type": "string"},
        "idempotency_key": {"type": "string"}}, "required": ["amount", "idempotency_key", "order_id", "reason"]}},
}


class HandWorld:
    tools = HANDOVER_TOOLS

    def __init__(self, up=True):
        self.up, self.calls = up, []

    async def initialize(self, **kw):
        pass

    async def call(self, name, args, fit=True, **kw):
        self.calls.append((name, args))
        if not self.up:
            raise WorldError("502", transient=True)
        return {"ok": True}


class Reader0:
    async def read(self, text, fields, now=None):
        return {k: None for k in fields}


def product_app(tmp_path, world):
    return ProductApp(PRODUCT, "1.0.0", tmp_path, Store(tmp_path / "p.db"), lambda: world, Reader0(), {})


def test_give_up_sets_pending_and_posts_once_without_money(tmp_path):
    async def go():
        w = HandWorld()
        a = product_app(tmp_path, w)
        a.store.put("handover_channel", "accounts")
        p = {"order_id": "LKO-19", "ticket_id": "LK-19"}
        r = await a.give_up("ticket.created", p, "LK-19", "AppError: refused")
        await a.give_up("ticket.created", p, "LK-19-again", "AppError: refused")
        assert r["status"] == "deferred"
        names = [n for n, _ in w.calls]
        assert names == ["helpdesk_set_status", "teamchat_post"]
        assert w.calls[0][1]["status"] == "pending" and w.calls[1][1]["channel"] == "accounts"
        assert all(k.startswith("larkspur-pantry:handover:LK-19") for k in [c[1]["idempotency_key"] for c in w.calls])
        assert recall(a.store, PRODUCT, "ticket.created", p, "LK-19-resend", None)[0] == r  # its answer is the case's answer
    asyncio.run(go())


def test_give_up_with_no_channel_only_sets_pending(tmp_path):
    async def go():
        w = HandWorld()
        a = product_app(tmp_path, w)
        await a.give_up("ticket.created", {"ticket_id": "LK-5"}, "LK-5", "x")
        assert [n for n, _ in w.calls] == ["helpdesk_set_status"]
    asyncio.run(go())


def test_give_up_answers_even_when_the_world_is_down(tmp_path):
    async def go():
        w = HandWorld(up=False)
        a = product_app(tmp_path, w)
        r = await a.give_up("ticket.created", {"ticket_id": "LK-6"}, "LK-6", "x")
        assert r["status"] == "deferred" and a.store.get(f"handover:{PRODUCT}:LK-6") is None  # tried again next time, same keys
        assert not any(n.startswith("payments") for n, _ in w.calls)
    asyncio.run(go())


def test_a_repeated_request_id_is_answered_from_store_and_leaves_a_row(door, tmp_path):
    """The same request_id twice: the first answer again, the app runs once, and deliveries.jsonl shows the repeat."""
    async def go():
        app = FakeApp(door)
        go_live(door, app)
        door.ctx["run_id"] = "run-x"
        first = await door.t_deliver(ticket("LK-9", "LK-9"))
        again = await door.t_deliver(ticket("LK-9", "LK-9"))
        assert again == first and app.runs == ["LK-9"]
        rows = [json.loads(x) for x in (tmp_path / "deliveries" / "run-x" / "deliveries.jsonl").read_text(encoding="utf-8").splitlines()]
        rows = [r for r in rows if r["request_id"] == "LK-9"]
        assert rows[-1]["note"] == "repeat of request_id: first answer returned" and rows[-1]["served_by_version"] == first["served_by_version"]
    asyncio.run(go())


def test_give_up_replies_signed_once_like_the_floor(tmp_path):
    """Rehearsal reh-5: a version that crashes on some tickets may now go live instead of the floor; a ticket it crashes on gets what
    the floor gives every ticket: pending, a note, and one signed reply to the customer."""
    tools = HANDOVER_TOOLS | {"helpdesk_reply": {"inputSchema": {"type": "object", "properties": {
        "ticket_id": {"type": "string"}, "text": {"type": "string"}, "idempotency_key": {"type": "string"}},
        "required": ["idempotency_key", "text", "ticket_id"]}}}

    class ReplyWorld(HandWorld):
        pass
    ReplyWorld.tools = tools

    async def go():
        w = ReplyWorld()
        a = product_app(tmp_path, w)
        a.store.put("handover_channel", "accounts")
        a.store.put("reply_signature", "The Larkspur Pantry team")
        await a.give_up("ticket.created", {"ticket_id": "LK-7"}, "LK-7", "AppError: it crashed")
        await a.give_up("ticket.created", {"ticket_id": "LK-7"}, "LK-7-again", "AppError: it crashed")
        assert [n for n, _ in w.calls] == ["helpdesk_set_status", "helpdesk_reply", "teamchat_post"]
        assert w.calls[1][1]["text"].endswith("\n\nThe Larkspur Pantry team") and not any(n.startswith("payments") for n, _ in w.calls)
    asyncio.run(go())
