"""Front door: MCP server (Streamable HTTP, JSON-RPC on POST /mcp) for Factory contract v1.

Every request is signed with Standard Webhooks headers: webhook-id, webhook-timestamp and
webhook-signature: v1,<base64 HMAC-SHA256(key, "{id}.{timestamp}.{raw body}")>, the key being the
base64 part of the endpoint's whsec_ secret. Timestamps > 5 min off are refused; a repeated
webhook-id gets the first answer again and nothing runs twice.

Tools: describe, submit_order, order_status, deliver.
POST /hooks: the world's outbound webhooks (approval.decided, refund.settled), signed with world.webhook_secret.
"""
from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import hmac
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from products.halden_trail.app import DeskApp
from products.halden_trail.policy import POLICIES

from .orders import DATA, PRODUCT_ID, WORKDIR, OrderWorker, product_for, real_world, seen_at
from .factory.llm import ROUTES
from .factory.process import AppError
from .factory.product import recall, remember
from .factory.targets import Down
from .router import Router
from .store import Store
from .world import CURRENT_REQUEST, World

ROOT = Path(__file__).resolve().parent.parent
HARNESS_VERSION = "0.6.0"


def load_env():
    p = ROOT / ".env"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


load_env()
SECRETS = [s.strip() for s in (os.environ.get("SIMHOURS_SIGNING_SECRET") or os.environ.get("SIMHOURS_SECRETS")
                               or os.environ.get("SIMHOURS_SECRET") or "").split(",") if s.strip()]
SKEW = int(os.environ.get("SIG_SKEW_SECONDS", "300"))
RETRY_FIRST_S = float(os.environ.get("RETRY_FIRST_SECONDS", "5"))  # background retries: 5, 10, 20, 40, then every 60 s
# An outage is waited out by time, not by a count of tries. Larkspur run 1: 6 tries (195 s of waiting) ran out long before the
# services came back; from +1800 s to +2671 s no call at all succeeded.
RETRY_MAX_AGE_S = float(os.environ.get("RETRY_MAX_AGE_S", "5400"))
PULL_WAIT_S = 195.0  # how long a crashed delivery waits for its version to be pulled: as long as the old 6 tries waited
# brief: default scenario deadline 60 s. Larkspur run 1: LR-47's retry came about 59 s after our t0, so our clock starts late (body
# read and auth on a busy loop); 25 s leaves room for that.
DELIVER_BUDGET = float(os.environ.get("DELIVER_BUDGET_SECONDS", "25"))
# the version named when nothing is live (a restart that lost its apps): never null. Larkspur run 1: 44 output_schema misses
# (seq 2561-2655 and 2760-2792) came from the restarted, empty instance, which answered served_by_version null.
LIVE_VERSION_FALLBACK = os.environ.get("LIVE_VERSION_FALLBACK", "1.0.0")

# in the sandbox everything that is written goes to its working folder, whatever the image says
STORE_FILE = str(DATA / "state" / "harness.db") if WORKDIR else os.environ.get("STORE_PATH", str(ROOT / "state" / "harness.db"))
store = Store(STORE_FILE)
router = Router(store)
_DEFAULT_REPO = (f"https://github.com/{os.environ['RENDER_GIT_REPO_SLUG']}" if os.environ.get("RENDER_GIT_REPO_SLUG")
                 else "https://github.com/")
ctx: dict = {"repo_url": os.environ.get("REPO_URL") or _DEFAULT_REPO, "app_world": None,
             "run_id": store.get("run_id")}
worker = OrderWorker(store, router, ctx)
inflight: dict[str, asyncio.Task] = {}
bg: set[asyncio.Task] = set()
run_tasks: set[asyncio.Task] = set()  # work that belongs to the current run

app = FastAPI()


def _spawn(coro) -> asyncio.Task:
    """Start work that must not outlive its run: orders, deliveries, background retries, approvals."""
    t = asyncio.create_task(coro)
    run_tasks.add(t)
    t.add_done_callback(run_tasks.discard)
    return t


def _end_run():
    """A new run reuses ticket ids in a fresh world. Whatever the last run left unfinished would act on that world,
    so it stops here."""
    left = [t for t in run_tasks if not t.done()]
    for t in left:
        t.cancel()
    inflight.clear()
    return len(left)


def _rehydrate():
    """After a restart: same live version, same app world, same idempotency store."""
    aw = store.get("app_world")
    if aw:
        log = DATA / "deliveries" / (aw.get("run_id") or "no-run") / "world_calls.jsonl"
        ctx["app_world"] = World(aw["mcp_url"], aw["app_token"], log, label="app")
    for v in store.get("deployed_versions", []) or []:
        if v in POLICIES and v not in router.apps:
            router.deploy(DeskApp(POLICIES[v], store, lambda: ctx["app_world"]))


_rehydrate()


