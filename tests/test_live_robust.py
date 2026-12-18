"""Live traffic under load and outages: the 'load-and-retries' findings from Larkspur run 1 (Friday, client Larkspur Pantry).

1. An app error that is not an outage (an uncaught refusal) is not run again, except once on the older version after a pull.
2. An outage is waited out by time (up to RETRY_MAX_AGE_S), not by a count of 6 tries.
3. One slow event ends alone; the app process stops only for an endless loop.
4. The world client keeps at most WORLD_PARALLEL requests in flight and stops calling a world that does not answer.
5. /records.zip is built off the event loop, so /health keeps answering on a host with a tenth of a CPU.
No model, no network: fake apps, a fake MCP server and real app processes on fake services.
"""
import asyncio
import hashlib
import importlib
import json
import sys
import threading
import time
import types

import httpx
import pytest

from harness import world as world_mod
from harness.factory.process import AppError, AppProcess
from harness.store import Store
from harness.world import World, WorldError

REAL_SLEEP = asyncio.sleep
CLOCK = [1_000_000.0]  # the fake wall clock some tests move forward


@pytest.fixture
def no_waiting(monkeypatch):
    """Every wait is over at once, and moves the fake clock forward by what was asked for."""
    async def quick(s, *a):
        CLOCK[0] += float(s or 0)
        await REAL_SLEEP(0)
    monkeypatch.setattr(asyncio, "sleep", quick)


# ------------------------------------------------------------------ the front door
@pytest.fixture
def door(tmp_path, monkeypatch, no_waiting):
    """A private copy of the front door: its own store and records, never the running service's."""
    for k, v in {"STORE_PATH": tmp_path / "h.db", "DATA_ROOT": tmp_path}.items():
        monkeypatch.setenv(k, str(v))
    for m in ("harness.orders", "harness.frontdoor"):
        monkeypatch.delitem(sys.modules, m, raising=False)
    fd = importlib.import_module("harness.frontdoor")
    (tmp_path / "conversations").mkdir()
    fd.store.put("factory_product", "larkspur-pantry")  # a factory-built app, as in the Friday run
    return fd


class FakeApp:
    """A released version whose handle() fails as `fail(run_number)` says (None = it works)."""

    def __init__(self, fd, version, fail=lambda n: None):
        self.fd, self.version, self.fail, self.runs, self.retry_key_kept = fd, version, fail, [], []

    def health(self):
        return {"ok": True}

    async def handle(self, kind, payload, rid, virtual_now):
        self.runs.append(rid)
        if len(self.runs) > 1:
            self.retry_key_kept.append(self.fd.store.get(f"retry:{rid}") is not None)
        e = self.fail(len(self.runs))
        if e:
            raise e
        return {"status": "handled", "summary": "done"}

    async def give_up(self, kind, payload, rid, error):
        self.fd.store.event("delivery.needs_person", request_id=rid, error=error)
        return {"status": "deferred", "summary": f"for a person: {error}"}


def go_live(fd, *apps):
    for a in apps:
        fd.router.deploy(a)
        fd.router.switch(a.version, "test")


async def settle(fd, rounds=400):
    for _ in range(rounds):
        await REAL_SLEEP(0)
        if not fd.run_tasks:
            return


def deliver(fd, rid="r1"):
    return fd.t_deliver({"request_id": rid, "kind": "ticket.created", "payload": {"ticket_id": rid}})


def count(fd, kind, rid=None):
    rows = fd.store.db.execute("select data from events where kind=?", (kind,)).fetchall()
    return sum(1 for (d,) in rows if rid is None or json.loads(d).get("request_id") == rid)


def logged(fd, rid):
    p = fd.DATA / "deliveries" / (fd.ctx.get("run_id") or fd.store.get("run_id") or "no-run") / "deliveries.jsonl"
    return [x for x in map(json.loads, p.read_text(encoding="utf-8").splitlines()) if x["request_id"] == rid]


def test_an_outage_is_waited_out_not_counted(door):
    """Run 1: 57 tickets gave up after 6 tries (195 s of waiting) while Sim Hours was still down. 10 down runs now still finish."""
    async def go():
        app = FakeApp(door, "1.0.0", lambda n: AppError("ReadTimeout('')", down=True) if n <= 10 else None)
        go_live(door, app)
        assert (await deliver(door))["status"] == "deferred"
        await settle(door, rounds=5000)
        assert len(app.runs) == 11 and all(app.retry_key_kept)
        assert logged(door, "r1")[-1]["status"] == "handled"
        assert count(door, "delivery.gave_up") == 0 and door.store.get("retry:r1") is None
    asyncio.run(go())


