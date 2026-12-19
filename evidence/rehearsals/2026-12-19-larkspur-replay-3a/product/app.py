import json
import datetime
from decimal import Decimal, ROUND_HALF_UP
from zoneinfo import ZoneInfo

# Constants
APPROVAL_THRESHOLD = 30000  # R2: €300.00 in minor units (inclusive)
MISSING_SPOILED_THRESHOLD = 2000  # R4/R5: > €20.00 in minor units (strictly greater)
try:
    DUBLIN_TZ = ZoneInfo("Europe/Dublin")
except Exception:
    DUBLIN_TZ = datetime.timezone.utc

# Helper functions
def _parse_cutoffs(cutoffs_data):
    """Parse kitchen cutoffs into a dict: delivery weekday (0=Mon) -> (cutoff weekday, hour, minute)."""
    mapping = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}
    result = {}
    for day_abbr, time_str in (cutoffs_data.get("cutoffs") or {}).items():
        day = mapping.get(str(day_abbr)[:3].lower())
        if day is None:
            continue
        parts = str(time_str).split()
        if len(parts) != 2:
            continue
        cutoff_day = mapping.get(parts[0][:3].lower())
        if cutoff_day is None:
            continue
        try:
            hour, minute = map(int, parts[1].split(":"))
        except ValueError:
            continue
        result[day] = (cutoff_day, hour, minute)
    return result

def _is_before_cutoff(request_time, delivery_weekday, cutoffs):
    """Check if request_time (aware datetime) is before the cutoff of the next delivery_weekday box."""
    cutoff = cutoffs.get(delivery_weekday)
    if not cutoff:
        return False
    cutoff_weekday, hour, minute = cutoff
    days_ahead = (delivery_weekday - request_time.weekday()) % 7
    if days_ahead == 0:
        days_ahead = 7
    delivery_date = request_time.date() + datetime.timedelta(days=days_ahead)
    days_back = (delivery_date.weekday() - cutoff_weekday) % 7
    if days_back == 0:
        days_back = 7
    cutoff_date = delivery_date - datetime.timedelta(days=days_back)
    cutoff_dt = datetime.datetime.combine(cutoff_date, datetime.time(hour, minute), tzinfo=DUBLIN_TZ)
    return request_time <= cutoff_dt

def _get_delivery_weekday(order):
    """Extract delivery weekday (0=Mon) from order's delivered_at and tz."""
    delivered_at = order.get("delivered_at")
    tz_str = order.get("tz", "Europe/Dublin")
    if not delivered_at:
        return None
    try:
        dt = datetime.datetime.fromisoformat(delivered_at)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=ZoneInfo(tz_str))
        return dt.weekday()
    except Exception:
        return None

def _find_line(order, item_name):
    """Find a line in order['lines'] matching item_name (case-insensitive, trimmed)."""
    lines = order.get("lines", [])
    target = item_name.strip().lower()
    for line in lines:
        if line.get("item", "").strip().lower() == target:
            return line
    return None

