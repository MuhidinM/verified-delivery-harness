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
from datetime import date, datetime
from decimal import Decimal

from harness.store import Store
from harness.world import MONEY_UNIT, World, WorldError

from .desk import Action, Decision, KitPart, Line, Order, Ticket, _reply, decide, fmt, idem_key
from .intent import find_order_ref
from .policy import Policy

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
        raw_t = payload.get("ticket") if isinstance(payload.get("ticket"), dict) else payload
        tid = str(_g(raw_t, "ticket_id", "id", default="") or payload.get("ticket_id") or "")
        lock = _ticket_locks.setdefault(tid, asyncio.Lock())
        async with lock:
            prior = self.store.ticket(tid) if tid else None
            followup = kind not in ("ticket.created", "ticket", "ticket.new", "")
            if prior and not followup:
                return {"status": "handled" if prior["status"] != "deferred" else "deferred",
                        "summary": f"Ticket {tid} already handled (request {prior['request_id']}, v{prior['version']}): "
                                   f"{prior['summary']} No new action."}
            fetched = None
            if tid:
                try:
                    fetched = await self.world.call("helpdesk_get_ticket", {"ticket_id": tid})
                except WorldError as e:
                    if e.transient:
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
            order = await self.find_order(ticket)
            if order:
                # Credit goes to the person who wrote in: on a gift order that is the recipient, not the buyer (R8).
                self.store.put(f"customer:{order.order_id}", ticket.customer_id or order.customer_id or ticket.customer_email or order.email)
                self.store.put(f"shipline:{order.order_id}", order.shipping_line_id)
            returns = 0
            who = ticket.customer_id or (order.customer_id if order else "") or ticket.customer_email or (order.email if order else "")
            if who:
                try:
                    raw_ret = await self.world.call("helpdesk_customer_returns", {"customer": who, "days": 90})
                    n = _count(raw_ret)
                    if n is None:
                        self.store.event("returns.unknown_shape", ticket_id=ticket.ticket_id, reply=raw_ret)
                    returns = n or 0
                except WorldError as e:
                    if e.transient:
                        raise
            if order is not None:
                self.store.event("order.shape", order_id=order.order_id, keys=sorted(fetched_keys(order)),
                                 delivered_known=getattr(order, "delivered_known", True))
            if order is not None and not getattr(order, "delivered_known", True):
                d = Decision(outcome="handoff", rules=["R11"], status="with_person",
                             reply=_reply(ticket, "Thanks for your message. A member of our team will look at this order "
                                                  "personally and get back to you soon."),
                             internal_note="DEFAULT: the order record has no delivery date, so the return windows "
                                           "(R1/R2) cannot be checked; no money moved, handed to a person.",
                             policy_version=self.policy.version)
            else:
                d = decide(ticket, order, returns, self.policy)
            result = await self.execute(ticket, d, request_id)
            self.store.set_ticket(ticket.ticket_id, d.outcome, result["status"], result["summary"], self.version, request_id)
            return result

    async def find_order(self, t: Ticket) -> Order | None:
        """R9: order number, else orders matching the customer's email."""
        ref = t.order_ref or find_order_ref(t.text)
        if ref:
            try:
                o = norm_order(await self.world.call("payments_get_order", {"order_id": ref}))
                if o.lines:
                    return o
            except WorldError as e:
                if e.transient:
                    raise
        who = t.customer_id or t.customer_email
        if not who:
            return None
        try:
            found = _orders_list(await self.world.call("payments_find_orders", {"email": who}))
        except WorldError as e:
            if e.transient:
                raise
            return None
        if not found:
            return None
        cands = []
        for f in found:
            oid = f if isinstance(f, str) else _g(f, "order_id", "id", "order_number")
            full = f
            if isinstance(f, str) or not (_g(f, "lines", "items")):
                try:
                    full = await self.world.call("payments_get_order", {"order_id": oid})
                except WorldError as e:
                    if e.transient:
                        raise
                    continue
            cands.append(norm_order(full))
        if len(cands) == 1:
            return cands[0]
        from .desk import select_items
        named = [o for o in cands if select_items(o, t.text) and not (len(o.lines) == 1 and not
                 any(w in t.text.lower() for w in o.lines[0].name.lower().split() if len(w) > 3))]
        return named[0] if len(named) == 1 else None  # DEFAULT: ambiguous -> ask (R9)

    # -------------------------------------------------------------- execution
    async def execute(self, t: Ticket, d: Decision, request_id: str) -> dict:
        tid = t.ticket_id
        note = f"[v{self.version}] {d.internal_note} Rules: {', '.join(d.rules)}. Trace: {json.dumps(d.trace, default=str)[:1500]}"
        if d.outcome in ("handoff", "ask", "offer", "decline"):
            await self._note(tid, note, "decision")
            await self._reply(tid, d.reply, "decision")
            await self._status(tid, d.status, "decision")
            return {"status": "handled", "summary": f"{tid}: {d.outcome} ({', '.join(d.rules)}); {d.status}."}

        if d.outcome == "replacement":
            rep_actions = [a for a in d.actions if a.op == "replacement"]
            oos = False
            for a in rep_actions:
                res = await self._money(a, tid)
                oos = oos or _out_of_stock(res)
            if oos and d.fallback is not None:
                fb = d.fallback
                fb.internal_note = "R3: replacement out of stock -> full refund. " + fb.internal_note
                return await self.execute(t, fb, request_id)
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
                       f"{d.actions[0].order_id if d.actions else '?'} ({', '.join(d.rules)}). Over {fmt(self.policy.approval_limit)} limit (R10).")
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
            plan = ap["plan"]["decision"]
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
            res = await self.world.call("teamchat_get_approval", {"approval_id": aid}, retries=1)
            p = _unwrap(res, "approval", "data")
            dec = str(_g(p, "decision", "status", "state", "outcome", default="")).lower() if isinstance(p, dict) else ""
            if dec in ("approved", "rejected", "denied", "declined"):
                r = await self.on_approval({"approval_id": aid, "decision": dec, "event_id": f"poll-{aid}"}, f"poll-{aid}")
                self.store.event("approval.polled", approval_id=aid, decision=dec, result=r)
                n += 1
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
            args["customer"] = self.store.get(f"customer:{a.order_id}") or ""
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

    async def _reply(self, tid, body, stage):
        await self.world.call("helpdesk_reply", {"ticket_id": tid, "body": body,
                                                 "idempotency_key": idem_key(tid, None, f"reply-{stage}")})

    async def _note(self, tid, body, stage):
        await self.world.call("helpdesk_note", {"ticket_id": tid, "body": body[:4000],
                                                "idempotency_key": idem_key(tid, None, f"note-{stage}")})

    async def _status(self, tid, status, stage):
        await self.world.call("helpdesk_set_status", {"ticket_id": tid, "status": status,
                                                      "idempotency_key": idem_key(tid, None, f"status-{stage}-{status}")})
