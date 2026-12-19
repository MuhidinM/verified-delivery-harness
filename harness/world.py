"""Client for the Sim Hours world MCP server (Streamable HTTP, JSON-RPC).

- Tool names are read from tools/list at order time, never hard-coded: `resolve()`
  maps a role ("ask", "brief", "mark_build_complete", "helpdesk_get_ticket", ...) to the
  name the world actually offers.
- Arguments are fitted to each tool's input schema (`fit()`), so `order_id` vs
  `order_number`, `amount` vs `amount_cents` etc. are handled from the schema.
- 503 / "unavailable" is retried with backoff (help-desk outage); every call is logged.
- At most WORLD_PARALLEL requests are in flight per World; live traffic of a built app also has a breaker (see Breaker).
"""
from __future__ import annotations

import asyncio
import collections
import contextlib
import contextvars
import itertools
import json
import re
import os
import time
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx

CURRENT_REQUEST = contextvars.ContextVar("current_request", default=None)

# Larkspur run 1: every call retried on its own, with no cap; up to 76 calls were in flight to a world that answered none.
WORLD_PARALLEL = int(os.environ.get("WORLD_PARALLEL", "8"))
# Larkspur run 1: 8 tries per call (up to about 270 s) nearly filled the 300 s event limit, and 270 calls used all 8 and still
# failed. Live traffic (LiveTarget) tries 3 times; a longer outage is waited out by the front door's retry of the whole delivery.
LIVE_RETRIES = int(os.environ.get("LIVE_RETRIES", "2"))
QUEUE_CLOCK = contextvars.ContextVar("world_queue_clock", default=None)


class QueueClock:
    """Seconds one delivery's calls spent waiting for a free place to the world. Its event limit does not count them:
    a queue is our own back-pressure, not an app that loops."""

    def __init__(self):
        self.total, self.waiting = 0.0, {}

    def seconds(self) -> float:
        now = time.monotonic()
        return self.total + sum(now - t for t in self.waiting.values())


class Breaker:
    """Stops calls to a world that is not answering. Larkspur run 1: from +1800 s to +2671 s, 1956 calls and 0 ok.
    Opens for OPEN_S when calls kept failing for an outage with no answer for QUIET_S, or when SHARE of the last WINDOW calls
    failed for an outage. While open, a call fails at once and sends nothing. Then one probe goes through: an answer closes
    it, a failure opens it again. A refusal is an answer (the world is up). Only tools/call counts: in run 1 initialize
    still worked while every tools/call failed."""

    OPEN_S, QUIET_S, WINDOW, SHARE = 30.0, 60.0, 20, 0.9

    def __init__(self):
        self.recent = collections.deque(maxlen=self.WINDOW)  # True: failed for an outage
        self.failing_since = None  # first outage failure since the last answer
        self.open_until = 0.0  # > 0 until a probe is answered
        self.probing = False

    def is_open(self) -> bool:
        return time.time() < self.open_until or self.probing

    def check(self):
        if self.is_open():
            raise WorldError("world unavailable: breaker open after repeated outage failures", transient=True)

    def admit(self) -> bool:
        """Raises while open. True when this call is the probe."""
        self.check()
        self.probing = bool(self.open_until)
        return self.probing

    def note(self, failed: bool, probe: bool) -> str | None:
        """'open' or 'closed' when this result changed the state."""
        now = time.time()
        was, shut = bool(self.open_until), now < self.open_until
        if probe or not failed:  # any answer lets calls through again, also one sent before the breaker opened
            self.probing = False
        if not failed:
            if was:  # the world is back: the failures before it no longer count
                self.recent.clear()
            self.recent.append(False)
            self.failing_since, self.open_until = None, 0.0
            return "closed" if was else None
        self.recent.append(True)
        self.failing_since = self.failing_since or now
        many = len(self.recent) == self.WINDOW and sum(self.recent) >= self.SHARE * self.WINDOW
        # a probe that fails after another call's answer closed the breaker does not open it again by itself
        if (probe and was) or many or now - self.failing_since >= self.QUIET_S:
            self.open_until = now + self.OPEN_S
            return None if shut else "open"
        return None

    def done(self, probe: bool):
        """A probe that was cancelled said nothing: the next call probes instead."""
        if probe:
            self.probing = False

