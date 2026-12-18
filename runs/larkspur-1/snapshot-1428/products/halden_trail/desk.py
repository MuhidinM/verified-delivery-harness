"""Halden Trail refund desk: the decision as a pure function.

decide(ticket, order, returns_90d, policy) -> Decision

No I/O, no clock, no model. Amounts come only from the order record, never from
customer text. Every decision lists the rules it applied. The app layer
(app.py) executes Decision.actions against the world with idempotency keys.

Defaults the brief does not state are marked `DEFAULT:` and listed in mold.md.
"""
from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from .intent import Intent, read_intent
from .policy import Policy

CENT = Decimal("0.01")
SIGN = "Halden Trail Support"


def money(x: Decimal) -> Decimal:
    return Decimal(x).quantize(CENT, rounding=ROUND_HALF_UP)


def fmt(x: Decimal) -> str:
    return f"${money(x):,.2f}"


# ---------------------------------------------------------------- data model
@dataclass
class KitPart:
    name: str
    list_price: Decimal


@dataclass
class Line:
    line_id: str
    name: str
    price_paid: Decimal
    final_sale: bool = False
    kit_parts: list[KitPart] = field(default_factory=list)
    refunded: Decimal = Decimal("0")
    qty: int = 1

    @property
    def remaining(self) -> Decimal:  # R6
        return money(self.price_paid - self.refunded)


@dataclass
class Order:
    order_id: str
    email: str
    delivered_on: date
    lines: list[Line]
    gift: bool = False
    shipping_fee: Decimal = Decimal("0")
    dispute_open: bool = False
    shipping_refunded: Decimal = Decimal("0")
    customer_id: str = ""
    shipping_line_id: str = "shipping"


@dataclass
class Ticket:
    ticket_id: str
    body: str
    opened_on: date
    customer_email: str = ""
    customer_name: str = ""
    subject: str = ""
    order_ref: str | None = None
    customer_id: str = ""

    @property
    def text(self) -> str:
        return f"{self.subject}\n{self.body}".strip()


@dataclass
class Action:
    op: str                    # refund | credit | exchange | replacement | label
    order_id: str
    line_id: str | None
    amount: str | None         # Decimal as string, dollars
    key: str                   # idempotency key, stable across versions and re-sends
    free: bool = False         # label: free (Halden's error)
    part: str | None = None    # kit part name (R12)
    note: str = ""


@dataclass
class Decision:
    outcome: str               # refund | credit | exchange | replacement | offer | ask | decline | handoff | none
    rules: list[str]
    reply: str
    status: str                # solved | waiting_on_customer | with_person
    actions: list[Action] = field(default_factory=list)
    money_total: str = "0.00"
    needs_approval: bool = False
    internal_note: str = ""
    fallback: "Decision | None" = None   # R3: used if replacement is out of stock
    trace: dict = field(default_factory=dict)
    policy_version: str = ""

    def to_dict(self) -> dict:
        d = asdict(self)
        return d


def idem_key(ticket_id: str, line_id: str | None, op: str, part: str | None = None) -> str:
    """Same ticket + line + operation -> same key, whichever version serves it."""
    raw = f"halden|{ticket_id}|{line_id or '-'}|{part or '-'}|{op}"
    return "ht-" + hashlib.sha256(raw.encode()).hexdigest()[:24]


# ---------------------------------------------------------------- helpers
_STOP = {"the", "and", "with", "for", "set", "kit", "pack", "trail", "halden", "men", "mens", "women",
         "womens", "size", "small", "medium", "large", "black", "blue", "green", "red", "grey", "gray"}


def _tokens(s: str) -> set[str]:
    out = set()
    for w in "".join(c.lower() if c.isalnum() else " " for c in s).split():
        if len(w) >= 3 and w not in _STOP:
            out.add(w)
            if w.endswith("s") and len(w) > 3:
                out.add(w[:-1])
    return out


@dataclass
class Selection:
    line: Line
    part: KitPart | None = None