def test_an_outage_gives_up_after_the_max_age(door, monkeypatch):
    async def go():
        monkeypatch.setattr(door, "time", types.SimpleNamespace(time=lambda: CLOCK[0], strftime=time.strftime, gmtime=time.gmtime))
        monkeypatch.setattr(door, "RETRY_MAX_AGE_S", 100)
        app = FakeApp(door, "1.0.0", lambda n: AppError("the app process stopped", down=True))
        go_live(door, app)
        await deliver(door)
        await settle(door, rounds=5000)
        # waits 5, 10, 20, 40, 60 s: the 5th background run starts at +135 s, past the 100 s
        assert len(app.runs) == 1 + 5 and all(app.retry_key_kept)
        assert count(door, "delivery.gave_up", "r1") == 1 and count(door, "delivery.needs_person", "r1") == 1
        assert door.store.get("retry:r1") is None
    asyncio.run(go())


def test_a_refusal_goes_to_a_person_at_once(door):
    """Run 1: LK-2's refused payments_issue_credit was sent 7 more times; 254 background runs failed on a refusal."""
    async def go():
        app = FakeApp(door, "1.0.0", lambda n: AppError('ToolRefused: tool error: {"code": "invalid_args"}', down=False))
        go_live(door, app)
        first = await deliver(door)
        await settle(door)
        assert len(app.runs) == 1 and first["status"] == "deferred" and "for a person" in first["summary"]
        assert count(door, "delivery.retry_failed") == 0 and count(door, "delivery.needs_person", "r1") == 1
        assert door.store.get("retry:r1") is None
    asyncio.run(go())


def test_a_crash_runs_once_more_on_the_version_before_when_it_is_pulled(door, monkeypatch):
    """factory.watch pulls a version on its 3rd crashing delivery. The first two wait for that, then run once on the old one."""
    gate = asyncio.Event()

    async def held(*_):
        await gate.wait()
        await REAL_SLEEP(0)

    async def go():
        monkeypatch.setattr(asyncio, "sleep", held)
        old = FakeApp(door, "1.0.0")
        new = FakeApp(door, "1.1.0", lambda n: AppError("KeyError: 'amount'", down=False))
        go_live(door, old, new)
        for rid in ("r1", "r2", "r3"):
            assert (await deliver(door, rid))["status"] == "deferred"
        assert door.store.get("pulled:1.1.0") == "1.0.0" and door.router.live == "1.0.0"
        gate.set()
        await settle(door, rounds=2000)
        assert new.runs == ["r1", "r2", "r3"] and sorted(old.runs) == ["r1", "r2", "r3"]
        assert count(door, "delivery.needs_person") == 0
    asyncio.run(go())


def test_a_crash_that_is_not_pulled_goes_to_a_person_without_running_again(door):
    async def go():
        old, new = FakeApp(door, "1.0.0"), FakeApp(door, "1.1.0", lambda n: AppError("KeyError: 'amount'", down=False))
        go_live(door, old, new)
        await deliver(door)
        await settle(door, rounds=2000)  # waits for a pull that does not come (one crash is not three)
        assert new.runs == ["r1"] and old.runs == [] and count(door, "delivery.needs_person", "r1") == 1
    asyncio.run(go())


def hook_request(fd, wid, body: dict, secret="s3cret"):
    raw, ts = json.dumps(body).encode(), str(int(time.time()))
    headers = {"webhook-id": wid, "webhook-timestamp": ts, "webhook-signature": fd.sign(secret, wid, ts, raw)}

    async def read():
        return raw
    return types.SimpleNamespace(headers=headers, body=read)


def test_a_refused_webhook_goes_to_a_person_once_and_its_copies_are_not_run(door):
    """The world sends a failed webhook again (+5 s, +30 s, +2 min). Once it is with a person, a copy is answered, not run again."""
    async def go():
        door.store.put("webhook_secrets", ["s3cret"])
        app = FakeApp(door, "1.0.0", lambda n: AppError('ToolRefused: tool error: {"code": "channel_unknown"}', down=False))
        go_live(door, app)
        body = {"type": "order.updated", "data": {"order_id": "O1"}}
        first = await door.hooks(hook_request(door, "wh-1", body))
        await settle(door)
        again = await door.hooks(hook_request(door, "wh-1", body))
        assert first.status_code == 503 and again == {"received": True, "duplicate": True}
        assert app.runs == ["hook-wh-1"] and count(door, "delivery.needs_person", "hook-wh-1") == 1
        assert door.store.get("retry:hook-wh-1") is None
    asyncio.run(go())


