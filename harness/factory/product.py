"""A released version of a factory-built app, with the same face the router expects from the Halden desk."""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from pathlib import Path

from ..world import CURRENT_REQUEST
from .process import AppError, AppProcess
from .targets import Down, LiveTarget, Refused, is_changing

# kinds where the same payload may well be new work: a second reply, one more reading, another change
MORE = re.compile(r"updat|chang|repl|respon|answer|comment|remind|status|progress|\breading|measure|telemetr|heartbeat", re.I)
DAY = re.compile(r"\d{4}-\d\d-\d\d")
EARLY_TRIES = 3  # how often a decision that nobody waits for yet is put off before the app sees it
EVENT_LIMIT_S = 300


class _ForRequest:
    """The live target for one delivery: every service and model call is logged under its request_id.

    A retry of a half-finished delivery must not decide again from records that its first try already changed. So what the first try
    read is kept, and a retry with the same request_id gets the same replies in the same order up to the point where it stopped."""

    def __init__(self, target, rid, kind=""):
        self.target, self.rid, self.kind = target, rid, kind
        self.asked: dict[str, int] = {}

    async def ask(self, m):
        token = CURRENT_REQUEST.set(self.rid)
        try:
            return await self._ask(m)
        finally:
            CURRENT_REQUEST.reset(token)

    async def _ask(self, m):
        op, store = m["op"], self.target.store
        if op == "call":
            await self.target.ready()  # so that the tool list is there
        tool = self.target.tools.get(m.get("tool")) if op == "call" else None
        if op not in ("get", "put", "waiting") and not (tool and not is_changing(tool)):
            return await self.target.ask(m)
        what = hashlib.sha256(json.dumps([op, m.get("tool"), m.get("args"), m.get("name"), m.get("ref")], sort_keys=True, default=str).encode()).hexdigest()[:24]
        self.asked[what] = n = self.asked.get(what, 0) + 1
        key = f"read:{self.rid}:{what}:{n}"
        had = store.get(key)
        if had is not None:
            return had["reply"]
        reply = await self.target.ask(m)
        if op == "waiting" and reply is None and self.kind.startswith("approval"):
            tries = (store.get(f"early:{self.rid}") or 0) + 1
            store.put(f"early:{self.rid}", tries)
            if tries <= EARLY_TRIES:  # the decision can be faster than the note of what it decides
                raise Down("nothing waits for this decision yet")
            return None
        store.put(key, {"reply": reply})
        return reply


class ProductApp:
    def __init__(self, product, version, app_dir: Path, store, get_world, reader, limits):
        self.product, self.version, self.store = product, version, store
        self.proc = AppProcess(app_dir)
        self.target = LiveTarget(product, version, store, get_world, reader, limits)
        self._healthy = False

    async def start(self):
        await self.proc.start()
        self._healthy = await self.proc.ping()
        return self

    def health(self) -> dict:
        return {"ok": self._healthy and self.proc.alive, "version": self.version, "restarts": max(self.proc.restarts, 0)}

    async def handle(self, kind, payload, rid, virtual_now) -> dict:
        """A crash or a service that is down rises: the front door answers "deferred" and runs the event again."""
        seen = self._event_key(kind, payload)
        if seen and self._is_over(kind, payload, virtual_now) and (first := self.store.get(seen)) is not None:
            self.store.event("event.duplicate", request_id=rid, key=seen)
            return first
        try:
            r = await asyncio.wait_for(self.proc.handle({"request_id": rid, "kind": kind, "virtual_now": virtual_now, "payload": payload},
                                                        _ForRequest(self.target, rid, kind)), EVENT_LIMIT_S)
        except asyncio.TimeoutError:
            await self.proc.stop()  # a thread in an endless loop cannot be stopped alone; the other events are tried again
            raise AppError(f"no answer from the app in {EVENT_LIMIT_S} s", down=True)
        if seen:
            self.store.put(seen, r)
        waits = self.store.get("open_waits") or {}
        if kind.startswith("approval") and waits.pop(str((payload or {}).get("approval_id")), None):
            self.store.put("open_waits", waits)
        return r

    def _event_key(self, kind, payload):
        """The same work sent again under a new request_id must not be decided again, perhaps by a newer version and on a later day."""
        p = payload or {}
        if kind.startswith("approval") and p.get("event_id"):
            return f"event:{self.product}:{kind}:{p['event_id']}"
        text = json.dumps(p, sort_keys=True, default=str)  # all of it: event_id may be the client's word for a concert
        if DAY.search(text) if kind.startswith("schedule") else (re.search(r"\d", text) and not MORE.search(kind)):
            return f"event:{self.product}:{kind}:{hashlib.sha256(text.encode()).hexdigest()}"
        return None

    @staticmethod
    def _is_over(kind, payload, virtual_now):
        """Scheduled work repeats with the same payload within its day; once that day has passed, it is a copy."""
        if not kind.startswith("schedule"):
            return True
        day = DAY.search(json.dumps(payload or {}, default=str))
        return bool(day) and str(virtual_now)[:10] > day.group()

    async def on_approval(self, data, rid):
        return await self.handle(data.get("type") or "approval.decided", data, rid, data.get("virtual_now"))

    async def poll_approvals(self, older_than=45):
        """A decision whose webhook was lost: look it up, if this client has a service for that. Keys make a late webhook harmless."""
        for ref, since in list((self.store.get("open_waits") or {}).items()):
            if time.time() - since < older_than or self.store.get(f"pin:{ref}") != self.version:
                continue
            await self.target.ready()
            tool = next((n for n, t in self.target.tools.items() if not is_changing(t)
                         and (t.get("inputSchema") or {}).get("required") == ["approval_id"]), None)
            if not tool:
                return
            try:
                r = await self.target.call(tool, None, {"approval_id": ref})
            except Refused:  # what this one waits for is not an approval
                continue
            said = str(r.get("decision") or r.get("status") or "").lower() if isinstance(r, dict) else ""
            if said in ("approved", "rejected", "declined", "denied", "refused"):
                self.store.event("approval.found_by_poll", approval_id=ref, decision=said)
                data = {**r, "approval_id": ref, "decision": "approved" if said == "approved" else "rejected", "event_id": f"poll:{ref}"}
                await self.handle("approval.decided", data, f"poll-{ref}", self.store.get("virtual_now"))

    async def give_up(self, kind, payload, rid, error):
        """Out of tries. The app could not finish, and the harness does not know this client's way to hand over, so it
        leaves a loud record instead of guessing."""
        self.store.event("delivery.needs_person", request_id=rid, kind=kind, payload=payload, error=error)
        return {"status": "deferred", "summary": f"Not finished after the last retry; recorded for a person: {error[:200]}"}

    async def stop(self):
        await self.proc.stop()


__all__ = ["ProductApp", "AppError"]