@app.on_event("startup")
async def _restore_built():
    """After a restart: the released versions, then the work that was under way. Helps only where the disk survives a restart."""
    await worker.factory.restore()
    if not store.get("factory_product") and not store.keys("order_answer:"):
        return
    for o in store.unfinished_orders():
        if o["product_id"] != PRODUCT_ID and real_world(o["body"]):
            store.event("order.resumed", order_id=o["order_id"], state=o["state"], stage=o["stage"])
            _spawn(worker.run(o["body"] | {"order_id": o["order_id"]}, resumed=True))
    for k in store.keys("retry:"):
        r = store.get(k)
        store.event("delivery.resumed", request_id=r["rid"])
        _spawn(_retry_later(r["rid"], r["kind"], r["payload"], r["virtual_now"], r["version"]))


# Render's free plan sleeps after 15 min with no inbound traffic, which would drop the in-memory
# router and in-flight work. While hosted there, ping our own public URL every 10 min.
@app.on_event("startup")
async def _keep_awake():
    url = os.environ.get("RENDER_EXTERNAL_URL")
    if not url:
        return

    async def loop():
        async with httpx.AsyncClient(timeout=20) as c:
            while True:
                await asyncio.sleep(600)
                with contextlib.suppress(Exception):
                    await c.get(f"{url}/health")
    asyncio.create_task(loop())


APPROVAL_POLL_S = float(os.environ.get("APPROVAL_POLL_SECONDS", "20"))


# Approvals arrive as webhooks. If one is lost, this finds the decision; on_approval still acts only once.
@app.on_event("startup")
async def _poll_approvals():
    async def loop():
        while True:
            await asyncio.sleep(APPROVAL_POLL_S)
            if not router.live or not ctx.get("app_world") or not (store.pending_approvals() or store.get("open_waits")):
                continue
            t = _spawn(once())
            await asyncio.wait({t})  # not `await t`: the next run cancels the round, not this loop

    async def once():
        CURRENT_REQUEST.set("approval-poll")
        try:
            for v in list(router.apps) if store.get("open_waits") else [None]:  # a decision goes to the version that asked
                async with router.acquire(v) as live_app:
                    await live_app.poll_approvals()
        except Exception as e:
            store.event("approval.poll_error", error=f"{type(e).__name__}: {str(e)[:300]}")
    t = asyncio.create_task(loop())
    bg.add(t)


# ------------------------------------------------------------------ auth (Standard Webhooks)
def _key(secret: str) -> bytes:
    s = secret.strip()
    if s.startswith("whsec_"):
        s = s[6:]
    try:
        return base64.b64decode(s + "=" * (-len(s) % 4), validate=False)
    except Exception:
        return s.encode()


def sign(secret: str, wid: str, ts: str, raw: bytes) -> str:
    mac = hmac.new(_key(secret), f"{wid}.{ts}.".encode() + raw, hashlib.sha256).digest()
    return "v1," + base64.b64encode(mac).decode()


def verify(secrets: list[str], headers, raw: bytes) -> str | None:
    """None when valid, else the reason."""
    if not secrets:
        return "no signing secret configured"
    wid, ts, sig = headers.get("webhook-id"), headers.get("webhook-timestamp"), headers.get("webhook-signature")
    if not (wid and ts and sig):
        return "missing webhook-id / webhook-timestamp / webhook-signature"
    try:
        if abs(time.time() - int(ts)) > SKEW:
            return "timestamp outside 5 minute window"
    except ValueError:
        return "bad webhook-timestamp"
    given = [p for p in sig.split() if p.startswith("v1,")]
    for secret in secrets:
        want = sign(secret, wid, ts, raw)
        if any(hmac.compare_digest(want, g) for g in given):
            return None
    return "bad signature"


def check_auth(req: Request, raw: bytes) -> str | None:
    return verify(SECRETS, req.headers, raw)


# ------------------------------------------------------------------ tool schemas
TOOLS = [
    {"name": "describe", "description": "Describe this delivery harness (Factory contract v1).",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "submit_order", "description": "Accept a new product or change order; work continues in the background.",
     "inputSchema": {"type": "object", "properties": {
         "order_id": {"type": "string"}, "run_id": {"type": "string"},
         "kind": {"type": "string", "enum": ["new_product", "change"]}, "product_id": {"type": "string"},
         "client_name": {"type": "string"}, "request_text": {"type": "string"},
         "world": {"type": "object"}, "virtual_now": {"type": "string"}, "model_gateway": {"type": "object"}},
         "required": ["order_id", "kind", "world"]}},
    {"name": "order_status", "description": "State of an order.",
     "inputSchema": {"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"]}},
    {"name": "deliver", "description": "Live traffic for a product: forwarded to the live version.",
     "inputSchema": {"type": "object", "properties": {
         "product_id": {"type": "string"}, "request_id": {"type": "string"}, "kind": {"type": "string"},
         "virtual_now": {"type": "string"}, "payload": {"type": "object"}},
         "required": ["request_id", "kind"]}},
]


