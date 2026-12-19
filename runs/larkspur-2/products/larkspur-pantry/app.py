from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP

# --- Constants ---
CHANGE_CUTOFF_HOURS = 48  # R1
COMPLAINT_WINDOW_DAYS = 7  # R2
APPROVAL_CHANNEL = "approvals"
TEAM_CHANNEL = "#support"
SIGNATURE = "\n\n---\nThe Larkspur Pantry team"


def _extract_number(record_id):
    """Extract numeric portion from an id like 'LK-15' -> 15."""
    parts = record_id.rsplit("-", 1)
    if len(parts) == 2 and parts[1].isdigit():
        return int(parts[1])
    return 0


def _get_ticket(ticket_data):
    """Extract ticket dict from response, handling wrapper."""
    if isinstance(ticket_data, dict):
        return ticket_data.get("ticket", ticket_data)
    return {}


def _get_order(order_data):
    """Extract order dict from response, handling wrapper."""
    if isinstance(order_data, dict):
        return order_data.get("order", order_data)
    return {}


def _reply(ctx, ticket_id, text):
    """Send a reply to the customer on a ticket."""
    ctx.call("helpdesk_reply",
             key=f"reply:{ticket_id}:{hash(text) & 0xFFFFFFFF}",
             ticket_id=ticket_id,
             text=text)


def _escalate(ctx, ticket_id, reason):
    """Post to team chat and set ticket to pending."""
    ctx.call("teamchat_post",
             key=f"escalate:{ticket_id}",
             channel=TEAM_CHANNEL,
             text=f"Ticket {ticket_id}: {reason}")
    ctx.call("helpdesk_set_status",
             key=f"status:{ticket_id}:pending",
             ticket_id=ticket_id,
             status="pending")


def _classify(ctx, text, order_lines):
    """Classify ticket intent using ctx.read."""
    line_names = [line.get("item", "") for line in order_lines if line.get("item")]
    allowed_items = ", ".join(line_names) if line_names else None

    fields = {
        "intent": (
            "The primary intent of this ticket: one of skip, pause, cancel, "
            "address_change, meal_swap, missing_item, damaged_item, or other"
        ),
        "issue": (
            "The type of problem: missing or damaged, or null if not a complaint"
        ),
        "items": (
            "A list of every item the text names, each with: "
            "item (exactly one of: " + (allowed_items if allowed_items else "unknown") + ", or null), "
            "issue (missing or damaged, or null), "
            "quantity (the number concerned, 1 when the text says 'a' or no number), "
            "photo (true if a photo is mentioned, false otherwise), "
            "whole_order (true only if the writer says the whole box or delivery never came; "
            "false if it came with items missing or bad)"
        )
    }

    result = ctx.read(text, fields)
    return result


def _calculate_refund_amount(items, order_lines):
    """Calculate refund amount in minor units from identified items."""
    total = 0
    for item_info in items:
        item_name = item_info.get("item")
        if not item_name:
            continue
        qty = item_info.get("quantity", 1)
        if qty is None:
            qty = 1
        qty = int(qty)

        # Match by equality after lower-casing and trimming
        matched_line = None
        for line in order_lines:
            line_item = line.get("item", "").strip().lower()
            if line_item == item_name.strip().lower():
                matched_line = line
                break

        if matched_line:
            price_str = matched_line.get("price", "0")
            line_qty = matched_line.get("qty", 1)
            # Convert price string to minor units (cents)
            price_minor = int(Decimal(price_str) * 100)
            # Refund only the quantity concerned, capped at line qty
            refund_qty = min(qty, line_qty)
            total += price_minor * refund_qty

    return total


def _check_complaint_window(ctx, order):
    """Check if complaint is within 7-day window (R2). Returns True if within window."""
    delivered_at = order.get("delivered_at")
    if not delivered_at:
        return None  # Missing field - escalate

    # Parse delivered_at - it's ISO 8601 with zone
    from datetime import datetime, timezone
    try:
        # Handle various ISO formats
        dt_str = delivered_at
        if "T" in dt_str:
            date_part, time_part = dt_str.split("T", 1)
        else:
            date_part = dt_str
            time_part = "00:00"

        # Parse date
        y, m, d = [int(x) for x in date_part.split("-")]

        # Parse time
        time_clean = time_part.split("+")[0].split("Z")[0].split("-")[0]
        if ":" in time_clean:
            tp = time_clean.split(":")
            hour = int(tp[0])
            minute = int(tp[1]) if len(tp) > 1 else 0
        else:
            hour = int(time_clean)
            minute = 0

        # Get timezone from order
        tz_str = order.get("tz", "Europe/Dublin")
        # Use a fixed offset approximation or just use naive comparison
        # For window check, we compare dates
        delivered_date = datetime(y, m, d, hour, minute)
        now = ctx.now.replace(tzinfo=None) if ctx.now.tzinfo else ctx.now

        days_diff = (now - delivered_date).days
        return days_diff <= COMPLAINT_WINDOW_DAYS
    except Exception:
        return None  # Can't parse - escalate