def test_a_restart_keeps_the_age_of_a_retry(door, monkeypatch):
    """The retry: record holds when the delivery first failed, so a restart does not start its 90 minutes again."""
    async def go():
        monkeypatch.setattr(door, "time", types.SimpleNamespace(time=lambda: CLOCK[0], strftime=time.strftime, gmtime=time.gmtime))
        monkeypatch.setattr(door, "RETRY_MAX_AGE_S", 100)
        app = FakeApp(door, "1.0.0", lambda n: AppError("the app process stopped", down=True))
        go_live(door, app)
        door.store.put("retry:r1", {"rid": "r1", "kind": "ticket.created", "payload": {}, "virtual_now": None, "version": "1.0.0",
                                    "since": CLOCK[0] - 200})
        await door._retry_later("r1", "ticket.created", {}, None, "1.0.0")  # as _restore_built resumes it
        assert app.runs == [] and count(door, "delivery.needs_person", "r1") == 1 and door.store.get("retry:r1") is None
    asyncio.run(go())


def test_records_are_built_off_the_event_loop_and_health_still_answers(door, monkeypatch):
    """Run 1: Render stopped the instance at 14:38 UTC when /health took over 5 s."""
    monkeypatch.setattr(door, "RECORDS_TOKEN_SHA256", hashlib.sha256(b"t").hexdigest())
    door.store.event("delivery.error", request_id="r1", error="x")
    building, finish = threading.Event(), threading.Event()
    real = door._records_zip

    def slow(*a):
        building.set()
        assert finish.wait(10)
        return real(*a)
    monkeypatch.setattr(door, "_records_zip", slow)

    async def go():
        t = asyncio.create_task(door.records(types.SimpleNamespace(headers={"x-records-token": "t"})))
        while not building.is_set():
            await REAL_SLEEP(0.01)
        assert (await asyncio.wait_for(door.health(), 2))["ok"]  # the loop is free while the zip is built
        finish.set()
        return await asyncio.wait_for(t, 10)
    import io
    import zipfile
    z = zipfile.ZipFile(io.BytesIO(asyncio.run(go()).body))
    assert json.loads(z.read("store_dump.json"))["events"][-1]["kind"] == "delivery.error"


def test_records_do_not_wait_for_the_store_lock(door):
    held, release = threading.Event(), threading.Event()

    def holder():
        with door.store.lock:
            held.set()
            release.wait(30)
    threading.Thread(target=holder, daemon=True).start()
    held.wait(5)
    try:
        body = asyncio.run(asyncio.wait_for(asyncio.to_thread(door._records_zip, {}), 5))
    finally:
        release.set()
    assert body[:2] == b"PK"


# ------------------------------------------------------------------ one app process, many events
BOOKING = {"get_booking": {"name": "get_booking", "inputSchema": {"type": "object", "properties": {"booking_id": {"type": "string"}},
                                                                 "required": ["booking_id"]}}}


class SlowWorld:
    """get_booking takes 10 s for booking SLOW and 0.7 s for the others. Remembers calls that were cancelled."""

    tools = BOOKING

    def __init__(self):
        self.cancelled = []

    async def initialize(self):
        pass

    async def call(self, name, args, fit=True):
        try:
            await asyncio.sleep(10 if args["booking_id"] == "SLOW" else 0.7)
        except asyncio.CancelledError:
            self.cancelled.append(args["booking_id"])
            raise
        return {"booking_id": args["booking_id"], "paid": 5}


APP = """
DOWN = []

def handle(event, ctx):
    b = event['payload']['booking_id']
    if b == 'COUNT':
        return {'status': 'handled', 'summary': str(len(DOWN))}
    if b == 'LOOP':
        while True:
            pass
    try:
        ctx.call('get_booking', booking_id=b)
    except ctx.ToolDown:
        DOWN.append(b)
        raise
    return {'status': 'handled', 'summary': 'ok ' + b}
"""


class Reader0:
    async def read(self, text, fields, now=None):
        return {k: None for k in fields}


def released(tmp_path, world, code=APP):
    from harness.factory.product import ProductApp
    d = tmp_path / "1.0.0"
    d.mkdir(exist_ok=True)
    (d / "app.py").write_text(code, encoding="utf-8")
    return ProductApp("shop", "1.0.0", d, Store(tmp_path / "s.db"), lambda: world, Reader0(), {})