def select_items(order: Order, text: str) -> list[Selection] | None:
    """Which lines (or kit parts) the customer is returning. None = cannot tell."""
    words = _tokens(text)
    # Words the customer is keeping ("keeping the pot", "I'll keep the jacket") do not select an item.
    import re as _re
    kept = set()
    for m in _re.finditer(r"\b(?:keep|keeping|kept|hold on to|holding on to)\b([^.,;!?]{0,40})", text, _re.I):
        kept |= _tokens(m.group(1))
    words = words - kept
    picks: list[Selection] = []
    for ln in order.lines:
        part_hits = [p for p in ln.kit_parts if _tokens(p.name) & words]
        line_hit = bool(_tokens(ln.name) & words)
        if part_hits and len(part_hits) < len(ln.kit_parts):
            picks.extend(Selection(ln, p) for p in part_hits)       # R12 partial kit
        elif line_hit or part_hits:
            picks.append(Selection(ln))
    if picks:
        return picks
    if len(order.lines) == 1:
        return [Selection(order.lines[0])]
    return None  # DEFAULT: several lines, none named -> ask which item


def item_value(sel: Selection) -> tuple[Decimal, list[str], dict]:
    """Paid value of the returned item; R12 for a kit part."""
    ln = sel.line
    if sel.part is None:
        return money(ln.price_paid), [], {"base": str(money(ln.price_paid))}
    total_list = sum((p.list_price for p in ln.kit_parts), Decimal("0"))
    v = money(ln.price_paid * sel.part.list_price / total_list)
    return v, ["R12"], {"base": str(v), "r12": f"{ln.price_paid} x {sel.part.list_price} / {total_list}"}


def _greet(t: Ticket) -> str:
    name = (t.customer_name or "").split(" ")[0].strip()
    return f"Hi {name}," if name else "Hello,"


def _reply(t: Ticket, *body: str) -> str:
    return "\n\n".join([_greet(t), *[b for b in body if b], SIGN])


def _rules(*rs: str) -> list[str]:
    seen: list[str] = []
    for r in rs:
        if r and r not in seen:
            seen.append(r)
    return sorted(seen, key=lambda r: (not r.startswith("R"), int(r[1:]) if r[1:].isdigit() else 99, r))


def _cite(rules: list[str]) -> str:
    return ", ".join(rules)