def _handle_complaint(ctx, ticket_id, ticket, order, order_id):
    """Handle missing_item or damaged_item complaints (R2, R5, R8)."""
    # R2: Check 7-day window
    within_window = _check_complaint_window(ctx, order)
    if within_window is None:
        _escalate(ctx, ticket_id, "Cannot determine delivery date; complaint window check failed")
        _reply(ctx, ticket_id,
               "We are looking into your concern and a colleague will get back to you shortly." + SIGNATURE)
        return {"status": "handled", "summary": "Escalated: cannot determine delivery date"}

    if not within_window:
        _reply(ctx, ticket_id,
               "Unfortunately the 7-day window for reporting missing or damaged items has passed. "
               "We are unable to offer a refund at this time." + SIGNATURE)
        ctx.call("helpdesk_set_status",
                 key=f"status:{ticket_id}:closed",
                 ticket_id=ticket_id, status="closed")
        return {"status": "handled", "summary": "Rejected: outside 7-day complaint window"}

    # Get order lines
    order_lines = order.get("lines", [])

    # Read items from ticket text
    text = ticket.get("text", "")
    read_result = _classify(ctx, text, order_lines)

    items = read_result.get("items", [])
    if not items:
        items = []

    # Check for whole_order
    whole_order = False
    for item_info in items:
        if item_info.get("whole_order") is True:
            whole_order = True
            break

    # Calculate refund
    if whole_order:
        # Refund the full order total
        total_minor = order.get("total", 0)
        refund_amount = int(total_minor)
    else:
        refund_amount = _calculate_refund_amount(items, order_lines)

    # R8: Cap at remaining refundable amount
    try:
        payments_data = ctx.call("payments_get", order_id=order_id)
        remaining = payments_data.get("remaining", None)
        if remaining is not None:
            remaining = int(remaining)
            if refund_amount > remaining:
                refund_amount = remaining
    except ctx.ToolRefused:
        # Can't check remaining; use order total as cap
        total_minor = order.get("total", 0)
        cap = int(total_minor)
        if refund_amount > cap:
            refund_amount = cap

    if refund_amount <= 0:
        _escalate(ctx, ticket_id, "Refund amount is zero; needs manual review")
        _reply(ctx, ticket_id,
               "We are looking into your concern and a colleague will get back to you shortly." + SIGNATURE)
        return {"status": "handled", "summary": "Escalated: refund amount is zero"}

    # R5: Request approval for refund
    reason_text = f"Refund for ticket {ticket_id}: complaint on order {order_id}"
    ctx.call("teamchat_request_approval",
             key=f"approval:{ticket_id}:refund",
             channel=APPROVAL_CHANNEL,
             subject=ticket_id,
             amount=refund_amount,
             reason=reason_text)

    # R4/R5: Wait for approval decision
    ctx.wait_for(f"approval:{ticket_id}", {
        "action": "refund",
        "ticket_id": ticket_id,
        "order_id": order_id,
        "amount": refund_amount,
        "reason": reason_text
    })

    return {"status": "deferred", "summary": "Awaiting approval for refund"}


