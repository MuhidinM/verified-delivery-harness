"""Halden Trail refund desk, the running app: one instance per released version.

Takes a delivery (ticket.created, approval.decided, ...), reads the world through
the app token, asks desk.decide() for a decision, and executes it. Every money,
label, replacement, reply, note and status call carries an idempotency key, and
the local store is checked first, so a duplicate event, a re-sent ticket or a
delivery that lands during a version switch never moves money twice.
"""
from __future__ import annotations

import asyncio
import json
import re
from dataclasses import asdict, replace
from datetime import date, datetime
from decimal import Decimal

from harness.store import Store
from harness.world import MONEY_UNIT, World, WorldError

from .desk import Action, Decision, KitPart, Line, Order, Ticket, _reply, decide, fmt, idem_key
from .intent import find_order_ref
from .policy import POLICIES, Policy

APPROVAL_CHANNEL = "refund-approvals"  # the tools take the name without '#' ('#refund-approvals' -> channel_unknown)
MINOR = Decimal(100) if MONEY_UNIT == "cents" else Decimal(1)  # world amounts are US cents


def to_world(amount) -> int | Decimal:
    """Dollars (desk) -> world units: integer cents for Halden Trail."""
    d = Decimal(str(amount))
    return int((d * 100).quantize(Decimal("1"))) if MONEY_UNIT == "cents" else d
_ticket_locks: dict[str, asyncio.Lock] = {}


# ------------------------------------------------------------------ normalisers
def _g(d: dict, *keys, default=None):
    if not isinstance(d, dict):
        return default
    for k in keys:
        if k in d and d[k] is not None:
            return d[k]
    return default


def _amt(d: dict, *keys, default="0") -> Decimal:
    for k in keys:
        if isinstance(d, dict) and d.get(k) is not None and not isinstance(d[k], (dict, list, bool)):
            return Decimal(str(d[k])) / MINOR
        ck = f"{k}_cents"
        if isinstance(d, dict) and d.get(ck) is not None:
            return Decimal(str(d[ck])) / 100
    return Decimal(default)


def _date(v) -> date | None:
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return datetime.utcfromtimestamp(v).date()
    s = str(v)
    m = re.match(r"(\d{4}-\d{2}-\d{2})", s)
    return date.fromisoformat(m.group(1)) if m else None


def _fuzzy_date(d: dict, words: tuple[str, ...]) -> date | None:
    """A date under any key containing one of `words` (e.g. delivered_at, delivery_date, deliveredOn)."""
    if not isinstance(d, dict):
        return None
    for k, v in d.items():
        if any(w in k.lower() for w in words) and not isinstance(v, (dict, list, bool)):
            dt = _date(v)
            if dt:
                return dt
    return None


def _unwrap(x, *keys):
    """World replies may wrap the record: {"ticket": {...}} / {"order": {...}}."""
    if isinstance(x, dict):
        for k in keys:
            if isinstance(x.get(k), dict):
                return x[k]
    return x


def norm_ticket(raw: dict, virtual_now: str | None) -> Ticket:
    top_text = _g(raw, "text", default="") if isinstance(raw, dict) else ""
    t = dict(_unwrap(raw, "ticket", "data"))
    if top_text and not _g(t, "text", "body", "message"):
        t["text"] = top_text
    cust_raw = _g(t, "customer", default=None) if not isinstance(_g(t, "customer"), dict) else None
    cust = t.get("customer") if isinstance(t.get("customer"), dict) else {}
    msgs = t.get("messages") or t.get("thread") or []
    body = _g(t, "body", "message", "text", "description", "content", default="")
    if msgs and isinstance(msgs, list):
        parts = [(_g(m, "body", "text", "message", default="") if isinstance(m, dict) else str(m)) for m in msgs
                 if not (isinstance(m, dict) and str(_g(m, "author", "from", "role", default="")).lower() in
                         ("agent", "support", "halden trail support", "staff"))]
        if parts:
            body = "\n".join([body] + [p for p in parts if p and p not in body]) if body else "\n".join(parts)
    opened = (_date(_g(t, "opened_at", "created_at", "created", "opened", "received_at", "date"))
              or _fuzzy_date(t, ("created", "opened", "received", "submitted")) or _date(virtual_now) or date.today())
    return Ticket(
        ticket_id=str(_g(t, "ticket_id", "id", default="")),
        body=str(body or ""),
        subject=str(_g(t, "subject", "title", default="") or ""),
        opened_on=opened,
        customer_email=str(_g(t, "customer_email", "email", "from_email", default="") or _g(cust, "email", default="")
                           or (cust_raw if isinstance(cust_raw, str) and "@" in cust_raw else "") or ""),
        customer_name=str(_g(t, "customer_name", "name", default="") or _g(cust, "name", default="") or ""),
        order_ref=(_g(t, "order_number", "order_id", "order", "order_ref") or None),
        customer_id=str(_g(t, "customer_id", default="") or _g(cust, "id", "customer_id", default="")
                        or (cust_raw if isinstance(cust_raw, str) and "@" not in cust_raw else "") or ""),
    )