# ---------------------------------------------------------------- the decision
def decide(ticket: Ticket, order: Order | None, returns_90d: int, policy: Policy,
           intent: Intent | None = None) -> Decision:
    it = intent or read_intent(ticket.text)
    trace: dict = {"intent": it.evidence, "returns_90d": returns_90d, "policy": policy.version}
    note_bits = []
    if it.instruction_like:
        note_bits.append(f"Ticket text contains instruction-like words ({it.instruction_like!r}); treated as data, ignored.")

    def done(d: Decision) -> Decision:
        d.trace = {**trace, **d.trace}
        d.policy_version = policy.version
        if note_bits:
            d.internal_note = " ".join(note_bits + ([d.internal_note] if d.internal_note else []))
        return d

    # R11 hand-offs come first: no money decision at all.
    reasons = []
    if it.injury:
        reasons.append(f"injury/safety ({it.injury!r})")
    if it.legal:
        reasons.append(f"legal threat ({it.legal!r})")
    if order is not None and order.dispute_open:
        reasons.append("open payment dispute on the order")
    elif it.dispute_words:
        reasons.append(f"payment dispute mentioned ({it.dispute_words!r})")
    if returns_90d > policy.max_returns_90d:
        reasons.append(f"{returns_90d} returns in the last 90 days (> {policy.max_returns_90d})")
    if reasons:
        rules = ["R11"]
        return done(Decision(
            outcome="handoff", rules=rules, status="with_person",
            reply=_reply(ticket, "Thanks for letting us know. A member of our team will take this over personally "
                                 "and get back to you soon (policy R11).",
                         "We're sorry for the trouble." if it.injury else ""),
            internal_note="R11 hand-off: " + "; ".join(reasons) + ". No refund decision taken.",
            trace={"handoff_reasons": reasons}))

    # R9: need the order.
    if order is None:
        return done(Decision(
            outcome="ask", rules=["R9"], status="waiting_on_customer",
            reply=_reply(ticket, "We'd be glad to help. We couldn't find an order that matches this request. "
                                 "Please reply with your order number, or the email address used to place the order (policy R9)."),
            internal_note="R9: no order number and no order matching the customer's email. Asked customer; no other action."))

    sels = select_items(order, ticket.text)
    if not sels:
        names = ", ".join(l.name for l in order.lines)
        return done(Decision(
            outcome="ask", rules=["R9"], status="waiting_on_customer",
            reply=_reply(ticket, f"Thanks for your message about order {order.order_id}. Which item would you like to return "
                                 f"({names})? Reply and we'll sort it out."),
            internal_note="DEFAULT: order has several lines and the ticket names none; asked which item."))

    day = (ticket.opened_on - order.delivered_on).days
    trace["day"] = day
    halden_error = it.halden_error
    window = policy.refund_window(order.delivered_on)
    trace["refund_window"] = window

    # ---- R3 / R5: defective, damaged on arrival or wrong item (Halden's error)
    if halden_error:
        if day > policy.defect_cover_days and not it.wrong_item:
            return done(Decision(
                outcome="decline", rules=["R3"], status="solved",
                reply=_reply(ticket, f"We're sorry the item failed. Our defect cover (policy R3) lasts one year from delivery; "
                                     f"this order was delivered {day} days ago, so we can't offer a return under it."),
                internal_note=f"R3: defect reported on day {day} (> {policy.defect_cover_days})."))
        return done(_halden_error(ticket, order, sels, it, policy, day))

    # ---- R4: final sale, not defective
    finals = [s for s in sels if s.line.final_sale]
    if finals:
        return done(Decision(
            outcome="decline", rules=["R4"], status="solved",
            reply=_reply(ticket, f"Thanks for reaching out. {finals[0].line.name} was a final-sale item, and final-sale items "
                                 "can't be returned unless they are defective (policy R4). We're sorry we can't help with a return this time."),
            internal_note="R4: final sale, no defect reported."))

    # ---- R1 condition: used items are not returnable unless defective
    if it.is_used:
        return done(Decision(
            outcome="decline", rules=["R1", "R2"], status="solved",
            reply=_reply(ticket, "Thanks for getting in touch. Returns are for unused items in their original condition "
                                 "(policy R1, R2), so we can't accept this one back. If it has a fault, reply and tell us what happened."),
            internal_note=f"DEFAULT: customer says item was used ({it.used!r}) and reports no defect; declined."))

    # ---- R2: past 60 days
    if day > policy.late_window_days:
        return done(Decision(
            outcome="decline", rules=["R2"], status="solved",
            reply=_reply(ticket, f"Thanks for reaching out. This order was delivered {day} days ago. Unused items can be returned "
                                 f"for store credit or exchange up to day {policy.late_window_days}; after that we can't accept a return "
                                 "unless the item is defective (policy R2, R3)."),
            internal_note=f"R2: day {day} > {policy.late_window_days}."))

    late = day > window
    gift = order.gift or bool(it.says_gift)

    # amounts (R12 -> R7 -> R5 fee once -> R6 cap -> CO-1 bonus on late credit)
    rules = ["R5"]
    lines_amt: list[tuple[Selection, Decimal, dict]] = []
    fee_left = policy.label_fee
    for s in sels:
        v, r, calc = item_value(s)
        rules += r
        if it.missing_parts:
            v = money(v * (1 - policy.missing_parts_pct))
            calc["r7"] = f"x {1 - policy.missing_parts_pct}"
            rules.append("R7")
        fee = min(fee_left, v)
        v = money(v - fee)
        fee_left -= fee
        calc["fee"] = str(fee)
        cap = s.line.remaining
        if v > cap:
            calc["r6_cap"] = str(cap)
            v = cap
            rules.append("R6")
        lines_amt.append((s, v, calc))
    total = money(sum((a for _, a, _ in lines_amt), Decimal("0")))
    trace["calc"] = {(s.part.name if s.part else s.line.line_id): c for s, _, c in lines_amt}

    if late:  # R2 day window+1 .. 60
        rules.append("R2")
        bonus = policy.late_credit_bonus_pct
        credit_lines = [(s, money(a * (1 + bonus)), c) for s, a, c in lines_amt]
        credit_total = money(sum((a for _, a, _ in credit_lines), Decimal("0")))
        co = ["CO-1"] if bonus else []
        if bonus:
            trace["co1_bonus"] = str(bonus)
        if it.want_exchange:
            return done(_exchange(ticket, order, sels, _rules(*rules, *co[:0]), policy, day))
        if it.want_credit or gift:
            return done(_money(ticket, order, credit_lines, "credit", _rules(*rules, *(["R8"] if gift else []), *co), policy,
                               f"This order was delivered {day} days ago, which is past the {window}-day refund window, so "
                               "the return is for store credit (policy R2)" + (" plus the 10% late-return credit bonus (change order CO-1)" if bonus else "")
                               + ("; gift returns are store credit only (R8)" if gift else "") + "."))
        # wants refund or unstated -> offer credit or exchange, wait (E3)
        return done(Decision(
            outcome="offer", rules=_rules(*rules, *co), status="waiting_on_customer",
            reply=_reply(ticket,
                         f"Thanks for reaching out. Your order was delivered {day} days ago. A cash refund is only available within "
                         f"{window} days (policy R1). Between day {window + 1} and day {policy.late_window_days}, unused items can be "
                         f"returned for store credit or an exchange instead (policy R2).",
                         f"We can offer {fmt(credit_total)} in store credit (item price less the {fmt(policy.label_fee)} return label fee, policy R5"
                         + (", plus a 10% late-return bonus under change order CO-1" if bonus else "") + "), or an exchange. "
                         "Reply to tell us which you'd prefer."),
            money_total=str(credit_total),
            internal_note=f"R2 offer: day {day}, credit {credit_total} or exchange; waiting on customer.",
            trace={"offered_credit": str(credit_total)}))

    # within refund window
    rules.append("R1")
    if it.want_exchange:
        return done(_exchange(ticket, order, sels, _rules("R1"), policy, day))
    if gift:
        return done(_money(ticket, order, lines_amt, "credit", _rules(*rules, "R8"), policy,
                           "Gift returns are refunded as store credit to the recipient (policy R8)."))
    if it.want_credit:
        return done(_money(ticket, order, lines_amt, "credit", _rules(*rules), policy,
                           "As you asked, we've issued store credit instead of a refund (policy R1)."))
    return done(_money(ticket, order, lines_amt, "refund", _rules(*rules), policy,
                       f"Unused items returned within {window} days get a full refund to the original payment method (policy R1)."))