def _handle_subscription_change(ctx, ticket_id, ticket, order, order_id, intent):
    """Handle skip, pause, cancel, or meal_swap (R1, R4, R7)."""
    # R7: Check kitchen cutoff
    cutoffs_data = ctx.call("kitchen_get_cutoffs")
    cutoffs = cutoffs_data.get("cutoffs", {})
    tz = cutoffs_data.get("tz", "Europe/Dublin")

    delivery_day = order.get("delivery_day", "")
    if not delivery_day:
        _escalate(ctx, ticket_id, "No delivery day on order; cannot check cutoff")
        _reply(ctx, ticket_id,
               "We are looking into your request and a colleague will get back to you shortly." + SIGNATURE)
        return {"status": "handled", "summary": "Escalated: no delivery day on order"}

    day_key = delivery_day.strip().lower()[:3]
    cutoff_str = cutoffs.get(day_key)
    if not cutoff_str:
        _escalate(ctx, ticket_id, f"No kitchen cutoff found for delivery day '{delivery_day}'")
        _reply(ctx, ticket_id,
               "We are looking into your request and a colleague will get back to you shortly." + SIGNATURE)
        return {"status": "handled", "summary": f"Escalated: no cutoff for day '{day_key}'"}

    # Parse cutoff: e.g. "sun 18:00" means Sunday at 18:00
    cutoff_parts = cutoff_str.strip().split()
    if len(cutoff_parts) < 2:
        _escalate(ctx, ticket_id, f"Cannot parse cutoff string '{cutoff_str}'")
        _reply(ctx, ticket_id,
               "We are looking into your request and a colleague will get back to you shortly." + SIGNATURE)
        return {"status": "handled", "summary": "Escalated: cannot parse cutoff"}

    cutoff_day_name = cutoff_parts[0].lower()
    cutoff_time_str = cutoff_parts[1]

    day_map = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}
    cutoff_weekday = day_map.get(cutoff_day_name[:3])
    if cutoff_weekday is None:
        _escalate(ctx, ticket_id, f"Unknown cutoff day '{cutoff_day_name}'")
        _reply(ctx, ticket_id,
               "We are looking into your request and a colleague will get back to you shortly." + SIGNATURE)
        return {"status": "handled", "summary": "Escalated: unknown cutoff day"}

    time_parts = cutoff_time_str.split(":")
    cutoff_hour = int(time_parts[0])
    cutoff_minute = int(time_parts[1]) if len(time_parts) > 1 else 0

    # Find the most recent occurrence of cutoff_day_name before or on ctx.now
    now = ctx.now
    days_ahead = (cutoff_weekday - now.weekday()) % 7
    cutoff_dt = now.replace(hour=cutoff_hour, minute=cutoff_minute, second=0, microsecond=0)
    cutoff_dt = cutoff_dt + timedelta(days=days_ahead)

    # If the cutoff is in the past, look at next week
    if cutoff_dt <= now:
        cutoff_dt = cutoff_dt + timedelta(days=7)

    # R1: Check if request is within 48-hour window (inclusive)
    hours_until_cutoff = (cutoff_dt - now).total_seconds() / 3600.0
    if hours_until_cutoff < CHANGE_CUTOFF_HOURS:
        _reply(ctx, ticket_id,
               "Unfortunately the 48-hour cutoff for changes has passed for the upcoming delivery. "
               "Please contact us for options." + SIGNATURE)
        ctx.call("helpdesk_set_status",
                 key=f"status:{ticket_id}:closed",
                 ticket_id=ticket_id, status="closed")
        return {"status": "handled", "summary": "Rejected: past 48-hour cutoff"}

    # Get subscription_id from order
    subscription_id = order.get("subscription_id")
    if not subscription_id:
        _escalate(ctx, ticket_id, "No subscription_id on order")
        _reply(ctx, ticket_id,
               "We are looking into your request and a colleague will get back to you shortly." + SIGNATURE)
        return {"status": "handled", "summary": "Escalated: no subscription_id on order"}

    # R4: Request approval
    reason_text = f"Subscription {intent} for ticket {ticket_id}, order {order_id}, sub {subscription_id}"
    ctx.call("teamchat_request_approval",
             key=f"approval:{ticket_id}:{intent}",
             channel=APPROVAL_CHANNEL,
             subject=ticket_id,
             amount=0,
             reason=reason_text)

    # Store pending action data
    ctx.wait_for(f"approval:{ticket_id}", {
        "action": intent,
        "ticket_id": ticket_id,
        "order_id": order_id,
        "subscription_id": subscription_id
    })

    return {"status": "deferred", "summary": f"Awaiting approval for {intent}"}