# Primary names per the organisers (2026-12-15): `view` and `ask_person`. Older docx names stay as
# fallbacks; tools/list is still read at run time and resolve() picks the first name present.
ROLE_NAMES = {
    "brief": ["view", "world_brief", "brief", "world_view"],
    "clock": ["view", "world_clock", "clock"],
    "ask": ["ask_person", "world_ask", "ask"],
    "mark_build_complete": ["mark_build_complete", "world_mark_build_complete"],
    "report_change_live": ["report_change_live", "world_report_change_live"],
    "practice_reset": ["practice_reset"],
    # Halden Trail world 2.0.0 names (Learn the world, 2026-12-15) first, guide names as fallbacks.
    "helpdesk_set_status": ["helpdesk_set_ticket_status", "helpdesk_set_status"],
    "payments_refund": ["payments_refund_line", "payments_refund"],
    "payments_credit": ["payments_credit_line", "payments_credit", "payments_issue_credit"],
}

# Halden Trail amounts are integers in US cents ("minor units"). Set WORLD_MONEY_UNIT=dollars for a world in dollars.
MONEY_UNIT = os.environ.get("WORLD_MONEY_UNIT", "cents").lower()

SYNONYMS = {
    "ticket_id": ["ticket_id", "ticket", "id"],
    "order_id": ["order_id", "order_number", "order", "order_no", "id"],
    "line_id": ["line_id", "line", "item_id", "sku", "order_line_id"],
    "amount": ["amount", "amount_usd", "amount_dollars", "value", "amount_cents"],
    "idempotency_key": ["idempotency_key", "idempotencyKey", "key"],
    "email": ["email", "customer_email", "customer", "query"],
    "customer": ["customer", "customer_id", "email", "customer_email"],
    "subject": ["subject", "ticket_id", "ref"],
    "days": ["days", "window_days", "last_days", "since_days"],
    "status": ["status", "state"],
    "body": ["body", "text", "message", "reply", "content", "note", "comment"],
    "channel": ["channel", "channel_id"],
    "summary": ["summary", "reason", "note", "description", "details"],
    "free": ["free", "prepaid", "waive_fee", "no_charge"],
    "persona_id": ["persona_id", "person_id", "persona", "person", "id"],
    "question": ["question", "q", "text", "message"],
    "version": ["version"],
    "commit_sha": ["commit_sha", "commit", "sha"],
    "release": ["release"],
    "part": ["part", "part_name", "kit_part", "component"],
    "reason": ["reason", "note"],
    "page_id": ["page_id", "page", "slug", "id", "name", "policy_id"],
}


class WorldError(Exception):
    """transient: worth trying again. refused: the world itself answered no, so the same call will get the same answer
    (as opposed to a dropped connection, a lost session or a bad token)."""

    def __init__(self, msg, transient=False, data=None, refused=False):
        super().__init__(msg)
        self.transient = transient
        self.data = data
        self.refused = refused and not transient


def _jsonable(v):
    if isinstance(v, Decimal):
        return float(v)
    return v