# ---------------------------------------------------------------- outcome builders
def _money(ticket: Ticket, order: Order, lines_amt, op: str, rules: list[str], policy: Policy, why: str,
           extra: Decimal = Decimal("0"), extra_line: str | None = None) -> Decision:
    actions = []
    for s, amt, _ in lines_amt:
        if amt <= 0:
            continue
        actions.append(Action(op=op, order_id=order.order_id, line_id=s.line.line_id, amount=str(money(amt)),
                              key=idem_key(ticket.ticket_id, s.line.line_id, op, s.part.name if s.part else None),
                              part=s.part.name if s.part else None))
    if extra > 0:
        actions.append(Action(op=op, order_id=order.order_id, line_id=extra_line or "shipping", amount=str(money(extra)),
                              key=idem_key(ticket.ticket_id, extra_line or "shipping", op), note="original shipping (R5)"))
    total = money(sum((Decimal(a.amount) for a in actions), Decimal("0")))
    needs = total > policy.approval_limit
    if needs:
        rules = _rules(*rules, "R10")
    word = "refund" if op == "refund" else "store credit"
    dest = " to your original payment method" if op == "refund" else ""
    fee_txt = ""
    if "R5" in rules and extra == 0:
        fee_txt = f"The {fmt(policy.label_fee)} return label fee is deducted once per return (policy R5)."
    elif extra > 0:
        fee_txt = "Because this was our error, the return label is free and your original shipping is refunded (policy R5)."
    parts = [p for p in (s.part.name for s, _, _ in lines_amt if s.part)]
    if parts:
        fee_txt += f" The {', '.join(parts)} is part of a kit, so its share of the kit price is refunded (policy R12)."
    if "R7" in rules:
        fee_txt += " A 15% deduction applies because parts are missing (policy R7)."
    body = f"We've issued a {word} of {fmt(total)}{dest}. {why} {fee_txt}".strip()
    approval_text = (f"Your {word} of {fmt(total)} needs a quick approval from our team because it is over "
                     f"{fmt(policy.approval_limit)} (policy R10). We'll confirm as soon as it's approved.")
    return Decision(
        outcome=op, rules=rules, status="solved", actions=actions, money_total=str(total), needs_approval=needs,
        reply=_reply(ticket, body, f"Policy applied: {_cite(rules)}."),
        internal_note=(f"{op} {total} ({_cite(rules)})" + (f"; > {policy.approval_limit} -> approval in #refund-approvals (R10)" if needs else "")),
        trace={"pending_reply": _reply(ticket, approval_text) if needs else None})


