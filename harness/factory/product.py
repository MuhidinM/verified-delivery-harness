"""A released version of a factory-built app, with the same face the router expects from the Halden desk."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import time
from pathlib import Path

from ..world import CURRENT_REQUEST, QUEUE_CLOCK, QueueClock
from . import moneyguard as mg
from .process import AppError, AppProcess
from .targets import Down, LiveTarget, Refused, is_changing

# kinds where the same payload may well be new work: a second reply, one more reading, another change
MORE = re.compile(r"updat|chang|repl|respon|answer|comment|remind|status|progress|\breading|measure|telemetr|heartbeat", re.I)
DAY = re.compile(r"\d{4}-\d\d-\d\d")
EARLY_TRIES = 3  # how often a decision that nobody waits for yet is put off before the app sees it
EVENT_LIMIT_S = 300  # not counting time queued for the world (process.AppProcess.handle)
# a kind that opens a case: the same ticket_id under it is the same case, whatever else the payload carries
OPENS = re.compile(r"creat|\bnew\b|submit|receiv|arriv", re.I)
DONE_STATES = {"pending", "solved", "closed", "resolved"}  # a ticket already in one of these is not set pending by a hand-over
HANDOVER_S = 20.0  # give_up's hand-over calls may not hold the answer longer than this; the world may be the reason it gave up


def case_key(product, kind, payload):
    """The same work sent again under a new request_id must not be decided again, perhaps by a newer version and on a later day.
    Larkspur run 1: all 12 re-sent cases (LK-1/2/4/10/11/13/18/21/22, LR-30/77, LW-5) came under new request_ids; their payloads
    were {order_id, ticket_id}. A case is keyed on its ticket_id, so a re-send with other fields beside it is still the same case."""
    p = payload or {}
    if kind.startswith("approval") and p.get("event_id"):
        return f"event:{product}:{kind}:{p['event_id']}"
    if p.get("ticket_id") and isinstance(p["ticket_id"], (str, int)) and OPENS.search(kind) and not MORE.search(kind):
        return f"event:{product}:{kind}:ticket:{p['ticket_id']}"
    text = json.dumps(p, sort_keys=True, default=str)  # all of it: event_id may be the client's word for a concert
    if DAY.search(text) if kind.startswith("schedule") else (re.search(r"\d", text) and not MORE.search(kind)):
        return f"event:{product}:{kind}:{hashlib.sha256(text.encode()).hexdigest()}"
    return None


def is_over(kind, payload, virtual_now):
    """Scheduled work repeats with the same payload within its day; once that day has passed, it is a copy."""
    if not kind.startswith("schedule"):
        return True
    day = DAY.search(json.dumps(payload or {}, default=str))
    return bool(day) and str(virtual_now)[:10] > day.group()


def _answer(rec) -> dict:
    """What a caller sees of a stored case record: never the bookkeeping fields."""
    return {k: v for k, v in rec.items() if k not in ("rid", "final", "sent", "version")} if isinstance(rec, dict) else rec


def recall(store, product, kind, payload, rid, virtual_now):
    """The stored answer for this case when it came first under another request_id (or is finished): (answer, version), else None.
    A retry of the same request_id that has not finished yet gets None and runs again."""
    key = case_key(product, kind, payload)
    if not key or not is_over(kind, payload, virtual_now):
        return None
    rec = store.get(key)
    if rec is None or (isinstance(rec, dict) and rec.get("rid") == rid and not rec.get("final")):
        return None
    store.event("event.duplicate", request_id=rid, key=key, first_request=rec.get("rid") if isinstance(rec, dict) else None)
    return _answer(rec), (rec.get("version") if isinstance(rec, dict) else None)


def remember(store, product, kind, payload, rid, answer, version=None, final=False, sent=False):
    """Keeps a case's answer under its key. The first answer is stored before the app runs (handle), so a re-send while the first is
    still running, deferred, or lost to a restart is answered the same. Once an answer has gone out to Sim Hours (sent, written by the
    front door), it stays the case's answer, as a repeat of the same request_id gets its first answer (t_deliver): Sim Hours only sees
    answers, so a re-send that said "handled" where the first said "deferred" would not be the same result. Finishing then only marks
    it final. Before that, a final answer is never replaced by a later non-final one. A record of another request_id is left alone."""
    key = case_key(product, kind, payload)
    if not key or not isinstance(answer, dict) or "status" not in answer:
        return
    rec = store.get(key)
    if rec is not None and not isinstance(rec, dict):
        return
    rec = rec or {}
    if rec.get("rid") not in (None, rid):
        return
    if rec.get("sent"):
        if final and not rec.get("final"):
            store.put(key, rec | {"final": True})
        return
    if rec.get("final") and not final and not sent:
        return
    store.put(key, {"status": answer["status"], "summary": answer.get("summary", ""), "rid": rid, "final": final or bool(rec.get("final")),
                    "sent": sent, "version": version or rec.get("version")})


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
        had = recall(self.store, self.product, kind, payload, rid, virtual_now)
        if had is not None:
            return had[0]
        seen = self._event_key(kind, payload)
        if seen and self.store.get(seen) is None:  # stored before the app runs: run 1's 12 re-sends found nothing (none had finished)
            remember(self.store, self.product, kind, payload, rid,
                     {"status": "deferred", "summary": "Accepted; finishing in background."}, self.version)
        merged = await self._merge_duplicate(kind, payload, rid)
        if merged is not None:
            if seen:
                remember(self.store, self.product, kind, payload, rid, merged, self.version, final=True)
            return merged
        asked = payload  # the case key is on what was sent, not on the fields fit() adds
        payload, added = fit(payload, self.shape.get(kind))
        if added:
            self.store.event("payload.fitted", request_id=rid, kind=kind, added=added)
        # past the limit, the process ends only this event if it waits for the services, and stops only for an endless loop
        r = await self.proc.handle({"request_id": rid, "kind": kind, "virtual_now": virtual_now, "payload": payload},
                                   _ForRequest(self.target, rid, kind), EVENT_LIMIT_S)
        capped = (getattr(self.target, "capped", None) or {}).pop(rid, None)
        if capped:
            await self._after_cap(payload, rid, capped)
        if seen:
            remember(self.store, self.product, kind, asked, rid, r, self.version, final=True)
        waits = self.store.get("open_waits") or {}
        if kind.startswith("approval") and waits.pop(str((payload or {}).get("approval_id")), None):
            self.store.put("open_waits", waits)
        return r

    async def _after_cap(self, payload, rid, capped):
        """The money guard refused a move (targets.Target._money). Apps are told to hand the case over then, but the customer must hear
        something and a person must see it, whatever the app did: a reply if the app sent none in this request, and status pending."""
        ticket = (payload or {}).get("ticket_id") or capped.get("ticket_id")
        if not ticket or not isinstance(ticket, (str, int)):
            return
        ticket, tools = str(ticket), self.target.tools or {}
        reply, status = _reply_tool(tools), _status_tool(tools)
        did = [json.loads(w) for w in (self.target.did.get(rid) or {})]
        token = CURRENT_REQUEST.set(rid)
        try:
            # the app moved money or asked for an approval itself after the refusal: it found its own way, nothing more is paid
            if not any(isinstance(a, dict) and mg.amount_of(a) is not None for _, a in did) and await self._pay_allowed(ticket, rid, capped):
                if reply and not any(n == reply and str(a.get("ticket_id")) == ticket for n, a in did):
                    said = (f"we have asked a colleague to approve paying back {_money_text(capped['allowed'])}" if capped.get("approval")
                            else f"we have paid back {_money_text(capped['allowed'])}")
                    await self.target.call(reply, f"guard:{ticket}:reply", {"ticket_id": ticket, reply_text_arg(tools[reply]): (
                        f"Thank you for your message: {said} for the item(s) you told us about.")})
                return
            if reply and not any(n == reply and str(a.get("ticket_id")) == ticket for n, a in did):
                await self.target.call(reply, f"guard:{ticket}:reply", {"ticket_id": ticket, reply_text_arg(tools[reply]): _signed(
                    self.store, "Thank you for your message. A colleague will look at this and get back to you.")})
            if status and await self._ticket_status(tools, ticket) != "pending":
                await self.target.call(status, f"guard:{ticket}:pending", {"ticket_id": ticket, "status": "pending"})
            channel, post = self.store.get("handover_channel"), _post_tool(tools)
            if channel and post:
                await self.target.call(post, f"guard:{ticket}:note", {"channel": channel, "text": (
                    f"Ticket {ticket} needs a person: a payment of {capped.get('amount')} on {capped.get('order_id')} was stopped, "
                    f"more than the {capped.get('allowed')} the ticket supports.")})
            self.store.event("guard.handover", request_id=rid, ticket_id=ticket)
        except Exception as e:  # the answer goes out whatever happens to the hand-over
            self.store.event("guard.handover_failed", request_id=rid, ticket_id=ticket, error=f"{type(e).__name__}: {str(e)[:200]}")
        finally:
            CURRENT_REQUEST.reset(token)

    async def _pay_allowed(self, ticket, rid, capped) -> bool:
        """The app asked to move more than the ticket supports (LK-10: "Refund the whole box, 59.00, a meal was missing."): the harness
        moves what the ticket does support, under the same service and the app's own arguments. Only when the cap came from the lines the
        text names (less than the order total, so not a box that never came), the text holds no orders to the system, and the amount is
        smaller than what the app was ready to move by itself: an approval limit the app kept for the larger amount holds for this one."""
        if os.environ.get("GUARD_PAYS", "1") == "0":  # off: every stopped move goes to a person, as before 74812cb
            return False
        args, allowed, amount = capped.get("args"), capped.get("allowed"), capped.get("amount")
        tool = capped.get("tool")
        if not (isinstance(args, dict) and isinstance(allowed, int) and not isinstance(allowed, bool) and allowed > 0
                and isinstance(amount, (int, float)) and allowed < amount and tool in (self.target.tools or {})):
            return False
        cap, total, how = capped.get("cap"), capped.get("total"), str(capped.get("how") or "")
        if cap is None or total is None or cap >= total or not how.startswith(("read", "plain reading")):
            return False
        field = next((k for k in ("amount", "amount_minor", "amount_cents") if isinstance(args.get(k), (int, float))), None)
        if not field:
            return False
        try:
            # its own key per service: an approval asked by the guard and the payment after it must not share one (once() would answer the
            # payment with the approval's stored reply and pay nothing)
            await self.target.call(tool, f"guard:{ticket}:pay:{tool}", args | {field: allowed})
        except Exception as e:
            self.store.event("guard.pay_failed", request_id=rid, ticket_id=ticket, error=f"{type(e).__name__}: {str(e)[:200]}")
            return False
        self.store.event("guard.paid_allowed", request_id=rid, ticket_id=ticket, tool=tool, amount=allowed, asked=amount, order_id=capped.get("order_id"))
        return True

    async def _merge_duplicate(self, kind, payload, rid):
        """A second ticket about the same order, customer and problem is merged into the earlier one by the harness, before the app runs:
        {"status": "handled", ...}, else None. Rehearsal reh-3b: the app read ticket.get("customer") off the reply's top level (it is in
        "ticket") and never searched; and the real search found nothing in all 210 calls of run 1. So the harness keeps its own index of
        tickets by order. Only into a ticket with a smaller number; a reader must agree it is the same problem, else the app decides."""
        p = payload if isinstance(payload, dict) else {}
        tid = p.get("ticket_id")
        if not (isinstance(tid, str) and tid and OPENS.search(kind) and not MORE.search(kind) and _num(tid) is not None):
            return None
        try:
            await self.target.ready()
        except Exception:
            return None
        tools = self.target.tools or {}
        merge, read = _merge_tool(tools), _ticket_read_tool(tools)
        reader = getattr(self.target, "reader", None)
        if not merge or not read or reader is None:
            return None
        token = CURRENT_REQUEST.set(rid)
        try:
            if p.get("order_id"):  # into the index before any wait: LK-16 came 0.5 s after LK-15, while LK-15 still read its ticket
                self._index(str(p["order_id"]), tid)
            me = _ticket_of(await self.target.call(read, None, {"ticket_id": tid}))
            oid = str(p.get("order_id") or me.get("order_id") or "")
            if not oid or me.get("merged_into"):
                return None
            idx = self._index(oid, tid)
            for e in sorted((t for t in idx if t != tid and _prefix(t) == _prefix(tid) and _num(t) < _num(tid)), key=_num):
                other = _ticket_of(await self.target.call(read, None, {"ticket_id": e}))
                if other.get("merged_into") or str(other.get("order_id") or oid) != oid:
                    continue
                if me.get("customer") and other.get("customer") and me["customer"] != other["customer"]:
                    continue
                try:
                    said = await reader.read(f"First message:\n{other.get('text') or ''}\n\nSecond message:\n{me.get('text') or ''}", SAME_PROBLEM)
                except Exception as err:  # reh-3a/3b: no model, no merge. The plain rule: same customer, same order, same kind of problem
                    # (not "as e": e is the earlier ticket, and Python unbinds an except name when the block ends)
                    said = {"same_problem": _same_plainly(me, other), "different_request": False}
                    self.store.event("harness.merge_plain", request_id=rid, ticket_id=tid, into=e, same=said["same_problem"],
                                     error=f"{type(err).__name__}: {str(err)[:120]}")
                if not (isinstance(said, dict) and said.get("same_problem") is True and said.get("different_request") is not True):
                    continue
                await self.target.call(merge, f"merge:{tid}", {"ticket_id": tid, "into_ticket_id": e})
                self.store.event("harness.merged", request_id=rid, ticket_id=tid, into=e, order_id=oid)
                return {"status": "handled", "summary": f"Merged {tid} into {e}: the same problem with order {oid}."}
        except Exception as e:  # Refused, Down or a reader that failed: the app decides as before
            self.store.event("harness.merge_skipped", request_id=rid, ticket_id=tid, error=f"{type(e).__name__}: {str(e)[:200]}")
        finally:
            CURRENT_REQUEST.reset(token)
        return None

    def _index(self, oid, tid) -> list:
        """The tickets seen on an order, this one added (no wait between read and write: one step for the event loop)."""
        key = f"tix:{self.product}:{oid}"
        idx = self.store.get(key) or []
        if tid not in idx:
            idx = idx + [tid]
            self.store.put(key, idx)
        return idx

    def _event_key(self, kind, payload):
        return case_key(self.product, kind, payload)

    @staticmethod
    def _is_over(kind, payload, virtual_now):
        return is_over(kind, payload, virtual_now)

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
        """Out of time, or an error that a re-run would only repeat. The app could not finish: the ticket is set to pending and, if
        a hand-over channel is known, one note goes there, once per ticket. No money moves here. Larkspur run 1: give_up only logged,
        so LK-1/LK-2 (13:58) and LK-18/LR-30 (14:31) were left open with nobody told."""
        self.store.event("delivery.needs_person", request_id=rid, kind=kind, payload=payload, error=error)
        r = {"status": "deferred", "summary": f"Not finished; recorded for a person: {error[:200]}"}
        ticket = (payload or {}).get("ticket_id")
        if ticket and isinstance(ticket, (str, int)):
            try:
                await asyncio.wait_for(self._hand_over(str(ticket), rid, error), HANDOVER_S)
            except Exception as e:  # the hand-over is a courtesy: the answer goes out whatever happens to it
                self.store.event("handover.failed", request_id=rid, ticket_id=ticket, error=f"{type(e).__name__}: {str(e)[:200]}")
        remember(self.store, self.product, kind, payload, rid, r, self.version, final=True)
        return r

    async def _hand_over(self, ticket, rid, error):
        done = f"handover:{self.product}:{ticket}"
        if self.store.get(done):
            return
        await self.target.ready()
        tools = self.target.tools or {}
        token = CURRENT_REQUEST.set(rid)
        try:
            status = _status_tool(tools)
            if status and await self._ticket_status(tools, ticket) in DONE_STATES:
                status = None  # the app got that far before it failed: a hand-over must not reopen a solved ticket
            if status:
                await self.target.call(status, f"handover:{ticket}:pending", {"ticket_id": ticket, "status": "pending"})
            # the customer hears something, as from the safe floor: a reply only if the app sent none for this ticket in this request
            reply = _reply_tool(tools)
            did = [json.loads(w) for w in (getattr(self.target, "did", None) or {}).get(rid) or {}]
            if reply and status and not any(n == reply and str((a or {}).get("ticket_id")) == ticket for n, a in did):
                await self.target.call(reply, f"handover:{ticket}:reply", {"ticket_id": ticket, reply_text_arg(tools[reply]): _signed(
                    self.store, "Thank you for your message. A colleague will look at this personally and get back to you.")})
            channel, post = self.store.get("handover_channel"), _post_tool(tools)
            if channel and post:
                text = f"Ticket {ticket} needs a person: the software could not finish it ({error[:300]})."
                await self.target.call(post, f"handover:{ticket}:note", {"channel": channel, "text": text})
        finally:
            CURRENT_REQUEST.reset(token)
        self.store.put(done, {"request_id": rid, "at": time.time()})
        self.store.event("handover.done", request_id=rid, ticket_id=ticket, status_tool=status, channel=channel if post else None)

    async def _ticket_status(self, tools, ticket):
        """The ticket's status now, read with a tool that needs only ticket_id (Larkspur: helpdesk_get_ticket); None if unknown."""
        read = next((n for n, t in tools.items() if not is_changing(t)
                     and set((t.get("inputSchema") or {}).get("required") or []) == {"ticket_id"}), None)
        if not read:
            return None
        try:
            r = await self.target.call(read, None, {"ticket_id": ticket})
        except Exception:  # unknown: setting pending is still the safer hand-over
            return None
        r = r if isinstance(r, dict) else {}
        t = r.get("ticket") if isinstance(r.get("ticket"), dict) else r
        return str(t.get("status") or "").lower() or None

    async def stop(self):
        await self.proc.stop()