class World:
    def __init__(self, mcp_url: str, token: str, log_path: Path | None = None, label: str = "factory", breaker: bool = False):
        self.url = mcp_url
        self.token = token
        self.label = label
        self.session_id: str | None = None
        self.tools: dict[str, dict] = {}
        self._ids = itertools.count(1)
        self.log_path = log_path
        self.client = httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=10.0))
        self._init_lock = asyncio.Lock()
        self._session_lost = False  # the server forgot our session: the next call opens a new one
        self._gate = asyncio.Semaphore(WORLD_PARALLEL)
        # Live traffic of a factory-built app only: LiveTarget turns it on. The factory's interview and reports, and the hand-checked
        # Halden desk (which calls the same app world directly), keep their own patient retries.
        self.breaker = Breaker() if breaker else None

    # ------------------------------------------------------------ transport
    def _log(self, rec: dict):
        if not self.log_path:
            return
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        rec = {"t": time.time(), "token": self.label, "request_id": CURRENT_REQUEST.get(), **rec}
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, default=str) + "\n")

    @contextlib.asynccontextmanager
    async def _slot(self):
        """One of WORLD_PARALLEL places for a request. The wait is noted on the caller's QueueClock, if it has one."""
        clock, me = QUEUE_CLOCK.get(), object()
        if clock is not None:
            clock.waiting[me] = time.monotonic()
        try:
            await self._gate.acquire()
        finally:
            if clock is not None:
                clock.total += time.monotonic() - clock.waiting.pop(me)
        try:
            yield
        finally:
            self._gate.release()

    async def _rpc(self, method: str, params: dict | None = None, notify=False, reopen=True) -> Any:
        msg = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        if not notify:
            msg["id"] = next(self._ids)
        headers = {"Authorization": f"Bearer {self.token}", "Accept": "application/json, text/event-stream",
                   "Content-Type": "application/json", "MCP-Protocol-Version": "2025-06-18"}
        sid = self.session_id
        if sid:
            headers["Mcp-Session-Id"] = sid
        async with self._slot():
            r = await self.client.post(self.url, json=msg, headers=headers)
        if r.status_code >= 500 or r.status_code in (408, 429):
            raise WorldError(f"HTTP {r.status_code}", transient=True)
        if r.status_code == 404 and sid and method == "tools/call" and reopen:
            # The server forgot this session. Open a new one, once per call. A parallel call may have done it already.
            if self.session_id == sid:
                self.session_id, self._session_lost = None, True
            await self.initialize()
            return await self._rpc(method, params, notify, reopen=False)
        if r.status_code >= 400:
            # A session lost while we are still opening it (404 on tools/list) is worth a fresh start.
            raise WorldError(f"HTTP {r.status_code}: {r.text[:300]}",
                             transient=r.status_code == 404 and bool(sid) and method != "tools/call")
        if method == "initialize":  # only here: a late reply to an old call must not bring the old session back
            self.session_id = r.headers.get("mcp-session-id")
        if notify:
            return None
        if not r.content:  # never read silence as "done"
            raise WorldError(f"HTTP {r.status_code} with an empty body", transient=True)
        ctype = r.headers.get("content-type", "")
        if "text/event-stream" in ctype:
            data = None
            for line in r.text.splitlines():
                if line.startswith("data:"):
                    try:
                        m = json.loads(line[5:].strip())
                    except json.JSONDecodeError:
                        continue
                    if m.get("id") == msg.get("id"):
                        data = m
            if data is None:
                raise WorldError("no JSON-RPC reply in event stream", transient=True)  # cut connection
        else:
            try:
                data = r.json()
            except ValueError:
                raise WorldError(f"reply is not JSON: {r.text[:200]!r}", transient=True)
        if "error" in data:
            err = data["error"]
            text = json.dumps(err)
            raise WorldError(f"rpc error: {text[:300]}", transient=_is_transient(text), data=err, refused=True)
        return data.get("result")

    async def initialize(self, retries: int = 7):
        """Open a session and read the tool list. One failed connection must not end an order, so it retries like call()."""
        async with self._init_lock:
            delay = 0.5
            for attempt in range(retries + 1):
                if self.tools and not self._session_lost:
                    return
                if self.breaker:
                    self.breaker.check()  # no handshakes into an outage either
                self.session_id = None  # never offer a half-open session to a new initialize
                try:
                    await self._handshake()
                    self._session_lost = False
                    return
                except (WorldError, httpx.TransportError) as e:
                    transient = getattr(e, "transient", True)
                    self._log({"op": "initialize", "attempt": attempt, "error": repr(e), "transient": transient})
                    if not transient or attempt == retries:
                        raise e if isinstance(e, WorldError) else WorldError(repr(e), transient=True)
                await asyncio.sleep(delay)
                delay = min(delay * 2, 8)

    async def _handshake(self):
        res = await self._rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                             "clientInfo": {"name": "verified-delivery-harness", "version": "1.0"}})
        self._log({"op": "initialize", "result": res})
        with contextlib.suppress(WorldError, httpx.TransportError):
            await self._rpc("notifications/initialized", notify=True)
        tools = []
        cursor = None
        while True:
            res = await self._rpc("tools/list", {"cursor": cursor} if cursor else {}) or {}
            tools += res.get("tools", [])
            cursor = res.get("nextCursor")
            if not cursor:
                break
        self.tools = {t["name"]: t for t in tools}
        self._log({"op": "tools/list", "names": sorted(self.tools)})

    # ------------------------------------------------------------ tools
    def resolve(self, role: str) -> str | None:
        for n in ROLE_NAMES.get(role, [role]):
            if n in self.tools:
                return n
        # suffix / contains match, e.g. "halden_helpdesk_get_ticket"
        for n in self.tools:
            if n.endswith(role) or role in n:
                return n
        return None

    def props(self, name: str) -> dict:
        return (self.tools.get(name, {}).get("inputSchema") or {}).get("properties") or {}

    def fit(self, name: str, want: dict) -> dict:
        """Map canonical argument names onto the tool's schema names."""
        props = self.props(name)
        if not props:
            return {k: _jsonable(v) for k, v in want.items() if v is not None}
        out, used = {}, set()
        for k, v in want.items():
            if v is None:
                continue
            if k in props:
                out[k] = _jsonable(v)
                used.add(k)
                continue
            for alt in SYNONYMS.get(k, []):
                if alt in props and alt not in used and alt not in out:
                    if alt.endswith("_cents") and v is not None and MONEY_UNIT == "dollars":
                        v = int((Decimal(str(v)) * 100).quantize(Decimal("1")))
                    out[alt] = _jsonable(v)
                    used.add(alt)
                    break
        return out

    async def call(self, role_or_name: str, args: dict, *, retries: int = 7, fit: bool = True) -> Any:
        """One tool call. A number under the schema's minimum is refused here, before any request (see below_minimum)."""
        if self.breaker:
            self.breaker.check()  # while open: no request at all, not even a handshake
        await self.initialize(retries)  # returns at once when the session is open
        name = role_or_name if role_or_name in self.tools else self.resolve(role_or_name)
        if not name:
            raise WorldError(f"world offers no tool for {role_or_name!r}; has {sorted(self.tools)}", refused=True)
        a = self.fit(name, args) if fit else args
        low = below_minimum(self.props(name), a)
        if low:  # the world's own answer, without asking it: run 1 sent amount 0 to payments_refund 113 times and was refused each time
            self._log({"op": "call", "tool": name, "args": a, "attempt": 0, "error": low, "transient": False, "local": True})
            raise WorldError(f"{name}: {low}", refused=True, data={"error": {"code": "invalid_args", "message": f"{name}: {low}", "local": True}})
        delay = 0.5
        for attempt in range(retries + 1):
            t0 = time.time()
            probe = self.breaker.admit() if self.breaker else False  # raises at once while open
            try:
                res = await self._rpc("tools/call", {"name": name, "arguments": a})
                out = _parse_result(res)
                self._note(False, probe)
                self._log({"op": "call", "tool": name, "args": a, "attempt": attempt, "ms": int((time.time() - t0) * 1000),
                           "result": out})
                return out
            except WorldError as e:
                last = self._note(e.transient, probe) or attempt == retries
                self._log({"op": "call", "tool": name, "args": a, "attempt": attempt, "error": str(e), "transient": e.transient})
                if not e.transient or last:
                    raise
            except (httpx.TransportError, httpx.TimeoutException) as e:
                last = self._note(True, probe) or attempt == retries
                self._log({"op": "call", "tool": name, "args": a, "attempt": attempt, "error": repr(e), "transient": True})
                if last:
                    raise WorldError(repr(e), transient=True)
            finally:
                if self.breaker:
                    self.breaker.done(probe)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 8)
            await self.initialize(retries)  # a failed re-open leaves no session: never call without one

    def _note(self, failed: bool, probe: bool) -> bool:
        """Tells the breaker how a call went. True when the breaker is now open: the call stops trying."""
        if not self.breaker:
            return False
        change = self.breaker.note(failed, probe)
        if change:
            self._log({"op": "breaker", "state": change, "open_s": self.breaker.OPEN_S if change == "open" else 0})
        return self.breaker.is_open()

    async def close(self):
        await self.client.aclose()