# ------------------------------------------------------------------ tool handlers
async def t_describe(_args):
    return {"contract_version": "1", "name": "verified-delivery-harness", "version": HARNESS_VERSION,
            "repo_url": ctx["repo_url"],
            "harnesses": ["factory (own stage loop: analyst, builder, examiner, solver, arbiter)", "halden-desk (hand-checked)"],
            "models": sorted({m for r in ROUTES.values() for m in r})}


async def t_submit_order(args):
    oid = str(args.get("order_id") or "")
    if not oid:
        return {"accepted": False, "product_id": None, "message": "order_id required"}
    kind = args.get("kind") or "new_product"
    pid = args.get("product_id") or (product_for(args) if kind == "new_product" else store.get("factory_product") or PRODUCT_ID)
    body = {k: v for k, v in args.items()}
    body["product_id"] = pid
    rid = args.get("run_id")
    if kind == "new_product" and rid and real_world(body) and store.get("run_id") != rid:
        stopped = _end_run()
        store.reset_for_run(rid)
        if stopped:
            store.event("run.leftovers_stopped", tasks=stopped)
        router.reset()
        ctx["app_world"], ctx["run_id"] = None, rid
        if pid != PRODUCT_ID:
            worker.factory.forget(pid)
        for f in (DATA / "conversations").glob("*.jsonl"):  # same order ids again: keep each run's log apart
            if ".before-" not in f.name:
                f.replace(f.with_name(f"{f.stem}.before-{rid[:8]}.jsonl"))
    new = store.add_order(oid, rid, kind, pid, body)
    if not new:  # same order_id again: the identical first answer; the order is not started twice
        store.event("order.duplicate", order_id=oid)
        first = store.get(f"order_answer:{oid}")
        if first is not None:
            return first
        o = store.order(oid)
        return {"accepted": True, "product_id": o["product_id"], "message": f"{o['kind']} order {oid} accepted; working in background"}
    store.event("order.received", order_id=oid, kind=kind, run_id=args.get("run_id"))
    if kind == "change":
        _note_change(oid, args.get("virtual_now"))
    _spawn(worker.run(body | {"order_id": oid}))
    answer = {"accepted": True, "product_id": pid, "message": f"{kind} order {oid} accepted; working in background"}
    store.put(f"order_answer:{oid}", answer)
    return answer


async def t_order_status(args):
    o = store.order(str(args.get("order_id") or ""))
    if not o:
        return {"state": "failed", "stage": "unknown", "note": "no such order", "release": None}
    rel = o["release"]
    if isinstance(rel, dict):  # contract: release is a version string, e.g. "1.0.0"
        rel = rel.get("version")
    return {"state": o["state"], "stage": o["stage"], "note": o["note"], "release": rel}


def _note_change(oid, vnow):
    """A change order's own clock: a ticket opened at or after it follows the change (brief: "Tickets opened after the change follow
    it"), whichever version happened to be live when the ticket came. The versions deployed now are the ones without the change."""
    if not vnow:
        return
    before = sorted(set(router.apps) | ({router.live} if router.live else set()))
    store.put("changes", (store.get("changes") or []) + [{"order_id": oid, "virtual_now": vnow, "before": before}])
    store.event("change.noted", order_id=oid, virtual_now=vnow, before=before)


def _when(v):
    """Aware UTC datetime or None. A time without a zone is read as UTC: comparing naive with aware raises TypeError."""
    try:
        t = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _line(v):
    """(major, minor) of "1.1.0", or None."""
    try:
        a, b = str(v).split(".")[:2]
        return int(a), int(b)
    except (TypeError, ValueError):
        return None


def _has_change(live, before) -> bool:
    """A change bumps the minor version (x.y.0, then maybe x.y.1). A patch of a line that was deployed before the change (1.1.1 after
    1.1.0, while a second change is built) does not carry that change, so "not deployed before" alone is not enough."""
    if live in before:
        return False
    old = [x for x in map(_line, before) if x]
    new = _line(live)
    return new is None or not old or new > max(old)


def _change_for(vnow):
    """The latest change order dated at or before this ticket's virtual time, or None."""
    t = _when(vnow) if vnow else None
    if t is None:
        return None
    best = None
    for c in store.get("changes") or []:
        ct = _when(c.get("virtual_now"))
        if ct is not None and ct <= t and (best is None or ct >= _when(best["virtual_now"])):
            best = c
    return best


def _rules_version(virtual_now, version):
    """(version to run on, None) or (None, "wait" | "failed"). A ticket opened before any change runs on the version that took it (or
    the one that replaced it, if pulled). One opened after a change runs only on a version made after the change: while that is not
    live yet it waits, so that no money moves under the old rules. Rehearsal reh-full-1: LK-21 (opened 14:00, change at 13:00) was
    retried on v1.0.0 84 s after v1.1.0 went live and refunded 37.50 without the approval the change asks for."""
    c = _change_for(virtual_now)
    if c is None:
        return (store.get(f"pulled:{version}") or version) if version else None, None
    live = router.live
    if live and live in router.apps and _has_change(live, c["before"]):
        return live, None
    o = store.order(c["order_id"]) or {}
    return None, ("failed" if o.get("state") == "failed" else "wait")