def test_a_slow_event_ends_alone_and_the_process_keeps_running(tmp_path, monkeypatch):
    """Run 1: 4 event timeouts stopped the shared process; 141 other event runs failed with 'the app process stopped'."""
    from harness.factory import product
    monkeypatch.setattr(product, "EVENT_LIMIT_S", 1.0)

    async def go():
        w = SlowWorld()
        a = await released(tmp_path, w).start()
        try:
            slow = asyncio.create_task(a.handle("look", {"booking_id": "SLOW"}, "r-slow", None))
            await REAL_SLEEP(0.6)
            assert (await a.handle("look", {"booking_id": "B2"}, "r2", None))["summary"] == "ok B2"  # across the slow one's limit
            with pytest.raises(AppError) as e:
                await slow
            assert e.value.down and "waiting for the services" in str(e.value)
            assert w.cancelled == ["SLOW"]  # its call does not run on beside the retry
            for _ in range(50):  # the slow event's thread was told: ToolDown, so it ended instead of waiting for ever
                r = await a.handle("look", {"booking_id": "COUNT"}, "r3", None)
                if r["summary"] == "1":
                    break
                await REAL_SLEEP(0.05)
            assert r["summary"] == "1" and a.proc.restarts == 0
        finally:
            await a.stop()
    asyncio.run(go())


def test_an_endless_loop_still_stops_the_process(tmp_path, monkeypatch):
    from harness.factory import product
    monkeypatch.setattr(product, "EVENT_LIMIT_S", 1.0)

    async def go():
        a = await released(tmp_path, SlowWorld()).start()
        try:
            with pytest.raises(AppError) as e:
                await a.handle("look", {"booking_id": "LOOP"}, "r1", None)
            # not an outage: a re-run loops again, so the front door hands it to a person instead of waiting it out for 90 min
            assert not e.value.down and "busy without waiting" in str(e.value)
            assert (await a.handle("look", {"booking_id": "B2"}, "r2", None))["summary"] == "ok B2"
            assert a.proc.restarts == 1
        finally:
            await a.stop()
    asyncio.run(go())


def test_a_process_that_hangs_as_a_whole_is_an_outage(tmp_path, monkeypatch):
    """No pong either: the runner itself is stuck (a starved host), not one event's code. That is waited out like an outage."""
    from harness.factory import product
    monkeypatch.setattr(product, "EVENT_LIMIT_S", 1.0)

    async def go():
        a = await released(tmp_path, SlowWorld()).start()

        async def no_pong(*_):
            return False
        a.proc.ping = no_pong
        try:
            with pytest.raises(AppError) as e:
                await a.handle("look", {"booking_id": "LOOP"}, "r1", None)
            assert e.value.down and "busy" not in str(e.value)
        finally:
            await a.stop()
    asyncio.run(go())


class McpServer:
    """A small MCP server. `reply(args)` answers a tools/call: an httpx.Response, an Exception, a tool's reply as a dict, or a whole
    result with isError."""

    def __init__(self, reply):
        self.reply, self.calls, self.now, self.most = reply, [], 0, 0

    def world(self, breaker=True):
        w = World("https://world.test/mcp", "tok", label="app", breaker=breaker)
        w.client = httpx.AsyncClient(transport=httpx.MockTransport(self))
        return w

    async def __call__(self, req):
        m = json.loads(req.content)
        if m["method"] == "initialize":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": m["id"], "result": {}}, headers={"mcp-session-id": "s1"})
        if m["method"].startswith("notifications/"):
            return httpx.Response(202)
        if m["method"] == "tools/list":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": m["id"], "result": {"tools": list(BOOKING.values())}})
        args = m["params"]["arguments"]
        self.calls.append(args.get("booking_id"))
        self.now += 1
        self.most = max(self.most, self.now)
        try:
            out = await self.reply(args)
        finally:
            self.now -= 1
        if isinstance(out, Exception):
            raise out
        if isinstance(out, httpx.Response):
            return out
        result = out if "isError" in out else {"structuredContent": out}
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": m["id"], "result": result})


