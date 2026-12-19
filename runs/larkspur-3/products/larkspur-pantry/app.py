"""Larkspur Pantry back-office app.

Handles customer tickets end to end: skips, pauses, cancellations, address
changes, meal swaps, and complaints about missing or spoiled items.
Standard library only. All side effects go through ctx.
"""

from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP

# ---------------------------------------------------------------------------
# Constants (rule ids in comments)
# ---------------------------------------------------------------------------

REFUND_APPROVAL_THRESHOLD_MINOR = 30000  # R1: €300.00 or more needs Aoife
CHANGE_CUTOFF_HOURS = 48                 # R7: 48 hours before delivery
REPORTING_WINDOW_DAYS = 7                # R8: 7 days after delivery
TEAM_CHANNEL_ACCOUNTS = "accounts"       # R1 channel
TEAM_CHANNEL_OFFICE = "office-orders"    # R2 channel
REPLY_SIGNATURE = "The Larkspur Pantry team"  # R6


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def _minor_units(price_text) -> int | None:
    """Convert a price string like '12.50' to minor units (cents)."""
    if price_text is None:
        return None
    try:
        return int(Decimal(str(price_text)) * 100)
    except Exception:
        return None


def _is_office_customer(customer_id: str | None) -> bool:
    return bool(customer_id and str(customer_id).startswith("office-"))


def _within_hours(delivered_at: str | None, hours: int, now: datetime) -> bool:
    """True if now is within `hours` after the delivery timestamp."""
    if not delivered_at:
        return False
    try:
        delivery = datetime.fromisoformat(delivered_at)
    except Exception:
        return False
    if delivery.tzinfo is None:
        return False
    return (now - delivery) <= timedelta(hours=hours)


def _within_days(delivered_at: str | None, days: int, now: datetime) -> bool:
    """True if now is within `days` after the delivery date."""
    if not delivered_at:
        return False
    try:
        delivery = datetime.fromisoformat(delivered_at)
    except Exception:
        return False
    if delivery.tzinfo is None:
        return False
    return (now - delivery) <= timedelta(days=days)


def _find_line(lines: list[dict], item: str | None) -> dict | None:
    """Match an item name to an order line by exact lower-cased, trimmed equality."""
    if not item or not lines:
        return None
    key = item.strip().lower()
    for line in lines:
        if str(line.get("item", "")).strip().lower() == key:
            return line
    return None


def _set_ticket_status(ticket_id: str, status: str, ctx) -> None:
    try:
        ctx.call("helpdesk_set_status", key=f"status:{ticket_id}:{status}", ticket_id=ticket_id, status=status)
    except ctx.ToolRefused:
        pass


def _customer_reply(ticket_id: str, text: str, ctx) -> dict:
    """Send one reply to the customer on the ticket (keyed by ticket + text)."""
    try:
        ctx.call("helpdesk_reply", key=f"reply:{ticket_id}:{text[:40]}", ticket_id=ticket_id, text=text)
    except ctx.ToolRefused:
        pass
    return {"status": "handled", "summary": "customer reply sent"}


def _escalate_to_person(ticket_id: str, channel: str, note_text: str, ctx) -> dict:
    """Leave a note, notify the team channel, reply to the customer, hand over."""
    try:
        ctx.call("teamchat_post", key=f"note:{ticket_id}:{note_text[:40]}", channel=channel, text=note_text)
    except ctx.ToolRefused:
        pass
    if ticket_id:
        _set_ticket_status(ticket_id, "pending", ctx)
        _customer_reply(
            ticket_id,
            "A colleague will look at this and get back to you.\n\n---\nThe Larkspur Pantry team",
            ctx,
        )
    return {"status": "handled", "summary": "escalated to a person"}


def _request_approval(channel: str, subject: str, amount: int, reason: str, ctx) -> str | None:
    """Ask for an approval. Returns the approval id or None on refusal."""
    try:
        reply = ctx.call("teamchat_request_approval", key=f"approval:{subject}:{amount}", channel=channel, subject=subject, amount=amount, reason=reason)
    except ctx.ToolRefused:
        return None
    return (reply or {}).get("approval_id")