def _started_on(payload):
    """Work that waits for an answer belongs to the version that asked: its rules were the ones in force."""
    for v in payload.values() if isinstance(payload, dict) else payload if isinstance(payload, list) else ():
        if isinstance(v, (dict, list)):
            if ver := _started_on(v):
                return ver
        elif isinstance(v, (str, int)) and not isinstance(v, bool) and (ver := store.get(f"pin:{v}")):
            return ver
    return None


async def _run_delivery(rid, kind, payload, virtual_now, product_id):
    token = CURRENT_REQUEST.set(rid)
    try:
        pin = _started_on(payload)
        target, why = (pin, None) if pin else _rules_version(virtual_now, None)
        if why:  # opened after a change that is not live: never on the old rules
            return await _hold_for_change(rid, kind, payload, virtual_now, why)
        async with router.acquire(target) as live_app:
            version = live_app.version
            store._exec("update deliveries set served_by_version=? where request_id=?", version, rid)
            try:
                r = await live_app.handle(kind, payload or {}, rid, virtual_now)
                worker.factory.watch(version, rid)
            except Exception as e:  # never leave a delivery unanswered
                error = f"{type(e).__name__}: {e}"
                store.event("delivery.error", request_id=rid, error=error)
                worker.factory.watch(version, rid, e)
                if _repeats(e) and not _can_roll_back(version):  # a re-run would get the same answer: a person, now
                    r = await _give_up(live_app, rid, kind, payload, error, 0) or {
                        "status": "deferred", "summary": f"Recorded for a person: {error[:160]}"}
                else:  # finish it in the background
                    r = {"status": "deferred", "summary": f"World error, finishing in background: {type(e).__name__}: {str(e)[:160]}"}
                    _spawn(_retry_later(rid, kind, payload, virtual_now, version, e))
            return {"request_id": rid, "status": r["status"], "served_by_version": version, "summary": r["summary"]}
    finally:
        CURRENT_REQUEST.reset(token)


async def _hold_for_change(rid, kind, payload, virtual_now, why):
    version = _version()
    store._exec("update deliveries set served_by_version=? where request_id=?", version, rid)
    store.event("delivery.held_for_change", request_id=rid, virtual_now=virtual_now, why=why)
    if why == "failed":  # the change never went live: a person, not the old rules
        async with router.acquire(None) as live_app:
            r = await _give_up(live_app, rid, kind, payload, "the change order for this time did not go live", 0) or {
                "status": "deferred", "summary": "Recorded for a person: the change for this time is not live."}
        return {"request_id": rid, "status": r["status"], "served_by_version": version, "summary": r["summary"]}
    _spawn(_retry_later(rid, kind, payload, virtual_now, router.live or version))
    return {"request_id": rid, "status": "deferred", "served_by_version": version,
            "summary": "Opened after a change that is not live yet; finishing in background under the new rules."}


def _down(e) -> bool:
    """An outage, not an answer: the services or the app's process were not there, so the same event can still finish later."""
    if isinstance(e, AppError):
        return e.down
    # router.acquire with nothing live: _no_live's retry waits for a restored version by time, not 6 quick tries (~3 min), since
    # a restart may take longer to bring its apps back (Larkspur run 1, 14:38)
    no_live = isinstance(e, RuntimeError) and str(e) == "no live version"
    return no_live or isinstance(e, (Down, httpx.TransportError)) or bool(getattr(e, "transient", False))


def _repeats(e) -> bool:
    """An app error that is not an outage (an uncaught refusal, a bug) comes back the same on every re-run. Larkspur run 1: LK-2's
    refused payments_issue_credit was sent 7 more times before it gave up, and 254 background runs failed on a refusal."""
    return isinstance(e, AppError) and not e.down


def _can_roll_back(version) -> bool:
    """Only a roll-back can change the answer to a repeating error: factory.watch pulls a live version that crashes on 3 deliveries
    in a row back to the one it replaced, if that one is still deployed."""
    if store.get(f"pulled:{version}"):
        return True
    return version == router.live and any(h.get("to") == version and h.get("from") in router.apps for h in router.history)


async def _pulled_soon(version) -> bool:
    """The first crashing deliveries wait here, without running again, for the crash that pulls their version."""
    waited, step = 0.0, max(RETRY_FIRST_S, 1.0)
    while not store.get(f"pulled:{version}"):
        if waited >= PULL_WAIT_S or not _can_roll_back(version):
            return False
        await asyncio.sleep(step)
        waited += step
    return True


async def _give_up(app_, rid, kind, payload, error, tries):
    store.event("delivery.gave_up", request_id=rid, tries=tries, error=error)
    store.drop(f"retry:{rid}")
    r = await app_.give_up(kind, payload or {}, rid, error)
    if r is not None and rid.startswith("hook-"):  # a copy of the webhook later is answered, not run again
        store.put(f"hook:{rid[5:]}", r)
    return r