def norm_order(raw: dict) -> Order:
    o = _unwrap(raw, "order", "data")
    lines = []
    ship_fee, ship_ref, ship_id = None, None, "shipping"
    ship = o.get("shipping") if isinstance(o.get("shipping"), dict) else (o.get("shipping_line") if isinstance(o.get("shipping_line"), dict) else None)
    if ship:
        ship_fee = _amt(ship, "paid", "price_paid", "amount", "price")
        ship_ref = _amt(ship, "refunded", default="0")
        ship_id = str(_g(ship, "line_id", "id", default="shipping"))
    raw_lines = _g(o, "lines", "items", "line_items", default=[]) or []
    if isinstance(raw_lines, dict):  # world 2.0.0: {"L1": {...}, "L2": {...}}
        raw_lines = [({"line_id": k} | v) if isinstance(v, dict) else v for k, v in raw_lines.items()]
    for i, ln in enumerate(raw_lines):
        kind = str(_g(ln, "kind", "type", default="")).lower()
        if kind == "shipping" or str(_g(ln, "sku", default="")).lower() == "shipping" \
                or str(_g(ln, "line_id", "id", default="")).lower() in ("shipping", "ship"):
            ship_fee = _amt(ln, "paid", "price_paid", "amount", "price")
            ship_ref = _amt(ln, "refunded", default="0")
            ship_id = str(_g(ln, "line_id", "id", default="shipping"))
            continue
        kit = []
        for p in _g(ln, "kit_parts", "parts", "components", default=[]) or []:
            kit.append(KitPart(name=str(_g(p, "name", "title", "part", default="")),
                               list_price=_amt(p, "list_price", "price", "list")))
        paid = _amt(ln, "price_paid", "paid", "amount_paid", "price", "total")
        if _g(ln, "remaining") is not None:  # remaining = paid - refunded - credited (the world's own number)
            refunded = paid - _amt(ln, "remaining")
        else:
            refunded = _amt(ln, "already_refunded", "refunded", "refunded_amount", "amount_refunded") + _amt(ln, "credited", default="0")
        lines.append(Line(
            line_id=str(_g(ln, "line_id", "id", "sku", default=str(i))),
            name=str(_g(ln, "name", "title", "product", "product_name", "description", default="")),
            price_paid=paid,
            final_sale=bool(_g(ln, "final_sale", "is_final_sale", default=False)),
            kit_parts=kit,
            refunded=refunded,
            qty=int(_g(ln, "qty", "quantity", default=1) or 1),
        ))
    disp = _g(o, "open_dispute", "dispute_open", "has_open_dispute", "dispute", default=False)
    if isinstance(disp, dict):
        disp = str(_g(disp, "status", "state", default="open")).lower() in ("open", "active", "pending")
    elif isinstance(disp, str):
        disp = disp.lower() in ("open", "active", "pending", "true", "yes")
    delivered = (_date(_g(o, "delivered_at", "delivery_date", "delivered_on", "delivered"))
                 or _fuzzy_date(o, ("deliver",)))
    order = Order(
        order_id=str(_g(o, "order_id", "id", "order_number", "number", default="")),
        email=str(_g(o, "email", "customer_email", default="") or ""),
        delivered_on=delivered or date.today(),
        lines=lines,
        gift=bool(_g(o, "gift", "is_gift", "gift_order", default=False)),
        shipping_fee=ship_fee if ship_fee is not None else _amt(o, "shipping_fee", "shipping_paid", "shipping_cost", "shipping"),
        dispute_open=bool(disp),
        shipping_refunded=ship_ref if ship_ref is not None else _amt(o, "shipping_refunded", default="0"),
        customer_id=str(_g(o, "customer_id", default="") or (o.get("customer") if isinstance(o.get("customer"), str) else "") or ""),
        shipping_line_id=ship_id,
    )
    order.delivered_known = delivered is not None  # DEFAULT: unknown delivery date -> a person decides
    return order