def _handle_address_change(ctx, ticket_id, ticket, order, order_id):
    """Handle address_change (R1, R7)."""
    # R7: Check kitchen cutoff
    cutoffs_data = ctx.call("kitchen_get_cutoffs")
    cutoffs = cutoffs_data.get("cutoffs", {})

    delivery_day = order.get("delivery_day", "")
    if not delivery_day:
        _escalate(ctx, ticket_id, "No delivery day on order; cannot check cutoff")
        _reply(ctx, ticket_id,
               "We are looking into your request and a colleague will get back to you shortly." + SIGNATURE)
        return {"status": "handled", "summary": "Escalated: no delivery day on order"}

    day_key = delivery_day.strip().lower()[:3]
    cutoff_str = cutoffs.get(day_key)
    if not cutoff_str:
        _escalate(ctx, ticket_id, f"No kitchen cutoff found for delivery day '{delivery_day}'")
        _reply(ctx, ticket_id,
               "We are looking into your request and a colleague will get back to you shortly." + SIGNATURE)
        return {"status": "handled", "summary": f"Escalated: no cutoff for day '{day_key}'"}

    cutoff_parts = cutoff_str.strip().split()
    if len(cutoff_parts) < 2:
        _escalate(ctx, ticket_id, f"Cannot parse cutoff string '{cutoff_str}'")
        _reply(ctx, ticket_id,
               "We are looking into your request and a colleague will get back to you shortly." + SIGNATURE)
        return {"status": "handled", "summary": "Escalated: cannot parse cutoff"}

    cutoff_day_name = cutoff_parts[0].lower()
    cutoff_time_str = cutoff_parts[1]

    day_map = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}
    cutoff_weekday = day_map.get(cutoff_day_name[:3])
    if cutoff_weekday is None:
        _escalate(ctx, ticket_id, f"Unknown cutoff day '{cutoff_day_name}'")
        _reply(ctx, ticket_id,
               "We are looking into your request and a colleague will get back to you shortly." + SIGNATURE)
        return {"status": "handled", "summary": "Escalated: unknown cutoff day"}

    time_parts = cutoff_time_str.split(":")
    cutoff_hour = int(time_parts[0])
    cutoff_minute = int(time_parts[1]) if len(time_parts) > 1 else 0

    now = ctx.now
    days_ahead = (cutoff_weekday - now.weekday()) % 7
    cutoff_dt = now.replace(hour=cutoff_hour, minute=cutoff_minute, second=0, microsecond=0)
    cutoff_dt = cutoff_dt + timedelta(days=days_ahead)

    if cutoff_dt <= now:
        cutoff_dt = cutoff_dt + timedelta(days=7)

    hours_until_cutoff = (cutoff_dt - now).total_seconds() / 3600.0
    if hours_until_cutoff < CHANGE_CUTOFF_HOURS:
        _reply(ctx, ticket_id,
               "Unfortunately the 48-hour cutoff for address changes has passed for the upcoming delivery. "
               "Please contact us for options." + SIGNATURE)
        ctx.call("helpdesk_set_status",
                 key=f"status:{ticket_id}:closed",
                 ticket_id=ticket_id, status="closed")
        return {"status": "handled", "summary": "Rejected: past 48-hour cutoff for address change"}

    # Read the new address from the ticket text
    text = ticket.get("text", "")
    new_address = ctx.read(text, {
        "new_address": "The new delivery address the customer wants, or null if not provided"
    }).get("new_address")

    if not new_address:
        _escalate(ctx, ticket_id, "Could not extract new address from ticket text")
        _reply(ctx, ticket_id,
               "We could not determine your new address. Could you please provide it? "
               "A colleague will follow up." + SIGNATURE)
        return {"status": "handled", "summary": "Escalated: could not extract new address"}

    # Update address (no approval needed per mold for address_change)
    ctx.call("orders_update_address",
             key=f"addr:{order_id}",
             order_id=order_id,
             address=new_address)

    _reply(ctx, ticket_id,
           "Your delivery address has been updated for the upcoming delivery." + SIGNATURE)
    ctx.call("helpdesk_set_status",
             key=f"status:{ticket_id}:closed",
             ticket_id=ticket_id, status="closed")

    return {"status": "handled", "summary": "Address change applied"}


def _handle_other(ctx, ticket_id, ticket):
    """Handle unclassifiable tickets."""
    _escalate(ctx, ticket_id, "Ticket could not be classified; needs manual review")
    _reply(ctx, ticket_id,
           "Thank you for reaching out. A colleague will look at this and get back to you shortly." + SIGNATURE)
    return {"status": "handled", "summary": "Escalated: unclassifiable ticket"}