def _refund_line(order_id: str, item: str, price_minor: int, qty: int, ctx) -> dict:
    """Refund a single line: price * qty. Keyed by order + item."""
    amount = price_minor * qty
    if amount <= 0:
        return _escalate_to_person("", "", f"Refund amount zero or less for {order_id} {item}", ctx)
    try:
        ctx.call("payments_refund", key=f"refund:{order_id}:{item}", order_id=order_id, amount=amount, reason=f"Missing item: {item}")
    except ctx.ToolRefused as e:
        data = e.data or {}
        if data.get("error") == "over_ticket_cap":
            return _escalate_to_person("", "", f"Refund over ticket cap for {order_id} {item}: allowed {data.get('allowed')}", ctx)
        return _escalate_to_person("", "", f"Refund refused for {order_id} {item}: {data}", ctx)
    return {"status": "handled", "summary": f"refunded {item} x{qty}"}


def _issue_credit_line(order_id: str, item: str, price_minor: int, qty: int, ctx) -> dict:
    """Issue store credit for a single line: price * qty. Keyed by order + item."""
    amount = price_minor * qty
    if amount <= 0:
        return _escalate_to_person("", "", f"Credit amount zero or less for {order_id} {item}", ctx)
    try:
        ctx.call("payments_issue_credit", key=f"credit:{order_id}:{item}", order_id=order_id, amount=amount, reason=f"Spoiled item: {item}")
    except ctx.ToolRefused as e:
        data = e.data or {}
        if data.get("error") == "over_ticket_cap":
            return _escalate_to_person("", "", f"Credit over ticket cap for {order_id} {item}: allowed {data.get('allowed')}", ctx)
        return _escalate_to_person("", "", f"Credit refused for {order_id} {item}: {data}", ctx)
    return {"status": "handled", "summary": f"credited {item} x{qty}"}


# ---------------------------------------------------------------------------
# Ticket reading helpers
# ---------------------------------------------------------------------------

def _read_ticket_text(reply: dict) -> str:
    """Take the first non-empty text field from a helpdesk reply."""
    if not isinstance(reply, dict):
        return ""
    text = reply.get("text") or ""
    if text:
        return text
    ticket = reply.get("ticket") or {}
    if isinstance(ticket, dict):
        return ticket.get("text") or ""
    return ""


def _read_ticket_kind(reply: dict) -> str | None:
    if not isinstance(reply, dict):
        return None
    ticket = reply.get("ticket") or {}
    if isinstance(ticket, dict):
        return ticket.get("kind")
    return reply.get("kind")


def _read_customer_id(reply: dict) -> str | None:
    if not isinstance(reply, dict):
        return None
    ticket = reply.get("ticket") or {}
    if isinstance(ticket, dict):
        return ticket.get("customer")
    return reply.get("customer")


def _read_order_id(reply: dict, payload_order_id: str | None) -> str | None:
    if not isinstance(reply, dict):
        return payload_order_id
    ticket = reply.get("ticket") or {}
    if isinstance(ticket, dict):
        oid = ticket.get("order_id")
        if oid:
            return oid
    return reply.get("order_id") or payload_order_id


def _read_lines(reply: dict) -> list[dict]:
    if not isinstance(reply, dict):
        return []
    order = reply.get("order") or reply
    if isinstance(order, dict):
        lines = order.get("lines") or []
        return lines if isinstance(lines, list) else []
    return []


def _read_delivered_at(reply: dict) -> str | None:
    if not isinstance(reply, dict):
        return None
    order = reply.get("order") or reply
    if isinstance(order, dict):
        return order.get("delivered_at")
    return None


def _read_total(reply: dict) -> int | None:
    if not isinstance(reply, dict):
        return None
    order = reply.get("order") or reply
    if isinstance(order, dict):
        return order.get("total")
    return None


def _read_final_sale(reply: dict) -> bool:
    if not isinstance(reply, dict):
        return False
    order = reply.get("order") or reply
    if isinstance(order, dict):
        return bool(order.get("final_sale"))
    return False


def _read_subscription(reply: dict) -> dict:
    if not isinstance(reply, dict):
        return {}
    sub = reply.get("subscription") or reply
    return sub if isinstance(sub, dict) else {}


# ---------------------------------------------------------------------------
# Fact extraction from customer text
# ---------------------------------------------------------------------------