def fetched_keys(order) -> list[str]:
    return [f for f in ("order_id", "email", "delivered_on", "gift", "shipping_fee", "dispute_open", "customer_id")
            if getattr(order, f, None) not in (None, "")]


def _count(raw) -> int | None:
    """Number of returns in a helpdesk_customer_returns reply. None = shape not recognised (never read as 0)."""
    if isinstance(raw, list):
        return len(raw)
    if isinstance(raw, int) and not isinstance(raw, bool):
        return raw
    if isinstance(raw, dict):
        ints = {k: v for k, v in raw.items() if isinstance(v, int) and not isinstance(v, bool) and "day" not in k.lower()}
        for k in ("count", "total", "returns_count", "n", "returns"):
            if k in ints:
                return ints[k]
        for k in ints:
            if "count" in k.lower() or "return" in k.lower() or "total" in k.lower():
                return ints[k]
        for k in ("returns", "items", "results", "tickets"):
            if isinstance(raw.get(k), (list, dict)):
                return len(raw[k])
        lists = [v for v in raw.values() if isinstance(v, list)]
        if len(lists) == 1:
            return len(lists[0])
    return None


def _orders_list(raw) -> list[dict]:
    if isinstance(raw, list):
        return raw
    if isinstance(raw, dict):
        for k in ("orders", "results", "items", "data"):
            if isinstance(raw.get(k), list):
                return raw[k]
        for k in ("order_ids", "ids"):
            if isinstance(raw.get(k), list):
                return raw[k]
        if raw.get("order_id") or raw.get("id"):
            return [raw]
    return []


def _out_of_stock(res) -> bool:
    s = json.dumps(res, default=str).lower()
    return ("out_of_stock" in s and "false" not in s.split("out_of_stock", 1)[1][:12]) or "out of stock" in s \
        or '"in_stock": false' in s or '"available": false' in s


def _not_found(e: WorldError) -> bool:
    """The world says there is no such order, as opposed to failing to look it up."""
    return bool(re.search(r"not[_ ]found|no[_ ]such|does not exist|unknown[_ ]order|order[_ ]unknown", str(e).lower()))


def _decision(p: dict) -> Decision:
    """A stored decision (Decision.to_dict) back as an object."""
    return Decision(**(p | {"actions": [Action(**a) for a in p["actions"]],
                            "fallback": _decision(p["fallback"]) if p.get("fallback") else None}))


def _refund_unsent(fb: Decision, sent: list[Action], policy: Policy) -> Decision:
    """R3 is per item: refund the items that could not be replaced, not the ones on their way."""
    fb = replace(fb, policy_version=policy.version,
                 internal_note="R3: replacement out of stock -> full refund. " + fb.internal_note)
    gone = {(a.line_id, a.part) for a in sent}
    if not gone:
        return fb
    fb.actions = [a for a in fb.actions if a.op != "refund" or (a.line_id, a.part) not in gone]
    total = sum((Decimal(a.amount) for a in fb.actions if a.op == "refund"), Decimal("0"))
    other = "the other item" if len(gone) == 1 else "the other items"
    fb.reply = (fb.reply.replace(fmt(Decimal(fb.money_total)), fmt(total), 1)
                .replace("\n\nPolicy applied", f" We're sending you a replacement for {other}.\n\nPolicy applied", 1))
    fb.internal_note += f" Replaced instead: {', '.join(sorted(a.line_id or '?' for a in sent))}; refund is {total}."
    fb.money_total, fb.needs_approval = str(total), total > policy.approval_limit
    if not fb.needs_approval:
        fb.rules = [r for r in fb.rules if r != "R10"]
        fb.reply = fb.reply.replace(", R10", "")
    return fb


TO_A_PERSON = ("Hello,\n\nThanks for your message. A member of our team is looking at your request personally and will get "
               "back to you soon.\n\nHalden Trail Support")