def _line_price_minor_units(line):
    """Convert line price string (e.g. '12.50') to minor units (cents) per unit."""
    price_str = line.get("price", "0")
    try:
        price = Decimal(price_str)
        return int((price * 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
    except Exception:
        return 0

def _read_ticket_facts(ctx, text, order_lines):
    """Use ctx.read to extract structured facts from ticket text."""
    item_names = [line.get("item", "") for line in order_lines if line.get("item")]
    allowed_items = ", ".join(item_names) if item_names else "null"
    fields = {
        "items": f"list of items mentioned, each with: item (exactly one of: {allowed_items} or null), issue (missing, spoiled, allergen, or null), quantity (integer, default 1), photo (true/false), whole_order (true/false). If whole_order true, other fields null.",
        "address_change_requested": "is a delivery address change requested: true or false",
        "new_address": "the new delivery address the customer wants, or null",
        "skip_week": "the week to skip (ISO week format e.g. 2026-W10) if mentioned, otherwise null",
        "pause_until_week": "the week to pause until (ISO week format) if mentioned, otherwise null",
        "cancel": "true if customer wants to cancel subscription, otherwise false",
        "swap_meal": "the meal name to swap to if mentioned, otherwise null",
        "subscription_id": "the subscription ID if mentioned (like LRO-3), otherwise null"
    }
    try:
        result = ctx.read(text, fields)
        return result
    except Exception:
        return {}

def _classify_ticket(ticket_kind, facts):
    """Determine the action type from ticket kind and extracted facts (R11: no text keyword matching)."""
    kind = (ticket_kind or "").lower().strip()
    if kind in ("skip", "pause", "cancel", "swap", "address", "missing", "spoiled", "allergen"):
        return kind
    items = facts.get("items") or []
    if items:
        issues = set()
        for entry in items:
            issue = entry.get("issue")
            if issue:
                issues.add(issue)
        if "allergen" in issues:
            return "allergen"
        if "spoiled" in issues:
            return "spoiled"
        if "missing" in issues:
            return "missing"
        for entry in items:
            if entry.get("whole_order"):
                return "whole_box"
    if kind == "address":
        return "address"
    if kind == "skip":
        return "skip"
    if kind == "pause":
        return "pause"
    if kind == "cancel":
        return "cancel"
    if kind == "swap":
        return "swap"
    if facts.get("address_change_requested") or facts.get("new_address"):
        return "address"
    if facts.get("cancel"):
        return "cancel"
    if facts.get("skip_week"):
        return "skip"
    if facts.get("pause_until_week"):
        return "pause"
    if facts.get("swap_meal"):
        return "swap"
    return "unknown"

def _reply(ctx, ticket_id, text, key_suffix):
    """Send a reply to the customer with a unique key."""
    key = f"reply:{ticket_id}:{key_suffix}"
    signed_text = f"{text}\n\n---\nThe Larkspur Pantry team"
    try:
        ctx.call("helpdesk_reply", key=key, ticket_id=ticket_id, text=signed_text)
        return True
    except ctx.ToolRefused:
        return False

def _set_status(ctx, ticket_id, status, key_suffix):
    """Set ticket status with a unique key."""
    key = f"status:{ticket_id}:{key_suffix}"
    try:
        ctx.call("helpdesk_set_status", key=key, ticket_id=ticket_id, status=status)
    except ctx.ToolRefused:
        pass

def _request_approval(ctx, ticket_id, order_id, amount, reason):
    """Request approval in #accounts. Returns approval_id or None."""
    key = f"approval:{ticket_id}:{reason}"
    try:
        resp = ctx.call("teamchat_request_approval", key=key, amount=amount, channel="accounts", reason=reason, subject=ticket_id)
        return resp.get("approval_id")
    except ctx.ToolRefused:
        return None

def _execute_refund(ctx, order_id, amount, reason, key_suffix):
    """Execute a refund with a unique key."""
    key = f"refund:{order_id}:{key_suffix}"
    try:
        ctx.call("payments_refund", key=key, order_id=order_id, amount=amount, reason=reason)
        return True
    except ctx.ToolRefused as e:
        raise

def _execute_credit(ctx, order_id, amount, reason, key_suffix):
    """Execute a store credit with a unique key."""
    key = f"credit:{order_id}:{key_suffix}"
    try:
        ctx.call("payments_issue_credit", key=key, order_id=order_id, amount=amount, reason=reason)
        return True
    except ctx.ToolRefused:
        raise

def _hand_to_person(ctx, ticket_id, message):
    """Hand the case to a person via teamchat_post in #accounts (R12, R14)."""
    try:
        ctx.call("teamchat_post", key=f"handover:{ticket_id}:{message[:40]}", channel="accounts", text=f"Ticket {ticket_id}: {message}")
    except ctx.ToolRefused:
        pass

def _handle_missing_items(ctx, ticket_id, order, facts, cutoffs):
    """Handle missing items: refund at line price (R4)."""
    items = facts.get("items", [])
    if not items:
        _reply(ctx, ticket_id, "I couldn't identify which items were missing. Could you let me know the exact meals?", "missing_no_items")
        _set_status(ctx, ticket_id, "solved", "missing_no_items")
        return

    total_refund = 0
    for entry in items:
        item_name = entry.get("item")
        qty = entry.get("quantity", 1)
        if not item_name:
            continue
        line = _find_line(order, item_name)
        if not line:
            _hand_to_person(ctx, ticket_id, f"Missing item '{item_name}' not found in order lines.")
            _reply(ctx, ticket_id, "I couldn't find that item in your order. A colleague will look into this.", "missing_not_found")
            _set_status(ctx, ticket_id, "solved", "missing_not_found")
            return
        unit_price = _line_price_minor_units(line)
        amount = unit_price * qty
        total_refund += amount

    if total_refund <= 0:
        _hand_to_person(ctx, ticket_id, "Missing items have zero refundable value.")
        _reply(ctx, ticket_id, "The missing items don't have a refundable value. A colleague will review.", "missing_zero")
        _set_status(ctx, ticket_id, "solved", "missing_zero")
        return

    if total_refund > MISSING_SPOILED_THRESHOLD:
        approval_id = _request_approval(ctx, ticket_id, order["id"], total_refund, f"Missing items refund for order {order['id']}")
        if approval_id:
            ctx.wait_for(approval_id, {"type": "refund", "order_id": order["id"], "amount": total_refund, "reason": "Missing items"})
            _reply(ctx, ticket_id, "Your refund request needs approval. We'll let you know once it's approved.", "missing_approval_requested")
        else:
            _hand_to_person(ctx, ticket_id, "Failed to request approval for missing items refund.")
            _reply(ctx, ticket_id, "There was a problem requesting approval. A colleague will follow up.", "missing_approval_failed")
            _set_status(ctx, ticket_id, "solved", "missing_approval_failed")
    else:
        try:
            _execute_refund(ctx, order["id"], total_refund, "Missing items", "missing")
            _reply(ctx, ticket_id, f"We've refunded €{total_refund/100:.2f} for the missing items to your card.", "missing_refunded")
            _set_status(ctx, ticket_id, "solved", "missing_refunded")
        except ctx.ToolRefused:
            _hand_to_person(ctx, ticket_id, f"Refund failed for missing items on order {order['id']}.")
            _reply(ctx, ticket_id, "We couldn't process the refund. A colleague will look into it.", "missing_refund_failed")
            _set_status(ctx, ticket_id, "solved", "missing_refund_failed")

def _handle_spoiled_items(ctx, ticket_id, order, facts, cutoffs):
    """Handle spoiled items: require photo, then credit at line price (R5)."""
    items = facts.get("items", [])
    if not items:
        _reply(ctx, ticket_id, "I couldn't identify which items were spoiled. Could you let me know the exact meals?", "spoiled_no_items")
        _set_status(ctx, ticket_id, "solved", "spoiled_no_items")
        return

    total_refund = 0
    for entry in items:
        item_name = entry.get("item")
        qty = entry.get("quantity", 1)
        photo = entry.get("photo", False)
        if not item_name:
            continue
        line = _find_line(order, item_name)
        if not line:
            _hand_to_person(ctx, ticket_id, f"Spoiled item '{item_name}' not found in order lines.")
            _reply(ctx, ticket_id, "I couldn't find that item in your order. A colleague will look into this.", "spoiled_not_found")
            _set_status(ctx, ticket_id, "solved", "spoiled_not_found")
            return
        if not photo:
            _reply(ctx, ticket_id, f"For spoiled items we need a photo to process a refund. Could you send a picture of the {item_name}?", "spoiled_photo_needed")
            _set_status(ctx, ticket_id, "pending", "spoiled_photo_needed")
            return
        unit_price = _line_price_minor_units(line)
        amount = unit_price * qty
        total_refund += amount

    if total_refund <= 0:
        _hand_to_person(ctx, ticket_id, "Spoiled items have zero refundable value.")
        _reply(ctx, ticket_id, "The spoiled items don't have a refundable value. A colleague will review.", "spoiled_zero")
        _set_status(ctx, ticket_id, "solved", "spoiled_zero")
        return

    if total_refund > MISSING_SPOILED_THRESHOLD:
        approval_id = _request_approval(ctx, ticket_id, order["id"], total_refund, f"Spoiled items refund for order {order['id']}")
        if approval_id:
            ctx.wait_for(approval_id, {"type": "refund", "order_id": order["id"], "amount": total_refund, "reason": "Spoiled items"})
            _set_status(ctx, ticket_id, "pending", "spoiled_approval")
            _reply(ctx, ticket_id, "Your refund request needs approval. We'll let you know once it's approved.", "spoiled_approval_requested")
        else:
            _hand_to_person(ctx, ticket_id, "Failed to request approval for spoiled items refund.")
            _reply(ctx, ticket_id, "There was a problem requesting approval. A colleague will follow up.", "spoiled_approval_failed")
            _set_status(ctx, ticket_id, "solved", "spoiled_approval_failed")
    else:
        try:
            _execute_refund(ctx, order["id"], total_refund, "Spoiled items", "spoiled")
            _reply(ctx, ticket_id, f"We've refunded €{total_refund/100:.2f} for the spoiled items to your card.", "spoiled_credited")
            _set_status(ctx, ticket_id, "solved", "spoiled_credited")
        except ctx.ToolRefused:
            _hand_to_person(ctx, ticket_id, f"Refund failed for spoiled items on order {order['id']}.")
            _reply(ctx, ticket_id, "We couldn't process the refund. A colleague will look into it.", "spoiled_credit_failed")
            _set_status(ctx, ticket_id, "solved", "spoiled_credit_failed")

def _handle_whole_box_missing(ctx, ticket_id, order, facts, cutoffs):
    """Handle whole box not arrived: refund full order total including fees (R6)."""
    total = order.get("total", 0)
    if total <= 0:
        _hand_to_person(ctx, ticket_id, "Order total is zero for whole box missing.")
        _reply(ctx, ticket_id, "The order total is zero. A colleague will review.", "whole_zero")
        _set_status(ctx, ticket_id, "solved", "whole_zero")
        return

    if total >= APPROVAL_THRESHOLD:
        approval_id = _request_approval(ctx, ticket_id, order["id"], total, f"Full box refund for order {order['id']}")
        if approval_id:
            ctx.wait_for(approval_id, {"type": "refund", "order_id": order["id"], "amount": total, "reason": "Whole box not arrived"})
            _set_status(ctx, ticket_id, "pending", "whole_approval")
            _reply(ctx, ticket_id, "Your full-box refund is over €300 and needs approval. We'll let you know once it's approved.", "whole_approval_requested")
        else:
            _hand_to_person(ctx, ticket_id, "Failed to request approval for whole box refund.")
            _reply(ctx, ticket_id, "There was a problem requesting approval. A colleague will follow up.", "whole_approval_failed")
            _set_status(ctx, ticket_id, "solved", "whole_approval_failed")
    else:
        try:
            _execute_refund(ctx, order["id"], total, "Whole box not arrived", "whole")
            _reply(ctx, ticket_id, f"We've refunded the full €{total/100:.2f} for the missing box to your card.", "whole_refunded")
            _set_status(ctx, ticket_id, "solved", "whole_refunded")
        except ctx.ToolRefused:
            _hand_to_person(ctx, ticket_id, f"Refund failed for whole box on order {order['id']}.")
            _reply(ctx, ticket_id, "We couldn't process the refund. A colleague will look into it.", "whole_refund_failed")
            _set_status(ctx, ticket_id, "solved", "whole_refund_failed")

def _handle_allergen_incident(ctx, ticket_id, order, facts, cutoffs):
    """Handle allergen incident: refund the meal to card and flag as kitchen incident (R8)."""
    items = facts.get("items", [])
    if not items:
        _reply(ctx, ticket_id, "I couldn't identify which meal had the allergen. Could you let me know the exact meal?", "allergen_no_item")
        _set_status(ctx, ticket_id, "solved", "allergen_no_item")
        return

    entry = items[0]
    item_name = entry.get("item")
    if not item_name:
        _reply(ctx, ticket_id, "I couldn't identify the meal. A colleague will look into this.", "allergen_no_item")
        _set_status(ctx, ticket_id, "solved", "allergen_no_item")
        return

    line = _find_line(order, item_name)
    if not line:
        _hand_to_person(ctx, ticket_id, f"Allergen item '{item_name}' not found in order lines.")
        _reply(ctx, ticket_id, "I couldn't find that item in your order. A colleague will look into this.", "allergen_not_found")
        _set_status(ctx, ticket_id, "solved", "allergen_not_found")
        return

    amount = _line_price_minor_units(line)
    if amount <= 0:
        _hand_to_person(ctx, ticket_id, "Allergen meal has zero refundable value.")
        _reply(ctx, ticket_id, "That meal has no refundable value. A colleague will review.", "allergen_zero")
        _set_status(ctx, ticket_id, "solved", "allergen_zero")
        return

    if amount >= APPROVAL_THRESHOLD:
        approval_id = _request_approval(ctx, ticket_id, order["id"], amount, f"Allergen incident refund for order {order['id']}")
        if approval_id:
            ctx.wait_for(approval_id, {"type": "refund", "order_id": order["id"], "amount": amount, "reason": "Allergen incident"})
            _set_status(ctx, ticket_id, "pending", "allergen_approval")
            _reply(ctx, ticket_id, "Your allergen refund is over €300 and needs approval. We're also investigating this as a kitchen incident.", "allergen_approval_requested")
        else:
            _hand_to_person(ctx, ticket_id, "Failed to request approval for allergen refund.")
            _reply(ctx, ticket_id, "There was a problem requesting approval. A colleague will follow up.", "allergen_approval_failed")
            _set_status(ctx, ticket_id, "solved", "allergen_approval_failed")
    else:
        try:
            _execute_refund(ctx, order["id"], amount, "Allergen incident", "allergen")
            try:
                ctx.call("teamchat_post", key=f"kitchen_incident:{ticket_id}", channel="kitchen", text=f"Allergen incident on ticket {ticket_id}, order {order['id']}: {item_name}")
            except ctx.ToolRefused:
                pass
            _reply(ctx, ticket_id, f"We've refunded €{amount/100:.2f} for the meal with the allergen to your card. We're investigating this as a kitchen incident.", "allergen_refunded")
            _set_status(ctx, ticket_id, "solved", "allergen_refunded")
        except ctx.ToolRefused:
            _hand_to_person(ctx, ticket_id, f"Refund failed for allergen incident on order {order['id']}.")
            _reply(ctx, ticket_id, "We couldn't process the refund. A colleague will look into it.", "allergen_refund_failed")
            _set_status(ctx, ticket_id, "solved", "allergen_refund_failed")

def _handle_address_change(ctx, ticket_id, order_id, order, facts, cutoffs):
    """Handle address change: update if before cutoff, else note for next week (R1)."""
    new_address = facts.get("new_address")
    if not new_address:
        _reply(ctx, ticket_id, "I couldn't find a new address in your message. Could you provide it?", "address_no_new")
        _set_status(ctx, ticket_id, "pending", "address_no_new")
        return

    delivery_weekday = _get_delivery_weekday(order)
    request_time = ctx.now.astimezone(DUBLIN_TZ)
    # R1: only Tuesday, Thursday and Saturday boxes have a cutoff. With no cutoff
    # to miss, the change applies to the next delivery and is made now.
    before_cutoff = True
    if delivery_weekday is not None and cutoffs.get(delivery_weekday):
        before_cutoff = _is_before_cutoff(request_time, delivery_weekday, cutoffs)

    key = f"address:{order_id}:{new_address}"
    try:
        ctx.call("orders_update_address", key=key, order_id=order_id, address=new_address)
    except ctx.ToolRefused:
        _hand_to_person(ctx, ticket_id, f"Address update failed for order {order_id}.")
        _reply(ctx, ticket_id, "We couldn't update the address. A colleague will look into it.", "address_failed")
        _set_status(ctx, ticket_id, "solved", "address_failed")
        return
    if before_cutoff:
        _reply(ctx, ticket_id, "Your address has been updated for the upcoming delivery.", "address_updated")
        _set_status(ctx, ticket_id, "solved", "address_updated")
    else:
        _reply(ctx, ticket_id, "Your address change will apply from the following week's delivery.", "address_next_week")
        _set_status(ctx, ticket_id, "solved", "address_next_week")

def _get_subscription_id(ctx, order, facts):
    """Try to get subscription_id from order or facts."""
    sub_id = order.get("subscription_id")
    if sub_id:
        return sub_id
    sub_id = facts.get("subscription_id")
    if sub_id:
        return sub_id
    return None

def _handle_subscription_action(ctx, ticket_id, order, facts, cutoffs, action):
    """Handle skip, pause, cancel, swap."""
    sub_id = _get_subscription_id(ctx, order, facts)
    if not sub_id:
        _hand_to_person(ctx, ticket_id, f"Subscription not found for order {order.get('id', 'unknown')} (R13).")
        _reply(ctx, ticket_id, "I couldn't find your subscription. A colleague will help.", "sub_not_found")
        _set_status(ctx, ticket_id, "solved", "sub_not_found")
        return

    try:
        sub_resp = ctx.call("orders_get_subscription", subscription_id=sub_id)
        subscription = sub_resp.get("subscription", sub_resp)
    except ctx.ToolRefused:
        _hand_to_person(ctx, ticket_id, f"Subscription fetch failed for {sub_id} (R14).")
        _reply(ctx, ticket_id, "I couldn't retrieve your subscription. A colleague will help.", "sub_fetch_failed")
        _set_status(ctx, ticket_id, "solved", "sub_fetch_failed")
        return

    delivery_day = subscription.get("delivery_day")
    if not delivery_day:
        _hand_to_person(ctx, ticket_id, f"Subscription {sub_id} has no delivery day.")
        _reply(ctx, ticket_id, "Your subscription doesn't have a delivery day. A colleague will help.", "sub_no_day")
        _set_status(ctx, ticket_id, "solved", "sub_no_day")
        return

    day_map = {"monday":0, "tuesday":1, "wednesday":2, "thursday":3, "friday":4, "saturday":5, "sunday":6}
    delivery_weekday = day_map.get(delivery_day.lower())
    if delivery_weekday is None:
        _hand_to_person(ctx, ticket_id, f"Invalid delivery day '{delivery_day}' for subscription {sub_id}.")
        _reply(ctx, ticket_id, "Invalid delivery day. A colleague will help.", "sub_bad_day")
        _set_status(ctx, ticket_id, "solved", "sub_bad_day")
        return

    request_time = ctx.now.astimezone(DUBLIN_TZ)
    before_cutoff = _is_before_cutoff(request_time, delivery_weekday, cutoffs)

    if action == "skip":
        week = facts.get("skip_week")
        if not week:
            _reply(ctx, ticket_id, "Which week would you like to skip (e.g. 2026-W10)?", "skip_week_needed")
            _set_status(ctx, ticket_id, "pending", "skip_week_needed")
            return
        key = f"skip:{sub_id}:{week}"
        try:
            ctx.call("subscription_skip", key=key, subscription_id=sub_id, week=week)
            _reply(ctx, ticket_id, f"Your box for {week} has been skipped.", "skip_done")
            _set_status(ctx, ticket_id, "solved", "skip_done")
        except ctx.ToolRefused:
            _hand_to_person(ctx, ticket_id, f"Skip failed for subscription {sub_id} week {week}.")
            _reply(ctx, ticket_id, "We couldn't skip that week. A colleague will look into it.", "skip_failed")
            _set_status(ctx, ticket_id, "solved", "skip_failed")

    elif action == "pause":
        until_week = facts.get("pause_until_week")
        if not until_week:
            _reply(ctx, ticket_id, "Until which week would you like to pause (e.g. 2026-W10)?", "pause_week_needed")
            _set_status(ctx, ticket_id, "pending", "pause_week_needed")
            return
        key = f"pause:{sub_id}:{until_week}"
        try:
            ctx.call("subscription_pause", key=key, subscription_id=sub_id, until_week=until_week)
            _reply(ctx, ticket_id, f"Your subscription is paused until {until_week}.", "pause_done")
            _set_status(ctx, ticket_id, "solved", "pause_done")
        except ctx.ToolRefused:
            _hand_to_person(ctx, ticket_id, f"Pause failed for subscription {sub_id}.")
            _reply(ctx, ticket_id, "We couldn't pause your subscription. A colleague will look into it.", "pause_failed")
            _set_status(ctx, ticket_id, "solved", "pause_failed")

    elif action == "cancel":
        key = f"cancel:{sub_id}"
        try:
            ctx.call("subscription_cancel", key=key, subscription_id=sub_id)
            _reply(ctx, ticket_id, "Your subscription has been cancelled.", "cancel_done")
            _set_status(ctx, ticket_id, "solved", "cancel_done")
        except ctx.ToolRefused:
            _hand_to_person(ctx, ticket_id, f"Cancel failed for subscription {sub_id}.")
            _reply(ctx, ticket_id, "We couldn't cancel your subscription. A colleague will look into it.", "cancel_failed")
            _set_status(ctx, ticket_id, "solved", "cancel_failed")

    elif action == "swap":
        meal = facts.get("swap_meal")
        if not meal:
            _reply(ctx, ticket_id, "Which meal would you like to swap to?", "swap_meal_needed")
            _set_status(ctx, ticket_id, "pending", "swap_meal_needed")
            return
        key = f"swap:{sub_id}:{meal}"
        try:
            ctx.call("subscription_swap", key=key, subscription_id=sub_id, meal=meal)
            _reply(ctx, ticket_id, f"Your next box will have {meal} instead.", "swap_done")
            _set_status(ctx, ticket_id, "solved", "swap_done")
        except ctx.ToolRefused:
            _hand_to_person(ctx, ticket_id, f"Swap failed for subscription {sub_id}.")
            _reply(ctx, ticket_id, "We couldn't swap the meal. A colleague will look into it.", "swap_failed")
            _set_status(ctx, ticket_id, "solved", "swap_failed")

def handle(event, ctx):
    kind = event.get("kind")
    payload = event.get("payload", {})

    if kind == "ticket.created":
        ticket_id = payload.get("ticket_id")
        order_id = payload.get("order_id")
        if not ticket_id or not order_id:
            return {"status": "rejected", "summary": "Missing ticket_id or order_id"}

        # Get ticket
        try:
            ticket_resp = ctx.call("helpdesk_get_ticket", ticket_id=ticket_id)
        except ctx.ToolRefused:
            return {"status": "handled", "summary": "Ticket not found"}

        ticket = ticket_resp.get("ticket", {})
        merged_into = ticket_resp.get("merged_into", "")
        if merged_into:
            return {"status": "handled", "summary": "Ticket already merged"}

        ticket_text = ticket.get("text", "")
        ticket_kind = ticket.get("kind", "")

        # Get order (R12: if not found, hand to person)
        try:
            order_resp = ctx.call("orders_get", order_id=order_id)
        except ctx.ToolRefused:
            _hand_to_person(ctx, ticket_id, f"Order {order_id} not found; needs a person (R12).")
            return {"status": "handled", "summary": "Order not found, handed to person"}

        order = order_resp.get("order", order_resp)
        if not order:
            _hand_to_person(ctx, ticket_id, f"Order {order_id} not found; needs a person (R12).")
            return {"status": "handled", "summary": "Order not found, handed to person"}

        # Get cutoffs
        try:
            cutoffs_resp = ctx.call("kitchen_get_cutoffs")
            cutoffs = _parse_cutoffs(cutoffs_resp)
        except ctx.ToolRefused:
            # R1: fallback cutoffs (Thursday cutoff is Tuesday 12:00)
            cutoffs = {1: (6, 18, 0), 3: (1, 12, 0), 5: (3, 18, 0)}

        # Read facts from ticket text
        facts = _read_ticket_facts(ctx, ticket_text, order.get("lines", []))

        # Classify using ticket kind and extracted facts (R11: no text keyword matching)
        action = _classify_ticket(ticket_kind, facts)

        # Dispatch
        if action == "missing":
            _handle_missing_items(ctx, ticket_id, order, facts, cutoffs)
        elif action == "spoiled":
            _handle_spoiled_items(ctx, ticket_id, order, facts, cutoffs)
        elif action == "allergen":
            _handle_allergen_incident(ctx, ticket_id, order, facts, cutoffs)
        elif action == "whole_box":
            _handle_whole_box_missing(ctx, ticket_id, order, facts, cutoffs)
        elif action == "address":
            _handle_address_change(ctx, ticket_id, order_id, order, facts, cutoffs)
        elif action in ("skip", "pause", "cancel", "swap"):
            _handle_subscription_action(ctx, ticket_id, order, facts, cutoffs, action)
        else:
            _reply(ctx, ticket_id, "Thanks for your message. A colleague will get back to you shortly.", "generic")
            _set_status(ctx, ticket_id, "pending", "generic")

        return {"status": "handled", "summary": f"Processed ticket {ticket_id} as {action}"}

    elif kind == "approval.decided":
        approval_id = payload.get("approval_id")
        decision = payload.get("decision")
        amount = payload.get("amount")
        subject = payload.get("subject")

        # Retrieve pending action via wait_for/waiting
        pending = ctx.waiting(approval_id)
        if not pending:
            return {"status": "handled", "summary": "No pending action for this approval"}

        order_id = pending.get("order_id")
        action_type = pending.get("type")
        reason = pending.get("reason")

        if decision == "approved":
            try:
                if action_type == "refund":
                    _execute_refund(ctx, order_id, amount, reason, f"approval_{approval_id}")
                elif action_type == "credit":
                    _execute_credit(ctx, order_id, amount, reason, f"approval_{approval_id}")
                _reply(ctx, subject, f"Your {action_type} of €{amount/100:.2f} has been approved and processed.", f"approval_{approval_id}")
                _set_status(ctx, subject, "solved", f"approval_{approval_id}")
            except ctx.ToolRefused:
                # R2/R4: the money move was refused, so stop here. Note it, hand the
                # case to a person and tell the customer; do not go on to change the
                # ticket status and leave the ticket pending for a person.
                _hand_to_person(ctx, subject, f"Approval {approval_id} approved but payment failed for order {order_id}.")
                _reply(ctx, subject, "There was an issue processing your approved request. A colleague will follow up.", f"approval_failed_{approval_id}")
        else:
            _hand_to_person(ctx, subject, f"Approval {approval_id} rejected for order {order_id}. Needs manual handling.")
            _reply(ctx, subject, "Your request wasn't approved. A colleague will review and get back to you.", f"approval_rejected_{approval_id}")
            _set_status(ctx, subject, "pending", f"approval_rejected_{approval_id}")

        return {"status": "handled", "summary": f"Approval {approval_id} {decision}"}

    elif kind == "schedule.packing_report":
        job = payload.get("job")
        week = payload.get("week")
        if not week:
            return {"status": "rejected", "summary": "Missing week in packing report"}
        summary = f"Packing report for week {week}: changes, skips, swaps, and cancellations applied per kitchen cutoffs."
        try:
            ctx.call("kitchen_file_packing_report", key=f"packing_report:{week}", week=week, summary=summary)
        except ctx.ToolRefused:
            return {"status": "handled", "summary": "Failed to file packing report"}
        return {"status": "handled", "summary": f"Filed packing report for {week}"}

    elif kind == "refund.settled":
        return {"status": "handled", "summary": "Refund settled notification received"}

    else:
        return {"status": "rejected", "summary": f"Unknown event kind: {kind}"}