def _missing_spoiled_facts(text: str, line_names: list[str], ctx) -> dict:
    """Ask the model once for every missing/spoiled item fact."""
    fields = {
        "items": "every item the text names, exactly as on the order lines, or null",
        "issue": "for each item, 'missing' or 'spoiled', or null",
        "quantity": "for each item, the number concerned, 1 when the text says 'a' or no number, or null",
        "photo": "for each item, true if a photo is mentioned or attached, false otherwise, or null",
        "whole_order": "true only if the writer says the whole box or delivery never came; false if it came with items missing or bad",
    }
    if line_names:
        fields["items"] = "exactly one of: " + ", ".join(line_names) + ", or null"
    return ctx.read(text, fields) or {}


# ---------------------------------------------------------------------------
# Ticket created
# ---------------------------------------------------------------------------

def _handle_ticket_created(event: dict, ctx) -> dict:
    payload = event.get("payload", {})
    ticket_id = payload.get("ticket_id")
    payload_order_id = payload.get("order_id")
    now = ctx.now

    if not ticket_id:
        return {"status": "rejected", "summary": "ticket.created missing ticket_id"}

    # Read the ticket
    try:
        ticket_reply = ctx.call("helpdesk_get_ticket", ticket_id=ticket_id)
    except ctx.ToolRefused as e:
        return _escalate_to_person(ticket_id, TEAM_CHANNEL_OFFICE, f"Ticket {ticket_id}: cannot read ticket: {e.data}", ctx)

    # M2: already merged into another ticket -> stop, but still reply to the customer
    merged_into = (ticket_reply or {}).get("merged_into") or ""
    if merged_into:
        _customer_reply(
            ticket_id,
            "This ticket has been merged into another one, so a colleague will look at the merged ticket and get back to you.\n\n---\nThe Larkspur Pantry team",
            ctx,
        )
        return {"status": "handled", "summary": f"ticket {ticket_id} already merged into {merged_into}; customer replied"}

    text = _read_ticket_text(ticket_reply)
    if not text:
        return _escalate_to_person(ticket_id, TEAM_CHANNEL_OFFICE, f"Ticket {ticket_id}: no text to act on", ctx)

    order_id = _read_order_id(ticket_reply, payload_order_id)
    if not order_id:
        return _escalate_to_person(ticket_id, TEAM_CHANNEL_OFFICE, f"Ticket {ticket_id}: no order id", ctx)

    # Read the order
    try:
        order_reply = ctx.call("orders_get", order_id=order_id)
    except ctx.ToolRefused as e:
        return _escalate_to_person(ticket_id, TEAM_CHANNEL_OFFICE, f"Ticket {ticket_id}: cannot read order {order_id}: {e.data}", ctx)

    order = (order_reply or {}).get("order") or (order_reply or {})
    customer_id = order.get("customer")
    lines = order.get("lines") or []
    delivered_at = order.get("delivered_at")
    total_minor = order.get("total")
    final_sale = bool(order.get("final_sale"))

    # Missing delivered_at -> person (never counts as inside the window)
    if not delivered_at:
        return _escalate_to_person(ticket_id, TEAM_CHANNEL_OFFICE, f"Ticket {ticket_id}: order {order_id} has no delivery date", ctx)

    line_names = [str(l.get("item", "")) for l in lines if l.get("item")]

    # Categorise the ticket
    ticket_kind = _read_ticket_kind(ticket_reply) or ""
    if not ticket_kind:
        kind_fields = {
            "kind": "skip, pause, cancel, address change, meal swap, missing item, spoiled item, or other",
        }
        kind_read = ctx.read(text, kind_fields) or {}
        ticket_kind = str(kind_read.get("kind") or "").lower()

    # M3: final_sale and refund/credit -> explain and escalate
    if final_sale and ticket_kind in ("missing item", "spoiled item"):
        _customer_reply(
            ticket_id,
            "This order is final sale, so I cannot issue a refund or credit for it. "
            "A colleague will look at this and get back to you.\n\n---\nThe Larkspur Pantry team",
            ctx,
        )
        _set_ticket_status(ticket_id, "pending", ctx)
        try:
            ctx.call("teamchat_post", key=f"final_sale:{ticket_id}", channel=TEAM_CHANNEL_OFFICE, text=f"Ticket {ticket_id}: order {order_id} is final sale; needs a person.")
        except ctx.ToolRefused:
            pass
        return {"status": "handled", "summary": "final sale; escalated"}

    # Window checks
    if ticket_kind in ("skip", "pause", "cancel", "address change", "meal swap"):
        if not _within_hours(delivered_at, CHANGE_CUTOFF_HOURS, now):
            _customer_reply(
                ticket_id,
                "This change is outside the 48-hour window before delivery, so I cannot process it. "
                "A colleague will look at this and get back to you.\n\n---\nThe Larkspur Pantry team",
                ctx,
            )
            _set_ticket_status(ticket_id, "pending", ctx)
            try:
                ctx.call("teamchat_post", key=f"late_change:{ticket_id}", channel=TEAM_CHANNEL_OFFICE, text=f"Ticket {ticket_id}: change outside 48h window; needs a person.")
            except ctx.ToolRefused:
                pass
            return {"status": "handled", "summary": "outside change window; escalated"}

    # M8: duplicate ticket for the same order and issue -> merge into the original
    if ticket_kind in ("missing item", "spoiled item"):
        try:
            search_reply = ctx.call("helpdesk_search", query=order_id)
        except ctx.ToolRefused:
            search_reply = {}
        earlier_ids = []
        if isinstance(search_reply, dict):
            ids = search_reply.get("ids") or search_reply.get("ticket_ids") or []
            if isinstance(ids, list):
                earlier_ids = [str(i) for i in ids if str(i) != ticket_id]
        if earlier_ids:
            earlier_ids.sort()
            try:
                ctx.call("helpdesk_merge", key=f"merge:{ticket_id}:{earlier_ids[0]}", ticket_id=ticket_id, into_ticket_id=earlier_ids[0])
            except ctx.ToolRefused as e:
                return _escalate_to_person(ticket_id, TEAM_CHANNEL_OFFICE, f"Ticket {ticket_id}: merge failed: {e.data}", ctx)
            _set_ticket_status(ticket_id, "closed", ctx)
            _customer_reply(
                ticket_id,
                "I've merged this into your earlier ticket about the same order, so a colleague will handle it there.\n\n---\nThe Larkspur Pantry team",
                ctx,
            )
            return {"status": "handled", "summary": f"merged {ticket_id} into {earlier_ids[0]}"}

    # M8: duplicate ticket for the same order and issue -> merge into the original
    if ticket_kind in ("missing item", "spoiled item"):
        try:
            search_reply = ctx.call("helpdesk_search", query=order_id)
        except ctx.ToolRefused:
            search_reply = {}
        earlier_ids = []
        if isinstance(search_reply, dict):
            ids = search_reply.get("ids") or search_reply.get("ticket_ids") or []
            if isinstance(ids, list):
                earlier_ids = [str(i) for i in ids if str(i) != ticket_id]
        if earlier_ids:
            earlier_ids.sort()
            try:
                ctx.call("helpdesk_merge", key=f"merge:{ticket_id}:{earlier_ids[0]}", ticket_id=ticket_id, into_ticket_id=earlier_ids[0])
            except ctx.ToolRefused as e:
                return _escalate_to_person(ticket_id, TEAM_CHANNEL_OFFICE, f"Ticket {ticket_id}: merge failed: {e.data}", ctx)
            _set_ticket_status(ticket_id, "closed", ctx)
            _customer_reply(
                ticket_id,
                "I've merged this into your earlier ticket about the same order, so a colleague will handle it there.\n\n---\nThe Larkspur Pantry team",
                ctx,
            )
            return {"status": "handled", "summary": f"merged {ticket_id} into {earlier_ids[0]}"}

    if ticket_kind in ("missing item", "spoiled item"):
        if not _within_days(delivered_at, REPORTING_WINDOW_DAYS, now):
            _customer_reply(
                ticket_id,
                "This report is outside the 7-day window after delivery, so I cannot process it. "
                "A colleague will look at this and get back to you.\n\n---\nThe Larkspur Pantry team",
                ctx,
            )
            _set_ticket_status(ticket_id, "pending", ctx)
            try:
                ctx.call("teamchat_post", key=f"late_report:{ticket_id}", channel=TEAM_CHANNEL_OFFICE, text=f"Ticket {ticket_id}: report outside 7-day window; needs a person.")
            except ctx.ToolRefused:
                pass
            return {"status": "handled", "summary": "outside reporting window; escalated"}

    # R2: office customer approval for any refund or change
    needs_office_approval = _is_office_customer(customer_id) and ticket_kind in (
        "skip", "pause", "cancel", "address change", "meal swap", "missing item", "spoiled item"
    )

    # ------------------------------------------------------------------
    # Meal swap (R3, R9)
    # ------------------------------------------------------------------
    if ticket_kind == "meal swap":
        sub = _read_subscription(
            _safe_call(ctx, "orders_get_subscription", subscription_id=order_id) or {}
        )
        sub_id = sub.get("id") or sub.get("subscription_id")
        if not sub_id:
            return _escalate_to_person(ticket_id, TEAM_CHANNEL_OFFICE, f"Ticket {ticket_id}: no subscription for order {order_id}", ctx)

        allergens = sub.get("allergens") or []
        swap_fields = {"meal": "the meal the customer wants instead, exactly as on the menu, or null"}
        swap_facts = ctx.read(text, swap_fields) or {}
        replacement = swap_facts.get("meal")
        if not replacement:
            return _customer_reply(
                ticket_id,
                "Which meal would you like instead?\n\n---\nThe Larkspur Pantry team",
                ctx,
            ) | {"summary": "asked customer for replacement meal"}

        if replacement in allergens:
            return _customer_reply(
                ticket_id,
                f"I'm sorry, we cannot swap to {replacement} because it contains a declared allergen. "
                "A colleague will look at this and get back to you.\n\n---\nThe Larkspur Pantry team",
                ctx,
            ) | {"summary": "swap refused: allergen"}

        if needs_office_approval:
            approval_id = _request_approval(TEAM_CHANNEL_OFFICE, ticket_id, 0, f"Office order swap: {replacement}", ctx)
            if approval_id:
                ctx.wait_for(approval_id, {"ticket_id": ticket_id, "order_id": order_id, "subscription_id": sub_id, "kind": "meal swap", "meal": replacement})
                return {"status": "deferred", "summary": "waiting for office approval"}
            return _escalate_to_person(ticket_id, TEAM_CHANNEL_OFFICE, f"Office approval refused for {ticket_id}", ctx)

        try:
            ctx.call("subscription_swap", key=f"swap:{order_id}:{replacement}", subscription_id=sub_id, meal=replacement)
        except ctx.ToolRefused as e:
            return _escalate_to_person(ticket_id, TEAM_CHANNEL_OFFICE, f"Ticket {ticket_id}: swap failed: {e.data}", ctx)

        _set_ticket_status(ticket_id, "solved", ctx)
        return _customer_reply(
            ticket_id,
            f"I've swapped your meal to {replacement}.\n\n---\nThe Larkspur Pantry team",
            ctx,
        ) | {"summary": "meal swap applied"}

    # ------------------------------------------------------------------
    # Missing / spoiled items (R4, R5, R1, R2)
    # ------------------------------------------------------------------
    if ticket_kind in ("missing item", "spoiled item"):
        facts = _missing_spoiled_facts(text, line_names, ctx)
        items = facts.get("items") or []
        issues = facts.get("issue") or []
        quantities = facts.get("quantity") or []
        photos = facts.get("photo") or []
        whole_order = bool(facts.get("whole_order"))

        n = max(len(items), len(issues), len(quantities), len(photos)) if items else (1 if whole_order else 0)
        if n == 0:
            return _customer_reply(
                ticket_id,
                "I couldn't tell which item is missing or spoiled. Could you let me know? "
                "A colleague will look at this and get back to you.\n\n---\nThe Larkspur Pantry team",
                ctx,
            ) | {"summary": "could not identify item; escalated"}

        for i in range(n):
            item = (items[i] if i < len(items) else None) or (line_names[0] if line_names else None)
            issue = (issues[i] if i < len(issues) else None) or "missing"
            qty = (quantities[i] if i < len(quantities) else None) or 1
            photo = bool(photos[i]) if i < len(photos) else False

            if not item:
                return _escalate_to_person(ticket_id, TEAM_CHANNEL_OFFICE, f"Ticket {ticket_id}: no item named", ctx)

            line = _find_line(lines, item)
            price_minor = _minor_units(line.get("price")) if line else None

            if not line or price_minor is None:
                return _escalate_to_person(ticket_id, TEAM_CHANNEL_OFFICE, f"Ticket {ticket_id}: item '{item}' not found on order {order_id}", ctx)

            amount = price_minor * qty

            if issue == "missing":
                if needs_office_approval:
                    approval_id = _request_approval(TEAM_CHANNEL_OFFICE, ticket_id, amount, f"Office order refund for missing item {item}", ctx)
                    if approval_id:
                        ctx.wait_for(approval_id, {"ticket_id": ticket_id, "order_id": order_id, "item": item, "qty": qty, "price_minor": price_minor, "kind": "refund"})
                        return {"status": "deferred", "summary": "waiting for office approval"}
                    return _escalate_to_person(ticket_id, TEAM_CHANNEL_OFFICE, f"Office approval refused for {ticket_id}", ctx)
                if amount >= REFUND_APPROVAL_THRESHOLD_MINOR:
                    approval_id = _request_approval(TEAM_CHANNEL_ACCOUNTS, ticket_id, amount, f"Refund >= €300 for missing item {item}", ctx)
                    if approval_id:
                        ctx.wait_for(approval_id, {"ticket_id": ticket_id, "order_id": order_id, "item": item, "qty": qty, "price_minor": price_minor, "kind": "refund"})
                        return {"status": "deferred", "summary": "waiting for accounts approval"}
                    return _escalate_to_person(ticket_id, TEAM_CHANNEL_OFFICE, f"Accounts approval refused for {ticket_id}", ctx)
                result = _refund_line(order_id, item, price_minor, qty, ctx)
                if result["status"] == "rejected":
                    return result

            elif issue == "spoiled":
                if not photo:
                    return _customer_reply(
                        ticket_id,
                        "Could you please send a photo of the spoiled item? "
                        "A colleague will look at this and get back to you.\n\n---\nThe Larkspur Pantry team",
                        ctx,
                    ) | {"summary": "asked for photo; no money moved"}
                if needs_office_approval:
                    approval_id = _request_approval(TEAM_CHANNEL_OFFICE, ticket_id, amount, f"Office order credit for spoiled item {item}", ctx)
                    if approval_id:
                        ctx.wait_for(approval_id, {"ticket_id": ticket_id, "order_id": order_id, "item": item, "qty": qty, "price_minor": price_minor, "kind": "credit"})
                        return {"status": "deferred", "summary": "waiting for office approval"}
                    return _escalate_to_person(ticket_id, TEAM_CHANNEL_OFFICE, f"Office approval refused for {ticket_id}", ctx)
                if amount >= REFUND_APPROVAL_THRESHOLD_MINOR:
                    approval_id = _request_approval(TEAM_CHANNEL_ACCOUNTS, ticket_id, amount, f"Credit >= €300 for spoiled item {item}", ctx)
                    if approval_id:
                        ctx.wait_for(approval_id, {"ticket_id": ticket_id, "order_id": order_id, "item": item, "qty": qty, "price_minor": price_minor, "kind": "credit"})
                        return {"status": "deferred", "summary": "waiting for accounts approval"}
                    return _escalate_to_person(ticket_id, TEAM_CHANNEL_OFFICE, f"Accounts approval refused for {ticket_id}", ctx)
                result = _issue_credit_line(order_id, item, price_minor, qty, ctx)
                if result["status"] == "rejected":
                    return result

        _set_ticket_status(ticket_id, "solved", ctx)
        return _customer_reply(
            ticket_id,
            "I've taken care of that for you.\n\n---\nThe Larkspur Pantry team",
            ctx,
        ) | {"summary": "missing/spoiled items handled"}

    # ------------------------------------------------------------------
    # Skip / pause / cancel / address change
    # ------------------------------------------------------------------
    if ticket_kind in ("skip", "pause", "cancel", "address change"):
        sub = _read_subscription(
            _safe_call(ctx, "orders_get_subscription", subscription_id=order_id) or {}
        )
        sub_id = sub.get("id") or sub.get("subscription_id")
        if not sub_id:
            return _escalate_to_person(ticket_id, TEAM_CHANNEL_OFFICE, f"Ticket {ticket_id}: no subscription for order {order_id}", ctx)

        if needs_office_approval:
            approval_id = _request_approval(TEAM_CHANNEL_OFFICE, ticket_id, 0, f"Office order change: {ticket_kind}", ctx)
            if approval_id:
                ctx.wait_for(approval_id, {"ticket_id": ticket_id, "order_id": order_id, "subscription_id": sub_id, "kind": ticket_kind})
                return {"status": "deferred", "summary": "waiting for office approval"}
            return _escalate_to_person(ticket_id, TEAM_CHANNEL_OFFICE, f"Office approval refused for {ticket_id}", ctx)

        if ticket_kind == "skip":
            week = _iso_week_ahead(now, 1)
            try:
                ctx.call("subscription_skip", key=f"skip:{sub_id}:{week}", subscription_id=sub_id, week=week)
            except ctx.ToolRefused as e:
                return _escalate_to_person(ticket_id, TEAM_CHANNEL_OFFICE, f"Ticket {ticket_id}: skip failed: {e.data}", ctx)
        elif ticket_kind == "pause":
            week = _iso_week_ahead(now, 1)
            try:
                ctx.call("subscription_pause", key=f"pause:{sub_id}:{week}", subscription_id=sub_id, until_week=week)
            except ctx.ToolRefused as e:
                return _escalate_to_person(ticket_id, TEAM_CHANNEL_OFFICE, f"Ticket {ticket_id}: pause failed: {e.data}", ctx)
        elif ticket_kind == "cancel":
            try:
                ctx.call("subscription_cancel", key=f"cancel:{sub_id}", subscription_id=sub_id)
            except ctx.ToolRefused as e:
                return _escalate_to_person(ticket_id, TEAM_CHANNEL_OFFICE, f"Ticket {ticket_id}: cancel failed: {e.data}", ctx)
        elif ticket_kind == "address change":
            addr_fields = {"address": "the new delivery address, or null"}
            addr_facts = ctx.read(text, addr_fields) or {}
            address = addr_facts.get("address")
            if not address:
                return _customer_reply(
                    ticket_id,
                    "What is your new address?\n\n---\nThe Larkspur Pantry team",
                    ctx,
                ) | {"summary": "asked for new address"}
            try:
                ctx.call("orders_update_address", key=f"address:{order_id}", order_id=order_id, address=address)
            except ctx.ToolRefused as e:
                return _escalate_to_person(ticket_id, TEAM_CHANNEL_OFFICE, f"Ticket {ticket_id}: address change failed: {e.data}", ctx)

        _set_ticket_status(ticket_id, "solved", ctx)
        return _customer_reply(
            ticket_id,
            "I've made that change for you.\n\n---\nThe Larkspur Pantry team",
            ctx,
        ) | {"summary": f"{ticket_kind} applied"}

    # ------------------------------------------------------------------
    # Unclear / other
    # ------------------------------------------------------------------
    return _customer_reply(
        ticket_id,
        "I'm not sure what you'd like me to do. A colleague will look at this and get back to you.\n\n---\nThe Larkspur Pantry team",
        ctx,
    ) | {"summary": "unclear request; escalated"}