SAME_PROBLEM = {"same_problem": "true if the second message is about the same problem with the same order as the first (a follow-up, a "
                                "reminder or a repeat); false if it reports a different problem",
                "different_request": "true if the second message asks for something the first did not (another item, another kind of "
                                     "help); false otherwise"}


PROBLEM_KINDS = {"missing": re.compile(r"\bmissing\b|never (arrived|came)|did(n'?t| not) (arrive|come|get)|not (in|included)", re.I),
                 "spoiled": re.compile(r"spoil|rotten|\boff\b|mou?ldy?|leak|damag|broken|crush", re.I)}


def _same_plainly(me, other) -> bool:
    """Without a reader: both tickets from the same known customer, and both name the same one kind of problem."""
    if not (me.get("customer") and other.get("customer") and me["customer"] == other["customer"]):
        return False
    kinds = [{k for k, r in PROBLEM_KINDS.items() if r.search(str(t.get("text") or ""))} for t in (me, other)]
    return len(kinds[0]) == 1 and kinds[0] == kinds[1]


def _money_text(cents) -> str:
    return f"{cents / 100:.2f}"


def _num(tid):
    m = re.search(r"(\d+)$", str(tid))
    return int(m.group(1)) if m else None


def _prefix(tid):
    return re.sub(r"\d+$", "", str(tid))