_OUTAGE = re.compile(r"""-32603|(http|status|code|error)\W{0,4}(429|500|502|503|504)(?![\w-])|^\W*(429|500|502|503|504)(?![\w-])
    |service[ _]unavailable|temporarily[ _](unavailable|down|out[ _]of[ _]service)|^\W*unavailable\W*$|["']unavailable["']
    |time[d]?[ _-]?out|overloaded|internal[ _](server[ _])?error|rate[ _]limit|too[ _]many[ _]requests
    |["']code["']\s*:\s*["']internal["']|the\ call\ failed;?\ try\ again
    |^\s*\{\s*["']code["']\s*:\s*0\s*,\s*["']message["']\s*:\s*["']["']\s*\}\s*$""", re.I | re.X)
# Larkspur run 2 (Sim Hours 0.54.1): during a platform incident the world answered {"code": "internal", "message": "the call failed; try
# again or ask an operator"} and a bare JSON-RPC {"code": 0, "message": ""}. Both say nothing about the arguments: retry, and let the
# breaker count them as outage failures. A refusal with a reason ("card declined, try again", "not_found") is still an answer.


def below_minimum(props: dict, args: dict) -> str | None:
    """Why a numeric argument is under its schema "minimum", or None. Larkspur run 1: payments_refund and payments_issue_credit say
    "amount": {"type": "integer", "minimum": 1}; every refund and credit went out with amount 0 (LK-1, LK-2, ...) and came back invalid_args.
    A limit that is not a number is not ours to read."""
    for k, v in (args or {}).items():
        lo = (props.get(k) or {}).get("minimum") if isinstance(props.get(k), dict) else None
        if isinstance(v, (int, float, Decimal)) and not isinstance(v, bool) and isinstance(lo, (int, float)) and not isinstance(lo, bool) and v < lo:
            return f"invalid_args: {k} {v} is below the minimum {lo}"
    return None