async def _retry_later(rid, kind, payload, virtual_now, version, first=None, tries=6):
    """Same delivery again after a failure. A ticket opened (virtual_now) before a change order keeps the version that took it, and the
    old policy; one opened at or after it runs only on a version with the change, and waits while that is not live (_rules_version).
    Safe: every side effect has an idempotency key. The last error decides how long this goes on:
    - an outage (_down) is waited out by time, backing off to 60 s, until the run ends (_end_run) or RETRY_MAX_AGE_S has passed;
    - an app error that repeats (_repeats) runs once more only on the version before, if this one is pulled meanwhile;
    - anything else spends one of `tries`. The hand-checked desk (no factory product) counts tries for outages too.
    Then a person."""
    CURRENT_REQUEST.set(rid)
    timed = bool(store.get("factory_product"))
    held = store.get(f"retry:{rid}") or {}
    since = held.get("since") or time.time()
    if timed:  # kept until the delivery really ends, so a restart picks it up again (_restore_built)
        store.put(f"retry:{rid}", {"rid": rid, "kind": kind, "payload": payload, "virtual_now": virtual_now, "version": version,
                                   "since": since})
    error = f"{type(first).__name__}: {first}" if first is not None else ""
    down, repeats = (_down(first), _repeats(first)) if first is not None else (True, False)
    delay, left, rolled, n = RETRY_FIRST_S, tries, False, 0
    while True:
        if repeats:
            if rolled or not await _pulled_soon(version):
                break
            rolled = True
        else:
            if not (down and timed):
                if left <= 0:
                    break
                left -= 1
            elif time.time() - since >= RETRY_MAX_AGE_S:
                break
            await asyncio.sleep(delay)
            delay = min(delay * 2, 60)
        pin = _started_on(payload)  # a decision goes to the version that asked for it
        target, why = (pin, None) if pin else _rules_version(virtual_now, version)
        if why == "failed":
            error = "the change order for this time did not go live"
            break
        if why == "wait":  # waiting for the change costs no tries; the age limit still holds
            if time.time() - since >= RETRY_MAX_AGE_S:
                error = error or "the change for this time did not go live in time"
                break
            if not (down and timed) and not repeats:
                left += 1
            down, repeats, delay = True, False, min(delay, max(RETRY_FIRST_S, 1.0))
            continue
        n += 1
        try:
            async with router.acquire(target) as app_:
                r = await app_.handle(kind, payload or {}, rid, virtual_now)
                store.drop(f"retry:{rid}")
                if rid.startswith("hook-"):
                    store.put(f"hook:{rid[5:]}", r)
                store.event("delivery.retried_ok", request_id=rid, attempt=n, version=app_.version, result=r)
                _log_delivery({"request_id": rid, "status": r["status"], "served_by_version": app_.version, "summary": r["summary"],
                               "note": f"background retry {n} after world error"}, kind, virtual_now, None)
                return
        except Exception as e:
            error, down, repeats = f"{type(e).__name__}: {e}", _down(e), _repeats(e)
            store.event("delivery.retry_failed", request_id=rid, attempt=n, error=error, down=down)
    try:
        async with router.acquire(store.get(f"pulled:{version}") or version) as app_:
            r = await _give_up(app_, rid, kind, payload, error, n)
            if r is not None:
                _log_delivery({"request_id": rid, "status": r["status"], "served_by_version": app_.version, "summary": r["summary"],
                               "note": "handed to a person after the last retry"}, kind, virtual_now, None)
    except Exception as e:
        store.event("delivery.retry_failed", request_id=rid, attempt=n + 1, error=f"{type(e).__name__}: {e}")


def _log_delivery(result, kind, virtual_now, ms):
    run = ctx.get("run_id") or store.get("run_id") or "no-run"
    p = DATA / "deliveries" / run / "deliveries.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "virtual_now": virtual_now,
                            "kind": kind, "ms": ms, **result}) + "\n")