def test_time_queued_for_the_world_does_not_count_toward_the_event_limit(tmp_path, monkeypatch):
    from harness.factory import product
    monkeypatch.setattr(product, "EVENT_LIMIT_S", 1.0)

    async def reply(args):
        await REAL_SLEEP(1.5 if args["booking_id"] == "HOLD" else 0.1)
        return {"paid": 5}

    async def go():
        w = McpServer(reply).world()
        w._gate = asyncio.Semaphore(1)
        a = await released(tmp_path, w).start()
        try:
            hold = asyncio.create_task(w.call("get_booking", {"booking_id": "HOLD"}))
            await REAL_SLEEP(0.1)
            r = await a.handle("look", {"booking_id": "B1"}, "r1", None)  # about 1.5 s in the queue, then 0.1 s of work
            assert r["summary"] == "ok B1"
            await hold
        finally:
            await a.stop()
    asyncio.run(go())


# ------------------------------------------------------------------ the world client
@pytest.fixture
def clock(monkeypatch):
    """The world module's wall clock, moved by hand. Waits are over at once."""
    now = [1_000_000.0]
    monkeypatch.setattr(world_mod, "time", types.SimpleNamespace(time=lambda: now[0], monotonic=time.monotonic))

    async def quick(_s, *a):
        await REAL_SLEEP(0)
    monkeypatch.setattr(asyncio, "sleep", quick)
    return now


def test_no_more_than_world_parallel_requests_at_once():
    async def reply(args):
        await REAL_SLEEP(0.01)
        return {"paid": 5}

    async def go():
        s = McpServer(reply)
        w = s.world()
        assert await asyncio.gather(*(w.call("get_booking", {"booking_id": f"B{i}"}) for i in range(30))) == [{"paid": 5}] * 30
        assert 1 < s.most == world_mod.WORLD_PARALLEL
    asyncio.run(go())


def test_a_world_that_answers_nothing_is_not_hammered(clock):
    """Run 1: 3818 call records for 464 distinct calls; from +1800 s, 1956 calls and none answered."""
    async def reply(args):
        return httpx.Response(502)

    async def go():
        s = McpServer(reply)
        w = s.world()
        out = await asyncio.gather(*(w.call("get_booking", {"booking_id": f"B{i}"}) for i in range(20)), return_exceptions=True)
        assert all(isinstance(e, WorldError) and e.transient for e in out)
        sent = len(s.calls)
        assert sent <= 40  # before: 20 calls x 8 attempts = 160
        with pytest.raises(WorldError) as e:
            await w.call("get_booking", {"booking_id": "X"})
        assert e.value.transient and "breaker" in str(e.value) and len(s.calls) == sent  # open: nothing is sent
    asyncio.run(go())


def test_the_breaker_opens_after_a_quiet_minute_and_closes_on_an_answer(clock):
    up = [False]

    async def reply(args):
        return {"paid": 5} if up[0] else httpx.Response(503)

    async def go():
        s = McpServer(reply)
        w = s.world()
        with pytest.raises(WorldError):
            await w.call("get_booking", {"booking_id": "A"}, retries=0)
        clock[0] += 61
        with pytest.raises(WorldError):
            await w.call("get_booking", {"booking_id": "B"}, retries=0)  # failing for 61 s with no answer: open
        with pytest.raises(WorldError, match="breaker"):
            await w.call("get_booking", {"booking_id": "C"})
        assert s.calls == ["A", "B"]
        clock[0] += 31
        with pytest.raises(WorldError, match="503"):
            await w.call("get_booking", {"booking_id": "P1"})  # the probe fails: open again, and it does not try again itself
        with pytest.raises(WorldError, match="breaker"):
            await w.call("get_booking", {"booking_id": "C2"})
        clock[0] += 31
        up[0] = True
        assert await w.call("get_booking", {"booking_id": "P2"}) == {"paid": 5}  # the probe; its answer closes the breaker
        assert await w.call("get_booking", {"booking_id": "E"}) == {"paid": 5}
        up[0] = False
        with pytest.raises(WorldError, match="503"):
            await w.call("get_booking", {"booking_id": "F"}, retries=0)  # the failures before the answer no longer count
        with pytest.raises(WorldError, match="503"):
            await w.call("get_booking", {"booking_id": "G"}, retries=0)
        assert s.calls == ["A", "B", "P1", "P2", "E", "F", "G"]
    asyncio.run(go())


def test_refusals_are_answers_and_do_not_open_the_breaker(clock):
    async def reply(args):
        return {"isError": True, "structuredContent": {"error": "subscription_unknown"}}

    async def go():
        s = McpServer(reply)
        w = s.world()
        for i in range(25):
            with pytest.raises(WorldError) as e:
                await w.call("get_booking", {"booking_id": f"B{i}"})
            assert e.value.refused
        clock[0] += 120
        with pytest.raises(WorldError) as e:
            await w.call("get_booking", {"booking_id": "last"})
        assert e.value.refused and len(s.calls) == 26
    asyncio.run(go())