def _is_transient(text: str) -> bool:
    """Worth trying again? "slot_unavailable", "card declined, try again" or "INV-1503 not found" are answers, not outages."""
    return bool(_OUTAGE.search(text))


def _parse_result(res: Any) -> Any:
    if not isinstance(res, dict):
        return res
    is_err = res.get("isError")
    body = res.get("structuredContent")
    if body is None:
        texts = [c.get("text", "") for c in res.get("content", []) if c.get("type") == "text"]
        joined = "\n".join(texts)
        try:
            body = json.loads(joined) if joined else None
        except json.JSONDecodeError:
            body = joined
    if is_err:
        text = json.dumps(body, default=str) if not isinstance(body, str) else body
        raise WorldError(f"tool error: {text[:500]}", transient=_is_transient(text), data=body, refused=True)
    if isinstance(body, dict) and body.get("error") and len(body) <= 3 and "data" not in body:
        text = json.dumps(body)
        raise WorldError(f"tool error: {text[:500]}", transient=_is_transient(text), data=body, refused=True)
    return unwrap_envelope(body)


TRANSIENT_STATUSES = {"unavailable", "timeout", "timed_out", "rate_limited", "overloaded"}
FAILED_STATUSES = TRANSIENT_STATUSES | {"error", "failed", "refused", "rejected", "invalid", "not_found", "denied"}


def unwrap_envelope(body: Any) -> Any:
    """Sim Hours wraps tool results: {"ok", "data": {"status", "replayed", "response": X, "tool"}, "error", "grade"}.
    Returns X (or data when there is no response); a refused call ({"ok": false, "error": ...}) raises."""
    if not (isinstance(body, dict) and "ok" in body and ("data" in body or "error" in body)):
        return body
    if body.get("ok") is False or (body.get("error") and not body.get("data")):
        text = json.dumps(body.get("error") if body.get("error") is not None else body, default=str)
        raise WorldError(f"tool error: {text[:500]}", transient=_is_transient(text), data=body, refused=True)
    data = body.get("data")
    if isinstance(data, dict) and "response" in data and ("tool" in data or "replayed" in data or "status" in data):
        resp = data["response"]
        # A failing service answers ok:true with the failure inside (seen in run 1 during the help-desk outage):
        # {"status": "unavailable", "response": {"error": "service_unavailable", "status": 503}}
        status = str(data.get("status") or "").lower()
        # a record may have a field called error (a sensor's fault code): with a good status that is data
        refused = isinstance(resp, dict) and (resp.get("ok") is False or (bool(resp.get("error")) and status not in ("ok", "success", "succeeded", "completed")))
        if refused or status in FAILED_STATUSES:
            code = str(resp.get("status") or "") if isinstance(resp, dict) else ""
            err = str(resp.get("error") or "") if isinstance(resp, dict) else ""
            transient = (status in TRANSIENT_STATUSES or code in ("429", "500", "502", "503", "504")
                         or _is_transient(err)) and "stock" not in err.lower()
            raise WorldError(f"tool error: {json.dumps(data, default=str)[:500]}", transient=transient, data=resp, refused=True)
        return resp
    return data