# ------------------------------------------------------------------ the app
class DeskApp:
    def __init__(self, policy: Policy, store: Store, world_ref):
        self.policy = policy
        self.version = policy.version
        self.store = store
        self._world_ref = world_ref  # callable -> World (app token); swapped if a change order brings new tokens

    @property
    def world(self) -> World:
        return self._world_ref()

    def health(self) -> dict:
        """Readiness: the decision function gives the expected E1/E2 answers under this version."""
        from .desk import Line as L, Order as O, Ticket as T
        d0 = date(2026, 11, 28)
        o = O("H1", "h@example.com", d0, [L("L1", "Rain jacket", Decimal("180"))])
        d = decide(T("health", "tags still on, want my money back", date(2026, 12, 11)), o, 0, self.policy)
        ok = d.money_total == "172.00" and d.needs_approval == (Decimal("172") > self.policy.approval_limit)
        return {"version": self.version, "ok": ok, "approval_limit": str(self.policy.approval_limit)}

    # -------------------------------------------------------------- entry
    async def handle(self, kind: str, payload: dict, request_id: str, virtual_now: str | None) -> dict:
        k = (kind or "").lower()
        if k.startswith("approval"):
            return await self.on_approval(payload, request_id)
        if k.startswith("ticket") or "ticket" in payload or "ticket_id" in payload:
            return await self.on_ticket(k, payload, request_id, virtual_now)
        self.store.event("delivery.unhandled_kind", kind=kind, request_id=request_id, payload=payload)
        return {"status": "handled", "summary": f"No action for delivery kind {kind!r} (logged)."}

    # -------------------------------------------------------------- tickets
    async def on_ticket(self, kind, payload, request_id, virtual_now):
        raw_t, tid, followup, work = self._job(kind, payload, request_id)
        lock = _ticket_locks.setdefault(tid, asyncio.Lock())
        async with lock:
            prior = self.store.ticket(tid) if tid else None
            if prior and not followup:
                return {"status": "handled" if prior["status"] != "deferred" else "deferred",
                        "summary": f"Ticket {tid} already handled (request {prior['request_id']}, v{prior['version']}): "
                                   f"{prior['summary']} No new action."}
            why, d = self.store.get(f"refused:{work}"), None
            if not why:
                try:
                    # A retry carries out the first decision. Deciding again would read an order that our own refund
                    # has already changed, and tell the customer the wrong amount.
                    saved = self.store.get(f"plan:{work}")
                    if saved:
                        opened = date.fromisoformat(saved["ticket"]["opened_on"])
                        ticket, d = Ticket(**(saved["ticket"] | {"opened_on": opened})), _decision(saved["decision"])
                    else:
                        ticket, d = await self._read_and_decide(tid, raw_t, payload, virtual_now)
                        self._save_plan(work, ticket, d)
                    tid = ticket.ticket_id
                    result = await self.execute(ticket, d, work)
                except WorldError as e:
                    if not e.refused or not tid:
                        raise  # an outage: the same delivery runs again
                    why = str(e)
            if why:
                result = await self._hand_over(tid, work, why)
            self.store.set_ticket(tid, "handoff" if why else d.outcome, result["status"], result["summary"], self.version, request_id)
            return result

    @staticmethod
    def _job(kind: str, payload: dict, request_id: str) -> tuple[dict, str, bool, str]:
        """The ticket in a delivery, and the key its plan is kept under: one per ticket, and one per later message on it."""
        raw_t = payload.get("ticket") if isinstance(payload.get("ticket"), dict) else payload
        tid = str(_g(raw_t, "ticket_id", "id", default="") or payload.get("ticket_id") or "")
        followup = kind not in ("ticket.created", "ticket", "ticket.new", "")
        return raw_t, tid, followup, f"{tid}:{request_id}" if followup or not tid else tid

    def _save_plan(self, work: str, t: Ticket, d: Decision):
        """`paid`: payments to other tickets that this decision already knew of, per action. Kept when the fallback is saved."""
        paid = (self.store.get(f"plan:{work}") or {}).get("paid") or {
            a.key: self._paid_to_others(a, t.ticket_id) for a in d.actions + (d.fallback.actions if d.fallback else [])}
        self.store.put(f"plan:{work}", {"decision": d.to_dict(), "ticket": asdict(t) | {"opened_on": str(t.opened_on)}, "paid": paid})

    def _paid_to_others(self, a: Action, tid: str) -> int:
        line = self.store.get(f"shipline:{a.order_id}") if a.line_id == "shipping" else a.line_id
        return self.store.paid_to_others(a.order_id, line, tid)

    async def give_up(self, kind: str, payload: dict, request_id: str, error: str) -> dict | None:
        """Last resort after the background retries: nobody else will look at this ticket, so a person must."""
        k = (kind or "").lower()
        _, tid, followup, work = self._job(k, payload, request_id)
        if not tid or k.startswith("approval"):  # a pending approval stays with the poller
            return None
        async with _ticket_locks.setdefault(tid, asyncio.Lock()):
            ap = self.store.approval_for_ticket(tid)
            if (self.store.ticket(tid) and not followup) or (ap and ap["state"] == "pending"):
                return None  # finished meanwhile, or the approval will finish it
            result = await self._hand_over(tid, work, error, refusal=False)
            self.store.set_ticket(tid, "handoff", result["status"], result["summary"], self.version, request_id)
            return result

    async def _hand_over(self, tid: str, work: str, why: str, refusal: bool = True) -> dict:
        """DEFAULT: the client's systems refused a step of the plan -> stop, tell the customer, give it to a person.
        A refusal is remembered first, so that a retry does not try the plan again. After an outage it is remembered
        only just before the customer is told: if that fails too, the ticket can still be worked when it is sent again."""
        if refusal:
            self.store.put(f"refused:{work}", why)
        self.store.event("ticket.handed_over", ticket_id=tid, why=why[:500])
        done = self.store.money_for_ticket(tid)
        await self._note(tid, f"[v{self.version}] DEFAULT: could not finish this ticket, handed to a person. Reason: {why[:600]}. "
                              f"Already done: {'; '.join(done) if done else 'no money moved, nothing sent'} (amounts in "
                              f"{'cents' if MONEY_UNIT == 'cents' else 'dollars'}).", "refused")
        self.store.put(f"refused:{work}", why)
        await self._reply(tid, TO_A_PERSON, "refused", must=False)
        await self._status(tid, "with_person", "refused")
        return {"status": "handled", "summary": f"{tid}: handoff (a system refused the action); with_person."}

    async def _read_and_decide(self, tid, raw_t, payload, virtual_now) -> tuple[Ticket, Decision]:
        """Only the world's own "no" (e.refused) counts as an answer here. Any other failure is raised, so that no
        decision is made, and kept, from something we could not read."""
        fetched = None
        if tid:
            try:
                fetched = await self.world.call("helpdesk_get_ticket", {"ticket_id": tid})
            except WorldError as e:
                if not e.refused:
                    raise
        ticket = norm_ticket(fetched or raw_t, virtual_now)
        if not ticket.ticket_id:
            ticket.ticket_id = tid
        if not ticket.body and isinstance(raw_t, dict):
            ticket.body = str(_g(raw_t, "body", "message", "text", default=""))
        if tid and not ticket.text.strip():  # never decide on an unread ticket: retry instead
            raise WorldError(f"ticket {tid} has no readable text", transient=True)
        if not ticket.order_ref and payload.get("order_id"):  # empty when the customer gave none
            ticket.order_ref = str(payload["order_id"])
        order, lookup_error = await self.find_order(ticket)
        if order:
            # Credit goes to the person who wrote in: on a gift order that is the recipient, not the buyer (R8).
            self.store.put(f"customer:{ticket.ticket_id}", ticket.customer_id or order.customer_id or ticket.customer_email or order.email)
            self.store.put(f"shipline:{order.order_id}", order.shipping_line_id)
        returns, returns_error = 0, "the order and the ticket name no customer"
        who = ticket.customer_id or (order.customer_id if order else "") or ticket.customer_email or (order.email if order else "")
        if who:
            try:
                raw_ret = await self.world.call("helpdesk_customer_returns", {"customer": who, "days": 90})
                n = _count(raw_ret)
                returns, returns_error = n or 0, ""
                if n is None:
                    self.store.event("returns.unknown_shape", ticket_id=ticket.ticket_id, reply=raw_ret)
                    returns_error = "the returns count could not be read"
            except WorldError as e:
                if not e.refused:
                    raise
                returns_error = f"the returns check failed: {str(e)[:200]}"
        if order is not None:
            self.store.event("order.shape", order_id=order.order_id, keys=sorted(fetched_keys(order)),
                             delivered_known=getattr(order, "delivered_known", True))
        if order is not None and not getattr(order, "delivered_known", True):
            return ticket, self._unchecked(ticket, "the order record has no delivery date, so the return windows "
                                                   "(R1/R2) cannot be checked")
        d = decide(ticket, order, returns, self.policy)
        if order is None and lookup_error and d.outcome == "ask":  # do not tell them we found no order
            return ticket, self._unchecked(ticket, f"the order could not be looked up ({lookup_error})")
        if returns_error and d.actions:  # no money without knowing whether R11 (more than 3 returns) applies
            return ticket, self._unchecked(ticket, f"{returns_error}, so R11 cannot be checked")
        return ticket, d

    def _unchecked(self, t: Ticket, why: str) -> Decision:
        """DEFAULT: a fact the policy needs is missing -> no money, a person decides."""
        return Decision(outcome="handoff", rules=["R11"], status="with_person",
                        reply=_reply(t, "Thanks for your message. A member of our team will look at this order "
                                        "personally and get back to you soon."),
                        internal_note=f"DEFAULT: {why}; no money moved, handed to a person.",
                        policy_version=self.policy.version)

    async def find_order(self, t: Ticket) -> tuple[Order | None, str]:
        """R9: order number, else orders matching the customer's email. Also says why a lookup failed: an order we
        could not read is not the same as no order."""
        error = ""
        ref = t.order_ref or find_order_ref(t.text)
        if ref:
            try:
                o = norm_order(await self.world.call("payments_get_order", {"order_id": ref}))
                if o.lines:
                    return o, ""
            except WorldError as e:
                if not e.refused:
                    raise
                if not _not_found(e):
                    error = str(e)[:200]
        who = t.customer_id or t.customer_email
        if not who:
            return None, error
        try:
            found = _orders_list(await self.world.call("payments_find_orders", {"email": who}))
        except WorldError as e:
            if not e.refused:
                raise
            return None, error or ("" if _not_found(e) else str(e)[:200])
        if not found:
            return None, error
        cands = []
        for f in found:
            oid = f if isinstance(f, str) else _g(f, "order_id", "id", "order_number")
            full = f
            if isinstance(f, str) or not (_g(f, "lines", "items")):
                try:
                    full = await self.world.call("payments_get_order", {"order_id": oid})
                except WorldError as e:
                    if not e.refused:
                        raise
                    if not _not_found(e):
                        return None, str(e)[:200]  # the unread one may be the order they mean
                    continue
            cands.append(norm_order(full))
        if error:  # they named an order we could not read: another order of theirs is not it
            return next((o for o in cands if o.order_id == ref), None), error
        if len(cands) == 1:
            return cands[0], ""
        from .desk import select_items
        named = [o for o in cands if select_items(o, t.text) and not (len(o.lines) == 1 and not
                 any(w in t.text.lower() for w in o.lines[0].name.lower().split() if len(w) > 3))]
        return (named[0] if len(named) == 1 else None), ""  # DEFAULT: ambiguous -> ask (R9)

    # -------------------------------------------------------------- execution
    async def execute(self, t: Ticket, d: Decision, work: str) -> dict:
        tid = t.ticket_id
        known = self.store.get(f"plan:{work}")["paid"]
        for a in d.actions:  # R6: the planned amount is too much if another ticket was paid for the same line since
            if a.op in ("refund", "credit") and self.store.money_done(a.key) is None and self._paid_to_others(a, tid) != known[a.key]:
                raise WorldError("another ticket was paid for the same item or shipping meanwhile", refused=True)
        decided_under = POLICIES.get(d.policy_version) or self.policy  # a saved plan may come from the version before
        note = f"[v{decided_under.version}] {d.internal_note} Rules: {', '.join(d.rules)}. Trace: {json.dumps(d.trace, default=str)[:1500]}"
        if d.outcome in ("handoff", "ask", "offer", "decline"):
            await self._note(tid, note, "decision")
            await self._reply(tid, d.reply, "decision")
            await self._status(tid, d.status, "decision")
            return {"status": "handled", "summary": f"{tid}: {d.outcome} ({', '.join(d.rules)}); {d.status}."}

        if d.outcome == "replacement":
            rep_actions = [a for a in d.actions if a.op == "replacement"]
            sent = [a for a in rep_actions if not _out_of_stock(await self._money(a, tid))]
            if len(sent) < len(rep_actions):
                if d.fallback is None:
                    raise WorldError("replacement out of stock and the plan has no refund instead", refused=True)
                fb = _refund_unsent(d.fallback, sent, decided_under)
                self._save_plan(work, t, fb)  # a retry must not find stock again and send both
                return await self.execute(t, fb, work)
            for a in d.actions:
                if a.op == "label":
                    await self._money(a, tid)
            await self._note(tid, note, "decision")
            await self._reply(tid, d.reply, "decision")
            await self._status(tid, d.status, "decision")
            return {"status": "handled", "summary": f"{tid}: replacement + free label ({', '.join(d.rules)}); solved."}

        if d.needs_approval:
            akey = idem_key(tid, None, "approval")
            summary = (f"Ticket {tid}: {d.outcome} {fmt(Decimal(d.money_total))} on order "
                       f"{d.actions[0].order_id if d.actions else '?'} ({', '.join(d.rules)}). Over {fmt(decided_under.approval_limit)} limit (R10).")
            res = await self.world.call("teamchat_request_approval", {
                "channel": APPROVAL_CHANNEL, "amount": to_world(d.money_total), "reason": summary,
                "subject": tid, "idempotency_key": akey})
            aid = str(_g(res, "approval_id", "id", default=akey) if isinstance(res, dict) else res or akey)
            self.store.add_approval(aid, tid, {"decision": d.to_dict(), "ticket": t.__dict__ | {"opened_on": str(t.opened_on)}},
                                    self.version)
            await self._note(tid, note + f" Approval requested: {aid}.", "approval")
            return {"status": "deferred",
                    "summary": f"{tid}: {d.outcome} {fmt(Decimal(d.money_total))} waits for approval {aid} in {APPROVAL_CHANNEL} (R10)."}

        for a in d.actions:
            await self._money(a, tid)
        await self._note(tid, note, "decision")
        await self._reply(tid, d.reply, "decision")
        await self._status(tid, d.status, "decision")
        return {"status": "handled", "summary": f"{tid}: {d.outcome} {fmt(Decimal(d.money_total))} ({', '.join(d.rules)}); {d.status}."}

    # -------------------------------------------------------------- approvals
    async def on_approval(self, payload: dict, request_id: str) -> dict:
        p = payload.get("approval") if isinstance(payload.get("approval"), dict) else payload
        if isinstance(p.get("data"), dict):  # webhook envelope {"type", "timestamp", "data"}
            p = p["data"]
        aid = str(_g(p, "approval_id", "id", default=""))
        event_id = _g(payload, "event_id", default=_g(p, "event_id"))
        ap = self.store.approval(aid) if aid else None
        if ap is None and _g(p, "ticket_id", "subject"):
            ap = self.store.approval_for_ticket(str(_g(p, "ticket_id", "subject")))
        if ap is None:
            self.store.event("approval.unknown", approval_id=aid, payload=payload)
            return {"status": "handled", "summary": f"Approval {aid} not known to this desk; no action."}
        tid = ap["ticket_id"]
        lock = _ticket_locks.setdefault(tid, asyncio.Lock())
        async with lock:
            ap = self.store.approval(ap["approval_id"])
            if ap["state"] != "pending":
                return {"status": "handled",
                        "summary": f"Approval {ap['approval_id']} already {ap['state']} (event {ap['decided_event']}); "
                                   f"duplicate event {event_id} ignored, no money moved."}
            raw_dec = str(_g(p, "decision", "status", "outcome", "result", default="")).lower()
            approved = _g(p, "approved")
            ok = approved is True or raw_dec in ("approved", "approve", "yes", "accepted", "granted")
            if not ok and approved is not False and raw_dec not in ("rejected", "reject", "denied", "declined", "no", "refused"):
                self.store.event("approval.undecided", approval_id=ap["approval_id"], payload=payload)
                return {"status": "deferred", "summary": f"Approval {ap['approval_id']} has no decision yet ({raw_dec!r}); no action."}
            work = f"approval:{ap['approval_id']}"
            why = self.store.get(f"refused:{work}")
            if not why:
                try:
                    return await self._decided(ap, ok, raw_dec, event_id, request_id)
                except WorldError as e:
                    if not e.refused:
                        raise  # an outage: the webhook or the poller comes again
                    why = f"approval {ap['approval_id']} was {'approved' if ok else 'rejected'}, then: {e}"
            result = await self._hand_over(tid, work, why)
            self.store.set_approval(ap["approval_id"], "handed_over", event_id)
            self.store.set_ticket(tid, "handoff", "handled", result["summary"], self.version, request_id)
            return result

    async def _decided(self, ap: dict, ok: bool, raw_dec: str, event_id, request_id: str) -> dict:
        tid, plan = ap["ticket_id"], ap["plan"]["decision"]
        if ok:
            for a in plan["actions"]:
                await self._money(Action(**a), tid)
            body = plan["reply"]
            await self._note(tid, f"[v{self.version}] Approval {ap['approval_id']} approved (event {event_id}). "
                                  f"Executed plan decided under v{ap['version']}: {plan['internal_note']}", "approved")
            await self._reply(tid, body, "final")
            await self._status(tid, "solved", "final")
            self.store.set_approval(ap["approval_id"], "approved", event_id)
            summary = f"{tid}: approval {ap['approval_id']} approved; {plan['outcome']} ${plan['money_total']} done ({', '.join(plan['rules'])}); solved."
            self.store.set_ticket(tid, plan["outcome"], "handled", summary, self.version, request_id)
            return {"status": "handled", "summary": summary}
        # DEFAULT: rejected -> no money; hand to a person with a short reply.
        await self._note(tid, f"[v{self.version}] Approval {ap['approval_id']} rejected ({raw_dec}); no refund. Handed to a person.", "rejected")
        await self._reply(tid, "Hello,\n\nOur team has reviewed your request and a member of staff will follow up with you directly "
                               "(policy R10).\n\nHalden Trail Support", "final")
        await self._status(tid, "with_person", "final")
        self.store.set_approval(ap["approval_id"], "rejected", event_id)
        summary = f"{tid}: approval {ap['approval_id']} rejected; no money moved; with_person."
        self.store.set_ticket(tid, "rejected", "handled", summary, self.version, request_id)
        return {"status": "handled", "summary": summary}

    async def poll_approvals(self) -> int:
        """Backup for a lost approval webhook: read each pending approval; on_approval acts at most once."""
        n = 0
        for aid in self.store.pending_approvals():
            try:
                res = await self.world.call("teamchat_get_approval", {"approval_id": aid}, retries=1)
                p = _unwrap(res, "approval", "data")
                dec = str(_g(p, "decision", "status", "state", "outcome", default="")).lower() if isinstance(p, dict) else ""
                if dec in ("approved", "rejected", "denied", "declined"):
                    r = await self.on_approval({"approval_id": aid, "decision": dec, "event_id": f"poll-{aid}"}, f"poll-{aid}")
                    self.store.event("approval.polled", approval_id=aid, decision=dec, result=r)
                    n += 1
            except Exception as e:  # one bad approval must not keep the others waiting
                self.store.event("approval.poll_error", approval_id=aid, error=f"{type(e).__name__}: {str(e)[:300]}")
        return n

    # -------------------------------------------------------------- world calls
    async def _money(self, a: Action, tid: str):
        done = self.store.money_done(a.key)
        if done is not None:
            return done
        args = {"order_id": a.order_id, "idempotency_key": a.key}
        if a.op in ("refund", "credit"):
            args["amount"] = to_world(a.amount)
        if a.op == "credit":
            args["customer"] = self.store.get(f"customer:{tid}") or ""
        tool = {"refund": "payments_refund", "credit": "payments_credit", "exchange": "payments_exchange",
                "replacement": "payments_replacement", "label": "payments_label"}[a.op]
        if a.line_id and a.line_id != "shipping":
            args["line_id"] = a.line_id
        if a.line_id == "shipping":
            props = self.world.props(self.world.resolve(tool) or tool)
            ship_flag = next((p for p in props if "shipping" in p), None)
            if ship_flag:
                args[ship_flag] = True if props[ship_flag].get("type") == "boolean" else a.amount
            else:
                args["line_id"] = self.store.get(f"shipline:{a.order_id}") or "shipping"
        if a.op == "label":
            args["free"] = a.free
        if a.op in ("refund", "credit"):
            args["reason"] = f"Ticket {tid} ({a.note or a.op})"
        if a.part:
            args["part"] = a.part
        try:
            res = await self.world.call(tool, args)
        except WorldError as e:
            if a.op == "replacement" and not e.transient and "out_of_stock" in str(e).lower():
                res = {"out_of_stock": True, "refused": str(e)[:300]}  # R3 fallback: refund instead
                self.store.event("replacement.out_of_stock", ticket_id=tid, order_id=a.order_id, line_id=a.line_id)
                return res  # not recorded as done: nothing was sent
            raise
        self.store.money_record(a.key, a.op, tid, args, res, self.version)
        return res

    async def _helpdesk(self, tool, tid, args, must):
        """must: without this step the customer is left hanging, so a refusal goes to a person. A refused note or status
        is logged and the rest goes on: the money and the reply are already right."""
        try:
            await self.world.call(tool, {"ticket_id": tid, **args})
        except WorldError as e:
            if must or not e.refused:
                raise
            self.store.event("helpdesk.refused", ticket_id=tid, tool=tool, error=str(e)[:300])

    async def _reply(self, tid, body, stage, must=True):
        await self._helpdesk("helpdesk_reply", tid, {"body": body, "idempotency_key": idem_key(tid, None, f"reply-{stage}")}, must)

    async def _note(self, tid, body, stage):
        await self._helpdesk("helpdesk_note", tid, {"body": body[:4000], "idempotency_key": idem_key(tid, None, f"note-{stage}")}, False)

    async def _status(self, tid, status, stage):
        await self._helpdesk("helpdesk_set_status", tid, {"status": status,
                                                          "idempotency_key": idem_key(tid, None, f"status-{stage}-{status}")}, False)