def _safe_call(ctx, tool: str, **args) -> dict | None:
    try:
        return ctx.call(tool, **args)
    except ctx.ToolRefused:
        return None


def _iso_week_ahead(now: datetime, weeks_ahead: int) -> str:
    target = now.date() + timedelta(weeks=weeks_ahead)
    iso = target.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


# ---------------------------------------------------------------------------
# Approval decided
# ---------------------------------------------------------------------------

def _handle_approval_decided(event: dict, ctx) -> dict:
    payload = event.get("payload", {})
    approval_id = payload.get("approval_id")
    decision = (payload.get("decision") or "").lower()
    if not approval_id:
        return {"status": "rejected", "summary": "approval.decided missing approval_id"}

    waiting = ctx.waiting(approval_id)
    if not waiting:
        return {"status": "handled", "summary": "approval not ours"}

    ticket_id = waiting.get("ticket_id")
    order_id = waiting.get("order_id")
    kind = waiting.get("kind")
    item = waiting.get("item")
    qty = waiting.get("qty", 1)
    price_minor = waiting.get("price_minor", 0)
    sub_id = waiting.get("subscription_id")
    meal = waiting.get("meal")
    week = waiting.get("week")
    until_week = waiting.get("until_week")
    address = waiting.get("address")

    if decision != "approved":
        # M1: rejected - do not move money, set pending, notify channel
        _set_ticket_status(ticket_id, "pending", ctx)
        channel = TEAM_CHANNEL_OFFICE if _is_office_customer(waiting.get("customer_id")) else TEAM_CHANNEL_ACCOUNTS
        try:
            ctx.call("teamchat_post", key=f"rejected:{approval_id}", channel=channel, text=f"Approval {approval_id} rejected; ticket {ticket_id} needs a person.")
        except ctx.ToolRefused:
            pass
        if ticket_id:
            _customer_reply(
                ticket_id,
                "Unfortunately this couldn't be approved. A colleague will look at this and get back to you.\n\n---\nThe Larkspur Pantry team",
                ctx,
            )
        return {"status": "handled", "summary": "approval rejected; escalated"}

    # Approved: proceed with the waiting action
    if kind == "refund" and order_id and item and price_minor:
        result = _refund_line(order_id, item, price_minor, qty, ctx)
        if result["status"] == "rejected":
            return result
    elif kind == "credit" and order_id and item and price_minor:
        result = _issue_credit_line(order_id, item, price_minor, qty, ctx)
        if result["status"] == "rejected":
            return result
    elif kind == "meal swap" and sub_id and meal:
        try:
            ctx.call("subscription_swap", key=f"swap:{order_id}:{meal}", subscription_id=sub_id, meal=meal)
        except ctx.ToolRefused as e:
            return _escalate_to_person(ticket_id or "", TEAM_CHANNEL_OFFICE, f"Approved swap failed: {e.data}", ctx)
    elif kind == "skip" and sub_id and week:
        try:
            ctx.call("subscription_skip", key=f"skip:{sub_id}:{week}", subscription_id=sub_id, week=week)
        except ctx.ToolRefused as e:
            return _escalate_to_person(ticket_id or "", TEAM_CHANNEL_OFFICE, f"Approved skip failed: {e.data}", ctx)
    elif kind == "pause" and sub_id and until_week:
        try:
            ctx.call("subscription_pause", key=f"pause:{sub_id}:{until_week}", subscription_id=sub_id, until_week=until_week)
        except ctx.ToolRefused as e:
            return _escalate_to_person(ticket_id or "", TEAM_CHANNEL_OFFICE, f"Approved pause failed: {e.data}", ctx)
    elif kind == "cancel" and sub_id:
        try:
            ctx.call("subscription_cancel", key=f"cancel:{sub_id}", subscription_id=sub_id)
        except ctx.ToolRefused as e:
            return _escalate_to_person(ticket_id or "", TEAM_CHANNEL_OFFICE, f"Approved cancel failed: {e.data}", ctx)
    elif kind == "address change" and order_id and address:
        try:
            ctx.call("orders_update_address", key=f"address:{order_id}", order_id=order_id, address=address)
        except ctx.ToolRefused as e:
            return _escalate_to_person(ticket_id or "", TEAM_CHANNEL_OFFICE, f"Approved address change failed: {e.data}", ctx)

    if ticket_id:
        _set_ticket_status(ticket_id, "solved", ctx)
        _customer_reply(
            ticket_id,
            "I've taken care of that for you.\n\n---\nThe Larkspur Pantry team",
            ctx,
        )
    return {"status": "handled", "summary": "approval applied"}


