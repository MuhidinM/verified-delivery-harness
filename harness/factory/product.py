"""A released version of a factory-built app, with the same face the router expects from the Halden desk."""
from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path

from ..world import CURRENT_REQUEST, QUEUE_CLOCK, QueueClock
from .process import AppError, AppProcess
from .targets import Down, LiveTarget, Refused, is_changing

# kinds where the same payload may well be new work: a second reply, one more reading, another change
MORE = re.compile(r"updat|chang|repl|respon|answer|comment|remind|status|progress|\breading|measure|telemetr|heartbeat", re.I)
DAY = re.compile(r"\d{4}-\d\d-\d\d")
EARLY_TRIES = 3  # how often a decision that nobody waits for yet is put off before the app sees it
EVENT_LIMIT_S = 300  # not counting time queued for the world (process.AppProcess.handle)


class _ForRequest:
    """The live target for one delivery: every service and model call is logged under its request_id.

    A retry of a half-finished delivery must not decide again from records that its first try already changed. So what the first try
    read is kept, and a retry with the same request_id gets the same replies in the same order up to the point where it stopped."""

    def __init__(self, target, rid, kind=""):
        self.target, self.rid, self.kind = target, rid, kind
        self.asked: dict[str, int] = {}
        self.queued = QueueClock()  # time this event's calls waited for a free place to the world

    async def ask(self, m):
        token, clock = CURRENT_REQUEST.set(self.rid), QUEUE_CLOCK.set(self.queued)
        try:
            return await self._ask(m)
        finally:
            QUEUE_CLOCK.reset(clock)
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


def shapes(cases) -> dict:
    """What the payload of each kind looked like in the checks the app passed: {kind: {field: "str" | "dict" | ...}}."""
    out: dict = {}
    for c in cases or []:
        for ev in [c.get("event") or {}] + list(c.get("later") or []):
            if isinstance(ev.get("payload"), dict):
                for k, v in ev["payload"].items():
                    out.setdefault(ev.get("kind"), {}).setdefault(k, type(v).__name__)
    return out


def _parts(name):
    return set(re.split(r"[_\W]+", name.lower())) - {"", "id"}


def fit(payload, want: dict) -> tuple:
    """The live payload in the shape the checks had. Nobody shows the shape of an event before the shift, so the checks guess it; in a
    rehearsal the guess was {"invoice": "INV-1"} and the shift sent the invoice's own fields, and the app answered "nothing to do" to every
    invoice. Fields are only added, never taken away: (payload, what was added)."""
    if not isinstance(payload, dict) or not want or all(type(payload.get(k)).__name__ == t for k, t in want.items()):
        return payload, []
    p, notes = dict(payload), []
    inner = {k2: v2 for v in payload.values() if isinstance(v, dict) for k2, v2 in v.items()}
    for k, t in want.items():
        v = p.get(k)
        if v is not None and type(v).__name__ == t:
            continue
        got, how = None, ""
        if t == "dict" and v is None and (f"{k}_id" in p or "id" in p):
            got, how = dict(payload), "the payload itself"
        elif t == "str" and isinstance(v, dict):
            got, how = v.get(f"{k}_id") or v.get("id"), f"the id in {k}"
        elif v is None:
            for name in (f"{k}_id", k[:-3] if k.endswith("_id") else None, "id" if k.endswith("_id") else None):
                if name and name in p and not isinstance(p[name], dict):
                    got, how = p[name], name
                    break
                if name and name in inner and not isinstance(inner[name], dict):
                    got, how = inner[name], f"{name} inside"
                    break
            if got is None and k in inner:
                got, how = inner[k], f"{k} inside"
            if got is None:  # run_date for date: one field with a word in common, of the same kind
                like = [n for n in payload if n not in want and _parts(n) & _parts(k) and type(payload[n]).__name__ == t]
                if len(like) == 1:
                    got, how = payload[like[0]], like[0]
        if got is not None:
            p[k] = got
            notes.append(f"{k} <- {how}")
    return p, notes


class ProductApp:
    def __init__(self, product, version, app_dir: Path, store, get_world, reader, limits, shape=None):
        self.product, self.version, self.store = product, version, store
        self.shape = shape or {}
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
        """A crash or a service that is down rises. The front door answers "deferred" and waits out an outage; a crash is run again
        only on the version before, if this one is pulled."""
        seen = self._event_key(kind, payload)
        if seen and self._is_over(kind, payload, virtual_now) and (first := self.store.get(seen)) is not None:
            self.store.event("event.duplicate", request_id=rid, key=seen)
            return first
        payload, added = fit(payload, self.shape.get(kind))
        if added:
            self.store.event("payload.fitted", request_id=rid, kind=kind, added=added)
        # past the limit, the process ends only this event if it waits for the services, and stops only for an endless loop
        r = await self.proc.handle({"request_id": rid, "kind": kind, "virtual_now": virtual_now, "payload": payload},
                                   _ForRequest(self.target, rid, kind), EVENT_LIMIT_S)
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
        """Out of time, or an error that a re-run would only repeat. The app could not finish, and the harness does not know this
        client's way to hand over, so it leaves a loud record instead of guessing."""
        self.store.event("delivery.needs_person", request_id=rid, kind=kind, payload=payload, error=error)
        return {"status": "deferred", "summary": f"Not finished; recorded for a person: {error[:200]}"}

    async def stop(self):
        await self.proc.stop()


__all__ = ["ProductApp", "AppError"]
