"""Front door: MCP server (Streamable HTTP, JSON-RPC on POST /mcp) for Factory contract v1.

Every request: Authorization: Bearer <registration secret> and
X-SimHours-Signature: t=<unix s>,v1=<hex HMAC-SHA256(secret, "<t>.<raw body>")>.

Tools: describe, submit_order, order_status, deliver.
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import json
import os
import time
from pathlib import Path

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from products.halden_trail.app import DeskApp
from products.halden_trail.policy import POLICIES

from .orders import DATA, PRODUCT_ID, OrderWorker
from .router import Router
from .store import Store
from .world import CURRENT_REQUEST, World

ROOT = Path(__file__).resolve().parent.parent
HARNESS_VERSION = "0.2.0"


def load_env():
    p = ROOT / ".env"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


load_env()
SECRETS = [s for s in os.environ.get("SIMHOURS_SECRETS", os.environ.get("SIMHOURS_SECRET", "")).split(",") if s]
SKEW = int(os.environ.get("SIG_SKEW_SECONDS", "300"))
DELIVER_BUDGET = float(os.environ.get("DELIVER_BUDGET_SECONDS", "50"))  # brief: default scenario deadline 60 s

store = Store(os.environ.get("STORE_PATH", str(ROOT / "state" / "harness.db")))
router = Router(store)
_DEFAULT_REPO = (f"https://github.com/{os.environ['RENDER_GIT_REPO_SLUG']}" if os.environ.get("RENDER_GIT_REPO_SLUG")
                 else "https://github.com/")
ctx: dict = {"repo_url": os.environ.get("REPO_URL") or _DEFAULT_REPO, "app_world": None,
             "run_id": store.get("run_id")}
worker = OrderWorker(store, router, ctx)
inflight: dict[str, asyncio.Task] = {}
bg: set[asyncio.Task] = set()

app = FastAPI()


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


# ------------------------------------------------------------------ auth
def check_auth(req: Request, raw: bytes) -> str | None:
    if not SECRETS:
        return "server has no registration secret configured"
    auth = req.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        return "missing bearer token"
    tok = auth[7:].strip()
    secret = next((s for s in SECRETS if hmac.compare_digest(s.encode(), tok.encode())), None)
    if not secret:
        return "bad bearer token"
    sig = req.headers.get("x-simhours-signature", "")
    parts = dict(p.split("=", 1) for p in sig.split(",") if "=" in p)
    t, v1 = parts.get("t"), parts.get("v1")
    if not t or not v1:
        return "missing signature"
    try:
        if abs(time.time() - int(t)) > SKEW:
            return "signature timestamp outside window"
    except ValueError:
        return "bad signature timestamp"
    want = hmac.new(secret.encode(), f"{t}.".encode() + raw, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(want, v1.strip().lower()):
        return "bad signature"
    return None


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
            "harnesses": ["deterministic-desk (plain-code policy engine; no coding agent in the interim)"],
            "models": ["none in the money path"]}


async def t_submit_order(args):
    oid = str(args.get("order_id") or "")
    if not oid:
        return {"accepted": False, "product_id": None, "message": "order_id required"}
    kind = args.get("kind") or "new_product"
    pid = args.get("product_id") or PRODUCT_ID
    body = {k: v for k, v in args.items()}
    body["product_id"] = pid
    new = store.add_order(oid, args.get("run_id"), kind, pid, body)
    if not new:
        o = store.order(oid)
        return {"accepted": True, "product_id": o["product_id"], "message": f"order {oid} already received ({o['state']}); not repeated"}
    store.event("order.received", order_id=oid, kind=kind, run_id=args.get("run_id"))
    task = asyncio.create_task(worker.run(body | {"order_id": oid}))
    bg.add(task)
    task.add_done_callback(bg.discard)
    return {"accepted": True, "product_id": pid, "message": f"{kind} order {oid} accepted; working in background"}


async def t_order_status(args):
    o = store.order(str(args.get("order_id") or ""))
    if not o:
        return {"state": "failed", "stage": "unknown", "note": "no such order", "release": None}
    return {"state": o["state"], "stage": o["stage"], "note": o["note"], "release": o["release"]}


async def _run_delivery(rid, kind, payload, virtual_now, product_id):
    token = CURRENT_REQUEST.set(rid)
    try:
        async with router.acquire() as live_app:
            version = live_app.version
            store._exec("update deliveries set served_by_version=? where request_id=?", version, rid)
            try:
                r = await live_app.handle(kind, payload or {}, rid, virtual_now)
            except Exception as e:  # never leave a delivery unanswered; finish it in the background
                store.event("delivery.error", request_id=rid, error=f"{type(e).__name__}: {e}")
                r = {"status": "deferred", "summary": f"World error, finishing in background: {type(e).__name__}: {str(e)[:160]}"}
                t = asyncio.create_task(_retry_later(rid, kind, payload, virtual_now))
                bg.add(t)
                t.add_done_callback(bg.discard)
            return {"request_id": rid, "status": r["status"], "served_by_version": version, "summary": r["summary"]}
    finally:
        CURRENT_REQUEST.reset(token)


async def _retry_later(rid, kind, payload, virtual_now, tries=6):
    """Same delivery again after a world failure. Safe: every side effect has an idempotency key."""
    delay = 5.0
    for i in range(tries):
        await asyncio.sleep(delay)
        token = CURRENT_REQUEST.set(rid)
        try:
            async with router.acquire() as live_app:
                r = await live_app.handle(kind, payload or {}, rid, virtual_now)
                store.event("delivery.retried_ok", request_id=rid, attempt=i + 1, version=live_app.version, result=r)
                _log_delivery({"request_id": rid, "status": r["status"], "served_by_version": live_app.version,
                               "summary": r["summary"], "note": f"background retry {i + 1} after world error"},
                              kind, virtual_now, None)
                return
        except Exception as e:
            store.event("delivery.retry_failed", request_id=rid, attempt=i + 1, error=f"{type(e).__name__}: {e}")
        finally:
            CURRENT_REQUEST.reset(token)
        delay = min(delay * 2, 60)


def _log_delivery(result, kind, virtual_now, ms):
    run = ctx.get("run_id") or store.get("run_id") or "no-run"
    p = DATA / "deliveries" / run / "deliveries.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "virtual_now": virtual_now,
                            "kind": kind, "ms": ms, **result}) + "\n")


async def t_deliver(args):
    rid = str(args.get("request_id") or "")
    kind = str(args.get("kind") or "")
    payload = args.get("payload") or {}
    vnow = args.get("virtual_now")
    first = store.delivery(rid)
    if first is not None:
        store.event("delivery.duplicate", request_id=rid)
        return first
    if rid in inflight:  # Sim Hours retried while we are still working: answer with the same result
        try:
            return await asyncio.wait_for(asyncio.shield(inflight[rid]), DELIVER_BUDGET)
        except asyncio.TimeoutError:
            return {"request_id": rid, "status": "deferred", "served_by_version": router.live,
                    "summary": "Still processing the first copy of this request."}
    if router.live is None:
        return {"request_id": rid, "status": "rejected", "served_by_version": None, "summary": "No live version yet."}
    store.start_delivery(rid, args.get("product_id"), kind, vnow, payload, router.live)
    t0 = time.time()
    task = asyncio.create_task(_run_delivery(rid, kind, payload, vnow, args.get("product_id")))
    inflight[rid] = task

    def _done(t: asyncio.Task):
        inflight.pop(rid, None)
        if not t.cancelled() and t.exception() is None:
            final = t.result()
            if store.delivery(rid) is None:
                store.finish_delivery(rid, final)
                _log_delivery(final, kind, vnow, int((time.time() - t0) * 1000))
            else:
                store.event("delivery.completed_after_answer", request_id=rid, final=final)
                _log_delivery(final | {"note": "completed after deferred answer"}, kind, vnow, int((time.time() - t0) * 1000))

    task.add_done_callback(_done)
    try:
        result = await asyncio.wait_for(asyncio.shield(task), DELIVER_BUDGET)
    except asyncio.TimeoutError:
        result = {"request_id": rid, "status": "deferred", "served_by_version": router.live,
                  "summary": "Accepted; world services slow, finishing in background."}
    if store.delivery(rid) is None:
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
    try:
        msg = json.loads(raw)
    except json.JSONDecodeError:
        return JSONResponse(_err(None, -32700, "parse error"), status_code=400)
    if isinstance(msg, list):
        out = [r for r in [await _dispatch(m) for m in msg] if r is not None]
        return JSONResponse(out) if out else Response(status_code=202)
    r = await _dispatch(msg)
    if r is None:
        return Response(status_code=202)
    return JSONResponse(r)


@app.get("/mcp")
async def mcp_get():
    return Response(status_code=405)


@app.get("/health")
async def health():
    return {"ok": True, "router": router.status(), "secrets_configured": len(SECRETS)}