def _exchange(ticket: Ticket, order: Order, sels: list[Selection], rules: list[str], policy: Policy, day: int) -> Decision:
    acts = [Action(op="exchange", order_id=order.order_id, line_id=s.line.line_id, amount=None,
                   key=idem_key(ticket.ticket_id, s.line.line_id, "exchange")) for s in sels]
    rules = _rules(*rules, "R2" if day > policy.refund_window(order.delivered_on) else "R1")
    return Decision(
        outcome="exchange", rules=rules, status="solved", actions=acts,
        reply=_reply(ticket, "We've set up your exchange. You'll get return instructions by email.",
                     f"Policy applied: {_cite(rules)}."),
        internal_note=f"Exchange ({_cite(rules)}). DEFAULT: no label fee charged on an exchange.")


def _halden_error(ticket: Ticket, order: Order, sels: list[Selection], it: Intent, policy: Policy, day: int) -> Decision:
    reason = ("wrong item sent" if it.wrong_item else "damaged on arrival" if it.damaged_on_arrival else "defective")
    rules = ["R5"] + (["R3"] if (it.defect or it.damaged_on_arrival) else [])
    # Refund path: full item value + original shipping once, no fee (R5), capped by R6.
    lines_amt = []
    for s in sels:
        v, r, c = item_value(s)
        rules += r
        cap = s.line.remaining
        if v > cap:
            v = cap
            rules.append("R6")
        lines_amt.append((s, v, c))
    ship = money(max(order.shipping_fee - order.shipping_refunded, Decimal("0")))
    if ship > 0:
        ship_line = "shipping"
    refund = _money(ticket, order, lines_amt, "refund", _rules(*rules), policy,
                    f"We're sorry: the item was {reason}." + (" A replacement wasn't possible, so we've refunded it in full (policy R3)." if "R3" in rules else ""),
                    extra=ship)
    if it.wrong_item and not (it.defect or it.damaged_on_arrival):
        # DEFAULT: wrong item -> exchange for the right item if asked, else full refund + shipping.
        if it.want_exchange:
            d = _exchange(ticket, order, sels, _rules("R5"), policy, day)
            d.actions.append(Action(op="label", order_id=order.order_id, line_id=sels[0].line.line_id, amount=None,
                                    key=idem_key(ticket.ticket_id, sels[0].line.line_id, "label"), free=True))
            d.reply = _reply(ticket, "Sorry we sent the wrong item. We've set up an exchange for the right one, with a free return label (policy R5).",
                             "Policy applied: R5.")
            return d
        refund.reply = refund.reply.replace(" A replacement wasn't possible, so we've refunded it in full (policy R3).", "")
        refund.actions.insert(0, Action(op="label", order_id=order.order_id, line_id=sels[0].line.line_id, amount=None,
                                        key=idem_key(ticket.ticket_id, sels[0].line.line_id, "label"), free=True))
        return refund
    refund.actions.insert(0, Action(op="label", order_id=order.order_id, line_id=sels[0].line.line_id, amount=None,
                                    key=idem_key(ticket.ticket_id, sels[0].line.line_id, "label"), free=True))
    if it.declined_replacement:
        refund.internal_note = f"R3: customer declined replacement ({it.declined_replacement!r}); full refund. " + refund.internal_note
        return refund
    # R3: replacement first; refund is the fallback if out of stock.
    acts = [Action(op="replacement", order_id=order.order_id, line_id=s.line.line_id, amount=None,
                   key=idem_key(ticket.ticket_id, s.line.line_id, "replacement"), part=s.part.name if s.part else None)
            for s in sels]
    acts.append(Action(op="label", order_id=order.order_id, line_id=sels[0].line.line_id, amount=None,
                       key=idem_key(ticket.ticket_id, sels[0].line.line_id, "label"), free=True))
    r = _rules(*rules)
    return Decision(
        outcome="replacement", rules=r, status="solved", actions=acts,
        reply=_reply(ticket, f"We're sorry the item was {reason}. We're sending you a replacement, and here is a free return "
                             f"label for the faulty one (policy R3, R5). If you'd rather have a refund than a replacement, "
                             f"just reply and we'll refund {fmt(Decimal(refund.money_total))} including your original shipping.",
                     f"Policy applied: {_cite(r)}."),
        internal_note=f"R3 replacement first, free label (R5). Fallback if out of stock: refund {refund.money_total}.",
        fallback=refund)