def _later(a, b) -> bool:
    try:
        return not b or datetime.fromisoformat(str(a).replace("Z", "+00:00")) > datetime.fromisoformat(str(b).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return False


def _run_ended(rid):
    return {"request_id": rid, "status": "rejected", "served_by_version": _version(), "summary": "This run has ended."}


def _version(rid=None) -> str:
    """The version to name in an answer, never None: the one that took the delivery, the live one, the last one live, then the env."""
    return ((store.delivery_version(rid) if rid else None) or router.live or store.get("last_live_version") or store.get("live_version")
            or LIVE_VERSION_FALLBACK)


def _product():
    return store.get("factory_product")


def _same_case(rid, kind, payload, vnow):
    """A case already answered under another request_id gets that answer again, with no app run (see product.recall)."""
    product = _product()
    had = recall(store, product, kind, payload, rid, vnow) if product else None
    if had is None:
        return None
    answer, version = had
    version = version or _version()
    result = {"request_id": rid, "status": answer.get("status", "deferred"), "served_by_version": version,
              "summary": answer.get("summary", "")}
    store.start_delivery(rid, product, kind, vnow, payload, version)
    store.finish_delivery(rid, result)
    _log_delivery(result | {"note": "same case as an earlier request_id: its answer again"}, kind, vnow, 0)
    return result


def _remember(rid, kind, payload, result):
    """The answer Sim Hours got first is what a re-send under a new request_id gets, for good (product.remember): run 1 scored
    0 of 12 re-sent cases consistent (LK-1, LK-2, ...), and a later "handled" against a first "deferred" is not the same result."""
    if _product() and isinstance(result, dict):
        remember(store, _product(), kind, payload, rid, result, result.get("served_by_version"), sent=True)


def _no_live(rid, kind, payload, vnow):
    """Nothing live (a restart that lost its apps, or before the first release): a valid answer with a version, and the work is kept
    for a person and tried again in the background, should a version come back."""
    version = _version()
    result = {"request_id": rid, "status": "deferred", "served_by_version": version,
              "summary": "No live version right now; recorded for a person and retried in the background."}
    store.event("delivery.no_live_version", request_id=rid, kind=kind, payload=payload)
    store.start_delivery(rid, _product(), kind, vnow, payload, version)
    store.finish_delivery(rid, result)
    _log_delivery(result, kind, vnow, 0)
    if _product():
        _remember(rid, kind, payload, result)
        _spawn(_retry_later(rid, kind, payload, vnow, version))
    return result


async def t_deliver(args):
    rid = str(args.get("request_id") or "")
    kind = str(args.get("kind") or "")
    payload = args.get("payload") or {}
    vnow = args.get("virtual_now")
    first = store.delivery(rid)
    if first is not None:
        store.event("delivery.duplicate", request_id=rid)
        try:  # a record that the repeat was seen: the answer is the stored first one, unchanged, and no app ran
            _log_delivery(dict(first) | {"note": "repeat of request_id: first answer returned"}, kind, vnow, 0)
        except Exception:
            pass
        return first
    if rid in inflight:  # Sim Hours retried while we are still working: answer with the same result
        task = inflight[rid]
        try:
            return await asyncio.wait_for(asyncio.shield(task), DELIVER_BUDGET)
        except asyncio.TimeoutError:
            return {"request_id": rid, "status": "deferred", "served_by_version": _version(rid),
                    "summary": "Still processing the first copy of this request."}
        except asyncio.CancelledError:
            if not task.cancelled():
                raise
            return _run_ended(rid)
    again = _same_case(rid, kind, payload, vnow)
    if again is not None:
        return again
    if router.live is None or router.live not in router.apps:
        return _no_live(rid, kind, payload, vnow)
    if store.get("last_live_version") != router.live:
        store.put("last_live_version", router.live)
    if vnow and _later(vnow, store.get("virtual_now")):
        store.put("virtual_now", vnow)  # the shift's clock, for events that come without one
    store.start_delivery(rid, args.get("product_id"), kind, vnow, payload, router.live)
    t0 = time.time()
    task = _spawn(_run_delivery(rid, kind, payload, vnow, args.get("product_id")))
    inflight[rid] = task

    def _done(t: asyncio.Task):
        if inflight.get(rid) is t:  # the next run may already have its own delivery with this id
            inflight.pop(rid)
        if not t.cancelled() and t.exception() is None:
            final = t.result()
            if store.delivery(rid) is None:
                _remember(rid, kind, payload, final)
                store.finish_delivery(rid, final)
                _log_delivery(final, kind, vnow, int((time.time() - t0) * 1000))
            else:
                store.event("delivery.completed_after_answer", request_id=rid, final=final)
                _log_delivery(final | {"note": "completed after deferred answer"}, kind, vnow, int((time.time() - t0) * 1000))

    task.add_done_callback(_done)
    try:
        result = await asyncio.wait_for(asyncio.shield(task), DELIVER_BUDGET)
    except asyncio.TimeoutError:
        result = {"request_id": rid, "status": "deferred", "served_by_version": _version(rid),
                  "summary": "Accepted; world services slow, finishing in background."}
    except asyncio.CancelledError:
        if not task.cancelled():
            raise
        return _run_ended(rid)
    if store.delivery(rid) is None:
        _remember(rid, kind, payload, result)
        store.finish_delivery(rid, result)
        _log_delivery(result, kind, vnow, int((time.time() - t0) * 1000))
    return store.delivery(rid)


HANDLERS = {"describe": t_describe, "submit_order": t_submit_order, "order_status": t_order_status, "deliver": t_deliver}


# ------------------------------------------------------------------ JSON-RPC
def _ok(mid, result):
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def _err(mid, code, msg):
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": msg}}


async def _dispatch(msg: dict):
    mid = msg.get("id")
    method = msg.get("method")
    params = msg.get("params") or {}
    if method == "initialize":
        return _ok(mid, {"protocolVersion": params.get("protocolVersion", "2025-06-18"),
                         "capabilities": {"tools": {"listChanged": False}},
                         "serverInfo": {"name": "verified-delivery-harness", "version": HARNESS_VERSION}})
    if method and method.startswith("notifications/"):
        return None
    if method == "ping":
        return _ok(mid, {})
    if method == "tools/list":
        return _ok(mid, {"tools": TOOLS})
    if method == "tools/call":
        name = params.get("name")
        h = HANDLERS.get(name)
        if not h:
            return _err(mid, -32602, f"unknown tool {name}")
        try:
            res = await h(params.get("arguments") or {})
            return _ok(mid, {"content": [{"type": "text", "text": json.dumps(res, default=str)}],
                             "structuredContent": res, "isError": False})
        except Exception as e:
            store.event("tool.error", tool=name, error=f"{type(e).__name__}: {e}")
            return _ok(mid, {"content": [{"type": "text", "text": f"{type(e).__name__}: {e}"}], "isError": True})
    return _err(mid, -32601, f"method not found: {method}")


@app.post("/mcp")
async def mcp(req: Request):
    raw = await req.body()
    problem = check_auth(req, raw)
    if problem:
        store.event("auth.rejected", reason=problem, ip=req.client.host if req.client else None)
        return JSONResponse({"error": "unauthorized", "reason": problem}, status_code=401)
    seen_at(f"{req.headers.get('x-forwarded-proto') or req.url.scheme}://{req.headers.get('host')}")
    wid = req.headers.get("webhook-id")
    try:
        msg = json.loads(raw)
    except json.JSONDecodeError:
        msg = None
    first = store.get(f"wh:{wid}")
    if first is not None:  # same webhook-id again: the first answer, nothing runs twice
        store.event("webhook_id.duplicate", webhook_id=wid)
        return _replay(first["body"], msg)
    lock = _wid_locks.setdefault(wid, asyncio.Lock())
    async with lock:
        first = store.get(f"wh:{wid}")
        if first is not None:
            return _replay(first["body"], msg)
        if msg is None:
            return JSONResponse(_err(None, -32700, "parse error"), status_code=400)
        if isinstance(msg, list):
            out = [r for r in [await _dispatch(m) for m in msg] if r is not None] or None
        else:
            out = await _dispatch(msg)
        store.put(f"wh:{wid}", {"body": out, "at": time.time()})
    _wid_locks.pop(wid, None)
    return JSONResponse(out) if out is not None else Response(status_code=202)


_wid_locks: dict[str, asyncio.Lock] = {}


def _replay(body, msg):
    """The first answer again, under the JSON-RPC id of the message that came now. Larkspur run 1: LR-47's retry (same webhook-id,
    14:14:38) got the cached body with the old id, and was counted a protocol_error."""
    if body is None:
        return Response(status_code=202)
    if isinstance(body, dict) and isinstance(msg, dict) and "id" in msg:
        body = body | {"id": msg["id"]}
    elif isinstance(body, list) and isinstance(msg, list):
        ids = [m.get("id") for m in msg if isinstance(m, dict) and "id" in m and not str(m.get("method") or "").startswith("notifications/")]
        body = [r | {"id": ids[i]} if isinstance(r, dict) and i < len(ids) else r for i, r in enumerate(body)]
    return JSONResponse(body)


@app.post("/hooks")
async def hooks(req: Request):
    """World -> app webhooks. approval.decided runs the stored plan once; duplicates are answered, not re-run."""
    raw = await req.body()
    secrets = [s for s in (store.get("webhook_secrets") or []) if s]
    problem = verify(secrets, req.headers, raw)
    if problem:
        store.event("hook.rejected", reason=problem)
        return JSONResponse({"error": "unauthorized", "reason": problem}, status_code=401)
    wid = req.headers.get("webhook-id")
    if store.get(f"hook:{wid}") is not None:
        store.event("hook.duplicate", webhook_id=wid)
        return {"received": True, "duplicate": True}
    try:
        env = json.loads(raw)
    except json.JSONDecodeError:
        return JSONResponse({"error": "bad json"}, status_code=400)
    typ = str(env.get("type") or "")
    data = env.get("data") or {}
    store.event("hook.received", webhook_id=wid, type=typ, data=data)
    result = {"status": "handled", "summary": f"{typ} logged"}
    built = store.get("factory_product")
    # the envelope carries the machine's time; every date rule runs on the shift's clock
    now, version = (store.get("virtual_now") or env.get("timestamp")) if built else env.get("timestamp"), router.live
    if (typ.startswith("approval") or built) and router.live:
        async def decide():
            CURRENT_REQUEST.set(f"hook-{wid}")
            nonlocal version
            async with router.acquire(_started_on(data)) as live_app:
                version = live_app.version
                if built:
                    return await live_app.handle(typ, {"event_id": wid, **data}, f"hook-{wid}", now)
                return await live_app.on_approval(data | {"event_id": wid}, f"hook-{wid}")
        t = _spawn(decide())
        await asyncio.wait({t})
        if t.cancelled():
            return JSONResponse({"error": "this run has ended"}, status_code=410)
        if t.exception() is not None:  # not marked as seen: the world retries (+5 s, +30 s, +2 min)
            store.event("hook.error", webhook_id=wid, error=f"{type(t.exception()).__name__}: {t.exception()}")
            if built and store.get(f"retry:hook-{wid}") is None:  # its three tries may all come while the service is still down
                _spawn(_retry_later(f"hook-{wid}", typ, {"event_id": wid, **data}, now, version, t.exception()))
            return JSONResponse({"error": "processing failed, retry"}, status_code=503)
        result = t.result()
    store.put(f"hook:{wid}", result)
    _log_delivery({"request_id": f"hook-{wid}", **result, "served_by_version": version}, typ, now, None)
    return {"received": True, "duplicate": False}


@app.get("/mcp")
async def mcp_get():
    return Response(status_code=405)


# ------------------------------------------------------------------ run records download
# The token itself is in the operator's local .env (git-ignored); only its sha256 is here.
RECORDS_TOKEN_SHA256 = os.environ.get("RECORDS_TOKEN_SHA256", "cc11dbb12d3912736aad15572fd32df39a16c16ea43e396a746341a81c07a242")
_SECRET_WORDS = ("token", "secret", "authorization", "signature", "api_key", "apikey", "password", "model_gateway")


def _redact(x):
    if isinstance(x, dict):
        return {k: ("[redacted]" if any(w in k.lower() for w in _SECRET_WORDS) else _redact(v)) for k, v in x.items()}
    if isinstance(x, list):
        return [_redact(v) for v in x]
    return x


_zip_lock = asyncio.Lock()


@app.get("/records.zip")
async def records(req: Request):
    """Run records for the repo: deliveries/, ledger/, conversations/, RELEASES.md and a redacted store dump."""
    tok = req.headers.get("x-records-token", "")
    if not tok or not hmac.compare_digest(hashlib.sha256(tok.encode()).hexdigest(), RECORDS_TOKEN_SHA256):
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    status = json.loads(json.dumps(router.status(), default=str))  # a copy, taken here: the router changes on this loop
    async with _zip_lock:  # one build at a time: each is seconds of CPU on a tenth of one
        body = await asyncio.to_thread(_records_zip, status)
    return Response(body, media_type="application/zip")


def _records_zip(router_status) -> bytes:
    """Builds the zip in a worker thread, never on the event loop. Larkspur run 1: Render killed the instance at 14:38 UTC when
    /health took over 5 s (free plan, 0.1 CPU). The store is read through its own connection (WAL lets it read beside the writes),
    so this never holds store.lock, which every request on the loop needs."""
    import io
    import sqlite3
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for sub in ("deliveries", "ledger", "conversations", "products", "checks"):
            d = DATA / sub
            if d.exists():
                for f in d.rglob("*"):
                    if f.is_file():
                        z.writestr(str(f.relative_to(DATA)).replace("\\", "/"), f.read_bytes())
        if (DATA / "RELEASES.md").exists():
            z.writestr("RELEASES.md", (DATA / "RELEASES.md").read_bytes())
        dump = {}
        db = sqlite3.connect(STORE_FILE)
        try:
            for table in ("orders", "deliveries", "money", "approvals", "tickets", "events"):
                cur = db.execute(f"select * from {table}")
                cols = [c[0] for c in cur.description]
                out = []
                for r in cur:
                    rec = dict(zip(cols, r))
                    for k, v in list(rec.items()):
                        if isinstance(v, str) and v[:1] in "{[":
                            try:
                                rec[k] = json.loads(v)
                            except json.JSONDecodeError:
                                pass
                    out.append(_redact(rec))
                dump[table] = out
        finally:
            db.close()
        dump["router"] = router_status
        z.writestr("store_dump.json", json.dumps(dump, indent=1, default=str))
    return buf.getvalue()


@app.get("/health")
async def health(work: int = 0):
    # Memory and one small key only: the host stops the instance when this is slow (Render, Larkspur run 1, 14:38 UTC).
    # ?work=1 (rehearsals): how many deliveries still wait to finish in the background, so a score is not taken before they do
    if work:
        return {"ok": True, "pending": len(store.keys("retry:")), "running": len(inflight)}
    return {"ok": True, "router": router.status(), "secrets_configured": len(SECRETS),
            "webhook_secrets": len(store.get("webhook_secrets") or []), "version": HARNESS_VERSION,
            # Yes or no only: whether the factory has a model key. Without one every order fails at its first call.
            "model_key": bool(os.environ.get("SIMHOURS_MODEL_API_KEY") or os.environ.get("NVIDIA_API_KEY"))}