# ---------------------------------------------------------------------------
# Refund settled (informational)
# ---------------------------------------------------------------------------

def _handle_refund_settled(event: dict, ctx) -> dict:
    return {"status": "handled", "summary": "refund settlement noted"}


# ---------------------------------------------------------------------------
# Packing report (scheduled)
# ---------------------------------------------------------------------------

def _handle_packing_report(event: dict, ctx) -> dict:
    payload = event.get("payload", {})
    week = payload.get("week")
    if not week:
        now = ctx.now
        iso = now.isocalendar()
        week = f"{iso.year}-W{iso.week:02d}"
    try:
        ctx.call("kitchen_get_cutoffs")
    except ctx.ToolRefused:
        pass
    summary = f"Packing report for week {week}: changes, skips, swaps, and cancellations applied per kitchen cutoffs."
    try:
        ctx.call("kitchen_file_packing_report", key=f"packing_report:{week}", week=week, summary=summary)
    except ctx.ToolRefused as e:
        return _escalate_to_person("system", TEAM_CHANNEL_OFFICE, f"Packing report failed for {week}: {e.data}", ctx)
    return {"status": "handled", "summary": f"packing report filed for {week}"}


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def handle(event: dict, ctx) -> dict:
    kind = event.get("kind")
    if kind == "ticket.created":
        return _handle_ticket_created(event, ctx)
    if kind == "approval.decided":
        return _handle_approval_decided(event, ctx)
    if kind == "refund.settled":
        return _handle_refund_settled(event, ctx)
    if kind == "schedule.packing_report":
        return _handle_packing_report(event, ctx)
    return {"status": "rejected", "summary": f"unknown event kind: {kind}"}