def _ticket_of(r) -> dict:
    """The fields of a ticket reply, nested or not: {"ticket_id", "text", "merged_into", "ticket": {"customer", "order_id", ...}}."""
    r = r if isinstance(r, dict) else {}
    inner = r.get("ticket") if isinstance(r.get("ticket"), dict) else {}
    return {**inner, **{k: v for k, v in r.items() if k != "ticket" and v not in (None, "")}}


def _merge_tool(tools):
    for n, t in tools.items():
        need = set((t.get("inputSchema") or {}).get("required") or []) - {"idempotency_key"}
        if is_changing(t) and _no_money(t) and need == {"ticket_id", "into_ticket_id"}:
            return n
    return None


def _ticket_read_tool(tools):
    return next((n for n, t in tools.items() if not is_changing(t)
                 and set((t.get("inputSchema") or {}).get("required") or []) == {"ticket_id"}), None)


def _signed(store, text) -> str:
    """A harness-written reply carries the sign-off the client asked for (Larkspur: Róisín's signature rule), kept at release."""
    sig = store.get("reply_signature") if store else None
    return f"{text}\n\n{sig}" if sig else text


def reply_text_arg(t):
    return next((k for k in ("text", "body", "message", "reply") if k in _props(t)), "text")


def _reply_tool(tools):
    """A changing tool that answers the customer on a ticket (Larkspur: helpdesk_reply)."""
    for n, t in tools.items():
        need = set((t.get("inputSchema") or {}).get("required") or []) - {"idempotency_key"}
        if is_changing(t) and _no_money(t) and "ticket_id" in need and re.search(r"reply|respond|answer", n, re.I) \
                and need - {"ticket_id"} <= {"text", "body", "message", "reply"}:
            return n
    return None


def _props(t):
    return (t.get("inputSchema") or {}).get("properties") or {}


def _no_money(t):
    return not ({"amount", "amount_minor", "value"} & set(_props(t)))


def _status_tool(tools):
    """A changing tool that sets a ticket's status and can say "pending" (Larkspur: helpdesk_set_status)."""
    for n, t in tools.items():
        p = _props(t)
        if is_changing(t) and _no_money(t) and "ticket_id" in p and "pending" in ((p.get("status") or {}).get("enum") or []):
            return n
    return None


def _post_tool(tools):
    """A changing tool that posts plain text to a channel and needs nothing else (Larkspur: teamchat_post)."""
    for n, t in tools.items():
        need = set((t.get("inputSchema") or {}).get("required") or []) - {"idempotency_key"}
        if is_changing(t) and _no_money(t) and need == {"channel", "text"}:
            return n
    return None


__all__ = ["ProductApp", "AppError", "case_key", "recall", "remember"]