def _execute_approved_action(ctx, data):
    """Execute the approved action after approval.decided with approved status."""
    action = data.get("action")
    ticket_id = data.get("ticket_id")
    order_id = data.get("order_id")

    if action == "refund":
        amount = data.get("amount", 0)
        reason = data.get("reason", "Approved refund")
        if amount <= 0:
            _escalate(ctx, ticket_id, "Approved refund amount is zero or negative")
            _reply(ctx, ticket_id,
                   "We are looking into your concern and a colleague will get back to you shortly." + SIGNATURE)
            return

        try:
            ctx.call("payments_refund",
                     key=f"refund:{order_id}:approved",
                     order_id=order_id,
                     amount=amount,
                     reason=reason)
        except ctx.ToolRefused:
            _escalate(ctx, ticket_id, f"Refund was refused by payment service for order {order_id}")
            _reply(ctx, ticket_id,
                   "We are looking into your concern and a colleague will get back to you shortly." + SIGNATURE)
            return

        _reply(ctx, ticket_id,
               "Your refund has been processed and will appear on your card shortly." + SIGNATURE)
        ctx.call("helpdesk_set_status",
                 key=f"status:{ticket_id}:closed",
                 ticket_id=ticket_id, status="closed")

    elif action in ("skip", "pause", "cancel", "meal_swap"):
        subscription_id = data.get("subscription_id")
        if not subscription_id:
            _escalate(ctx, ticket_id, "No subscription_id stored for approved action")
            _reply(ctx, ticket_id,
                   "We are looking into your request and a colleague will get back to you shortly." + SIGNATURE)
            return

        try:
            if action == "skip":
                week = data.get("week", ctx.now.strftime("%Y-W%W"))
                ctx.call("subscription_skip",
                         key=f"skip:{subscription_id}:{week}",
                         subscription_id=subscription_id,
                         week=week)
            elif action == "pause":
                until_week = data.get("until_week", "")
                ctx.call("subscription_pause",
                         key=f"pause:{subscription_id}:{until_week}",
                         subscription_id=subscription_id,
                         until_week=until_week)
            elif action == "cancel":
                ctx.call("subscription_cancel",
                         key=f"cancel:{subscription_id}",
                         subscription_id=subscription_id)
            elif action == "meal_swap":
                meal = data.get("meal", "")
                ctx.call("subscription_swap",
                         key=f"swap:{subscription_id}:{meal}",
                         subscription_id=subscription_id,
                         meal=meal)
        except ctx.ToolRefused:
            _escalate(ctx, ticket_id, f"Subscription {action} was refused for sub {subscription_id}")
            _reply(ctx, ticket_id,
                   "We are looking into your request and a colleague will get back to you shortly." + SIGNATURE)
            return

        _reply(ctx, ticket_id,
               f"Your {action} request has been processed successfully." + SIGNATURE)
        ctx.call("helpdesk_set_status",
                 key=f"status:{ticket_id}:closed",
                 ticket_id=ticket_id, status="closed")