def test_a_cancelled_probe_does_not_keep_the_breaker_open(clock):
    gate, up = asyncio.Event(), [False]

    async def reply(args):
        if args["booking_id"] == "PROBE":
            await gate.wait()
        return {"paid": 5} if up[0] else httpx.Response(503)

    async def go():
        s = McpServer(reply)
        w = s.world()
        for b in ("A", "B"):
            with pytest.raises(WorldError):
                await w.call("get_booking", {"booking_id": b}, retries=0)
            clock[0] += 61
        probe = asyncio.create_task(w.call("get_booking", {"booking_id": "PROBE"}))
        while "PROBE" not in s.calls:
            await REAL_SLEEP(0)
        probe.cancel()  # its event ended
        assert (await asyncio.gather(probe, return_exceptions=True))[0].__class__ is asyncio.CancelledError
        up[0] = True
        assert await w.call("get_booking", {"booking_id": "NEXT"}) == {"paid": 5}
    asyncio.run(go())


def test_an_answer_to_a_call_sent_before_the_breaker_opened_lets_calls_through(clock):
    """Up to WORLD_PARALLEL calls are in flight when it opens. One of them answering means the world is up: calls go through at once,
    not only after the probe is back (up to 30 s later), and that probe's failure alone does not open it again."""
    gates, up = {"S": asyncio.Event(), "PROBE": asyncio.Event()}, {"S": True, "PROBE": False}

    async def reply(args):
        b = args["booking_id"]
        if b in gates:
            await gates[b].wait()
            return {"paid": 5} if up[b] else httpx.Response(503)
        return httpx.Response(503) if b in ("A", "B") else {"paid": 5}

    async def go():
        s = McpServer(reply)
        w = s.world()
        early = asyncio.create_task(w.call("get_booking", {"booking_id": "S"}, retries=0))
        while "S" not in s.calls:
            await REAL_SLEEP(0)
        for b in ("A", "B"):
            with pytest.raises(WorldError):
                await w.call("get_booking", {"booking_id": b}, retries=0)
            clock[0] += 61
        probe = asyncio.create_task(w.call("get_booking", {"booking_id": "PROBE"}, retries=0))
        while "PROBE" not in s.calls:
            await REAL_SLEEP(0)
        gates["S"].set()
        assert await early == {"paid": 5}
        assert await w.call("get_booking", {"booking_id": "N1"}, retries=0) == {"paid": 5}  # before: "breaker open"
        gates["PROBE"].set()
        assert isinstance((await asyncio.gather(probe, return_exceptions=True))[0], WorldError)
        assert await w.call("get_booking", {"booking_id": "N2"}, retries=0) == {"paid": 5}
    asyncio.run(go())


def test_the_breaker_is_for_built_apps_only_not_the_halden_desk(tmp_path, clock):
    """The Halden desk calls the same app world (World(label="app")) directly; its outage handling stays as it was: 8 tries a call."""
    from harness.factory.targets import LiveTarget

    async def reply(args):
        return httpx.Response(502)

    async def go():
        s = McpServer(reply)
        w = s.world(breaker=False)  # as orders.py and frontdoor._rehydrate make the app world
        out = await asyncio.gather(*(w.call("get_booking", {"booking_id": f"B{i}"}) for i in range(5)), return_exceptions=True)
        assert all(isinstance(e, WorldError) and "502" in str(e) for e in out) and len(s.calls) == 5 * 8 and w.breaker is None
        await LiveTarget("shop", "1.0.0", Store(tmp_path / "s.db"), lambda: w, None, {}).ready()
        assert w.breaker is not None  # live traffic of a built app turns it on
    asyncio.run(go())


def test_live_traffic_tries_a_failing_call_three_times(tmp_path, no_waiting):
    """Run 1: 270 calls used all 8 tries and still failed; up to about 270 s each, close to the 300 s event limit."""
    from harness.factory.targets import Down, LiveTarget

    async def reply(args):
        return httpx.Response(502)

    async def go():
        s = McpServer(reply)
        w = s.world()
        t = LiveTarget("shop", "1.0.0", Store(tmp_path / "s.db"), lambda: w, None, {})
        with pytest.raises(Down):
            await t.ask({"op": "call", "tool": "get_booking", "key": None, "args": {"booking_id": "B1"}})
        assert s.calls == ["B1"] * 3
    asyncio.run(go())