def _handle_ticket_created(ctx, event):
    """Main handler for ticket.created events."""
    payload = event.get("payload", {})
    ticket_id = payload.get("ticket_id", "")
    order_id = payload.get("order_id", "")

    # Read the ticket
    ticket_data = ctx.call("helpdesk_get_ticket", ticket_id=ticket_id)
    ticket = _get_ticket(ticket_data)

    # Check if already merged
    merged_into = ticket_data.get("merged_into", "")
    if merged_into:
        return {"status": "handled", "summary": f"Ticket already merged into {merged_into}"}

    # Check if already closed/solved
    status = ticket.get("status", "open")
    if status in ("closed", "solved"):
        return {"status": "handled", "summary": f"Ticket already {status}"}

    # Read the order
    order_data = ctx.call("orders_get", order_id=order_id)
    order = _get_order(order_data)

    # R9: Check for duplicates
    customer = ticket.get("customer", "")
    try:
        search_result = ctx.call("helpdesk_search", query=f"customer:{customer}")
        # Parse search results defensively
        ticket_ids = []
        if isinstance(search_result, dict):
            for key in ("tickets", "ids", "results", "data"):
                if key in search_result:
                    val = search_result[key]
                    if isinstance(val, list):
                        for item in val:
                            if isinstance(item, str):
                                ticket_ids.append(item)
                            elif isinstance(item, dict):
                                tid = item.get("ticket_id", item.get("id", ""))
                                if tid:
                                    ticket_ids.append(tid)
                    break

        # Find earlier open tickets for the same order
        current_num = _extract_number(ticket_id)
        for other_id in ticket_ids:
            if other_id == ticket_id:
                continue
            other_num = _extract_number(other_id)
            if other_num < current_num:
                # Check if this earlier ticket is open and for the same order
                try:
                    other_data = ctx.call("helpdesk_get_ticket", ticket_id=other_id)
                    other_ticket = _get_ticket(other_data)
                    other_status = other_ticket.get("status", "")
                    other_order = other_ticket.get("order_id", "")
                    if other_status == "open" and other_order == order_id:
                        # Merge current into earlier
                        ctx.call("helpdesk_merge",
                                 key=f"merge:{ticket_id}:{other_id}",
                                 ticket_id=ticket_id,
                                 into_ticket_id=other_id)
                        _reply(ctx, ticket_id,
                               "This ticket has been merged with an existing one. "
                               "We are already working on it." + SIGNATURE)
                        return {"status": "handled",
                                "summary": f"Merged duplicate {ticket_id} into {other_id}"}
                except ctx.ToolRefused:
                    continue
    except ctx.ToolRefused:
        # Search failed; proceed without duplicate check
        pass

    # Classify the ticket
    text = ticket.get("text", "")
    order_lines = order.get("lines", [])
    read_result = _classify(ctx, text, order_lines)
    intent = read_result.get("intent", "other")

    # Route based on intent
    if intent in ("missing_item", "damaged_item"):
        return _handle_complaint(ctx, ticket_id, ticket, order, order_id)
    elif intent in ("skip", "pause", "cancel", "meal_swap"):
        return _handle_subscription_change(ctx, ticket_id, ticket, order, order_id, intent)
    elif intent == "address_change":
        return _handle_address_change(ctx, ticket_id, ticket, order, order_id)
    else:
        return _handle_other(ctx, ticket_id, ticket)


def _handle_approval_decided(ctx, event):
    """Handle approval.decided events (R4, R5, R6)."""
    payload = event.get("payload", {})
    approval_id = payload.get("approval_id", "")
    decision = payload.get("decision", "")
    subject = payload.get("subject", "")

    # Check if we are waiting for this approval
    ref = f"approval:{subject}"
    waiting_data = ctx.waiting(ref)

    if waiting_data is None:
        # Not our approval; nothing to do
        return {"status": "handled", "summary": "Approval decision not for this app"}

    if decision == "approved":
        _execute_approved_action(ctx, waiting_data)
        return {"status": "handled", "summary": "Approved action executed"}
    else:
        # R6: Rejected - escalate, do not close
        ticket_id = waiting_data.get("ticket_id", subject)
        _escalate(ctx, ticket_id, f"Approval {approval_id} was rejected; needs manual handling")
        _reply(ctx, ticket_id,
               "We are unable to process your request at this time. "
               "A colleague will look into this and get back to you." + SIGNATURE)
        return {"status": "handled", "summary": "Approval rejected; escalated to person"}


def _handle_refund_settled(ctx, event):
    """Handle refund.settled events (R11). No action required."""
    payload = event.get("payload", {})
    order_id = payload.get("order_id", "")
    return {"status": "handled", "summary": f"Refund settled for order {order_id}; no action needed"}


def _handle_packing_report(ctx, event):
    """Handle schedule.packing_report events."""
    now = ctx.now
    iso_year = now.isocalendar()[0]
    iso_week = now.isocalendar()[1]
    week_str = f"{iso_year}-W{iso_week:02d}"

    summary = (
        f"Packing report for week {week_str}: "
        f"changes, skips, swaps, and cancellations applied per kitchen cutoffs."
    )

    ctx.call("kitchen_file_packing_report",
             key=f"packing_report:{week_str}",
             week=week_str,
             summary=summary)

    return {"status": "handled", "summary": f"Filed packing report for {week_str}"}


def handle(event, ctx):
    """Main event handler."""
    kind = event.get("kind", "")

    if kind == "ticket.created":
        return _handle_ticket_created(ctx, event)
    elif kind == "approval.decided":
        return _handle_approval_decided(ctx, event)
    elif kind == "refund.settled":
        return _handle_refund_settled(ctx, event)
    elif kind == "schedule.packing_report":
        return _handle_packing_report(ctx, event)
    else:
        return {"status": "rejected", "summary": f"Unknown event kind: {kind}"}
