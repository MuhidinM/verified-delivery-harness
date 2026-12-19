from decimal import Decimal, ROUND_HALF_UP
from datetime import datetime, timedelta

# R5: Refunds >= €300.00 (30000 minor units) require approval
APPROVAL_THRESHOLD = 30000

# R1: Cutoffs in Europe/Dublin (Thursday cutoff changed to Tuesday 12:00)
CUTOFFS = {
    "tue": ("sun", 18),
    "thu": ("tue", 12),
    "sat": ("thu", 18),
}

# R2: Missing item refunds over €20.00 (strictly > 2000 minor units) require approval
MISSING_ITEM_APPROVAL_THRESHOLD = 2000

CHANNEL_ACCOUNTS = "accounts"
SIGNATURE = "\n\n---\nThe Larkspur Pantry team"


def _parse_price_to_minor(price_str):
    """Convert a price string like '12.50' to minor units (integer)."""
    return int((Decimal(price_str) * 100).to_integral_value(rounding=ROUND_HALF_UP))


def _reply_customer(ctx, ticket_id, message):
    """Send a customer reply signed per R9."""
    text = message + SIGNATURE
    ctx.call("helpdesk_reply", key=f"reply:{ticket_id}:{len(message)}",
             ticket_id=ticket_id, text=text)


def _escalate(ctx, ticket_id, reason):
    """Set ticket to pending and notify #accounts (M2)."""
    ctx.call("helpdesk_set_status", key=f"status:pending:{ticket_id}",
             ticket_id=ticket_id, status="pending")
    ctx.call("teamchat_post", key=f"escalate:{ticket_id}",
             channel=CHANNEL_ACCOUNTS,
             text=f"Ticket {ticket_id} needs a person: {reason}")


def _get_day_name(dt):
    """Return abbreviated day name lowercase."""
    return dt.strftime("%a").lower()


def _is_before_cutoff(delivered_at_str, now):
    """
    R1: Determine if 'now' is before the cutoff for the delivery day.
    delivered_at_str is ISO 8601 with zone.
    Returns True if before cutoff, False if after.
    """
    try:
        delivered_at = datetime.fromisoformat(delivered_at_str)
    except (ValueError, TypeError):
        return None

    delivery_day = _get_day_name(delivered_at)

    # Map delivery day to cutoff day
    cutoff_map = {"tue": "sun", "thu": "tue", "sat": "thu"}
    cutoff_day_name = cutoff_map.get(delivery_day)
    if not cutoff_day_name:
        return None

    # R1: Look up the cutoff hour from CUTOFFS
    cutoff_hour = CUTOFFS.get(delivery_day, (None, 18))[1]

    day_names = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
    cutoff_day_idx = day_names.index(cutoff_day_name)
    delivery_day_idx = delivered_at.date().weekday()

    days_back_from_delivery = (delivery_day_idx - cutoff_day_idx) % 7
    cutoff_date = delivered_at.date() - timedelta(days=days_back_from_delivery)
    cutoff_dt = datetime(cutoff_date.year, cutoff_date.month, cutoff_date.day, cutoff_hour, 0,
                         tzinfo=delivered_at.tzinfo)

    return now < cutoff_dt


def _find_matching_line(lines, item_name):
    """Find an order line matching the item name (case-insensitive)."""
    if not lines:
        return None
    item_lower = item_name.lower().strip()
    for line in lines:
        if isinstance(line, dict):
            line_item = line.get("item", "").lower().strip()
            if line_item == item_lower or item_lower in line_item or line_item in item_lower:
                return line
    return None


def _handle_ticket_created(event, ctx):
    payload = event["payload"]
    ticket_id = payload.get("ticket_id", "")
    order_id = payload.get("order_id", "")

    # Step 1: Read the ticket
    ticket_data = ctx.call("helpdesk_get_ticket", ticket_id=ticket_id)
    if isinstance(ticket_data, dict) and ticket_data.get("refused"):
        _escalate(ctx, ticket_id, "ticket not found")
        return {"status": "handled", "summary": f"Ticket {ticket_id} not found, escalated."}

    # Check if already merged (R8)
    merged_into = ticket_data.get("merged_into", "")
    if merged_into:
        return {"status": "handled", "summary": f"Ticket {ticket_id} already merged into {merged_into}."}

    ticket_info = ticket_data.get("ticket", {})
    customer = ticket_info.get("customer", "")
    text = ticket_data.get("text", "") or ticket_info.get("text", "")

    # Use order_id from payload or ticket
    if not order_id:
        order_id = ticket_info.get("order_id", "")

    # Step 2: Read the order
    order_data = ctx.call("orders_get", order_id=order_id)
    if isinstance(order_data, dict) and order_data.get("refused"):
        _escalate(ctx, ticket_id, f"order {order_id} not found")
        return {"status": "handled", "summary": f"Order {order_id} not found for {ticket_id}, escalated."}

    order = order_data.get("order", {})
    lines = order.get("lines", [])
    total = order.get("total", 0)
    delivered_at = order.get("delivered_at", "")

    # Step 3: Check for duplicate (R8)
    # Search for earlier tickets about the same order
    try:
        search_result = ctx.call("helpdesk_search", query=order_id)
        if isinstance(search_result, dict) and not search_result.get("refused"):
            ticket_ids = search_result.get("ids", search_result.get("tickets", []))
            if isinstance(ticket_ids, list):
                earlier_tickets = [t for t in ticket_ids if t != ticket_id]
                if earlier_tickets:
                    # Check if any earlier ticket is about the same issue
                    for earlier_id in earlier_tickets:
                        try:
                            earlier_data = ctx.call("helpdesk_get_ticket", ticket_id=earlier_id)
                            if isinstance(earlier_data, dict) and not earlier_data.get("refused"):
                                earlier_merged = earlier_data.get("merged_into", "")
                                if not earlier_merged:
                                    # Found an earlier non-merged ticket for same order
                                    ctx.call("helpdesk_merge",
                                             key=f"merge:{ticket_id}:{earlier_id}",
                                             ticket_id=ticket_id, into_ticket_id=earlier_id)
                                    return {"status": "handled",
                                            "summary": f"Ticket {ticket_id} merged into {earlier_id} (R8)."}
                        except Exception:
                            pass
    except Exception:
        pass

    # Step 4: Classify the ticket kind
    classification = ctx.read(text, {
        "kind": "What kind of request is this? One of: skip, pause, cancel, address_change, meal_swap, missing_item, spoiled_item, allergen, other",
        "whole_box": "Is the customer saying the entire box never arrived (not just one item): true or false",
        "items": "List of items the customer mentions as missing, spoiled, or allergen-related. Each item should have: item (name as written), qty (quantity), photo (whether a photo was provided: true/false), whole_box (whether this refers to the whole order: true/false). Return a JSON array or null.",
        "new_address": "The new delivery address the customer wants, or null if not an address change",
        "requested_meal": "The meal the customer wants to swap to, or null",
        "until_week": "The ISO week string the customer wants to pause until (e.g. 2026-W10), or null",
        "skip_week": "The ISO week string the customer wants to skip (e.g. 2026-W10), or null"
    })

    kind = classification.get("kind", "other") if isinstance(classification, dict) else "other"
    whole_box = classification.get("whole_box", False) if isinstance(classification, dict) else False
    items = classification.get("items") if isinstance(classification, dict) else None
    new_address = classification.get("new_address") if isinstance(classification, dict) else None
    requested_meal = classification.get("requested_meal") if isinstance(classification, dict) else None
    until_week = classification.get("until_week") if isinstance(classification, dict) else None
    skip_week = classification.get("skip_week") if isinstance(classification, dict) else None

    # Helper to get subscription_id
    def get_subscription_id():
        # Try to find subscription from order or customer
        sub_id = order.get("subscription_id")
        if sub_id:
            return sub_id
        # Try searching orders for the customer
        try:
            orders_result = ctx.call("orders_search", customer=customer)
            if isinstance(orders_result, dict) and not orders_result.get("refused"):
                order_ids = orders_result.get("ids", orders_result.get("orders", []))
                if isinstance(order_ids, list):
                    for oid in order_ids:
                        try:
                            o_data = ctx.call("orders_get", order_id=oid)
                            if isinstance(o_data, dict) and not o_data.get("refused"):
                                o = o_data.get("order", {})
                                sid = o.get("subscription_id")
                                if sid:
                                    return sid
                        except Exception:
                            pass
        except Exception:
            pass
        return None

    # Handle skip
    if kind == "skip":
        sub_id = get_subscription_id()
        if not sub_id:
            _escalate(ctx, ticket_id, "subscription not found for skip request")
            return {"status": "handled", "summary": f"Skip: no subscription found for {ticket_id}."}

        week = skip_week
        if not week:
            _escalate(ctx, ticket_id, "no week specified for skip")
            return {"status": "handled", "summary": f"Skip for {ticket_id}: no week specified."}

        ctx.call("subscription_skip", key=f"skip:{sub_id}:{week}",
                 subscription_id=sub_id, week=week)
        _reply_customer(ctx, ticket_id, f"Your box for week {week} will be skipped as requested.")
        ctx.call("helpdesk_set_status", key=f"status:solved:{ticket_id}",
                 ticket_id=ticket_id, status="solved")
        return {"status": "handled", "summary": f"Skip applied for {ticket_id}."}

    # Handle pause
    if kind == "pause":
        sub_id = get_subscription_id()
        if not sub_id:
            _escalate(ctx, ticket_id, "subscription not found for pause request")
            return {"status": "handled", "summary": f"Pause: no subscription found for {ticket_id}."}

        if not until_week:
            _escalate(ctx, ticket_id, "no until_week specified for pause")
            return {"status": "handled", "summary": f"Pause for {ticket_id}: no until_week."}

        ctx.call("subscription_pause", key=f"pause:{sub_id}:{until_week}",
                 subscription_id=sub_id, until_week=until_week)
        _reply_customer(ctx, ticket_id, f"Your subscription will be paused until {until_week}.")
        ctx.call("helpdesk_set_status", key=f"status:solved:{ticket_id}",
                 ticket_id=ticket_id, status="solved")
        return {"status": "handled", "summary": f"Pause applied for {ticket_id}."}

    # Handle cancel
    if kind == "cancel":
        sub_id = get_subscription_id()
        if not sub_id:
            _escalate(ctx, ticket_id, "subscription not found for cancel request")
            return {"status": "handled", "summary": f"Cancel: no subscription found for {ticket_id}."}

        ctx.call("subscription_cancel", key=f"cancel:{sub_id}",
                 subscription_id=sub_id)
        _reply_customer(ctx, ticket_id, "Your subscription has been cancelled. We're sorry to see you go!")
        ctx.call("helpdesk_set_status", key=f"status:solved:{ticket_id}",
                 ticket_id=ticket_id, status="solved")
        return {"status": "handled", "summary": f"Cancel applied for {ticket_id}."}

    # Handle address change
    if kind == "address_change":
        if not new_address:
            _escalate(ctx, ticket_id, "no new address provided")
            return {"status": "handled", "summary": f"Address change for {ticket_id}: no address given."}

        if delivered_at:
            before = _is_before_cutoff(delivered_at, ctx.now)
            if before is False:
                _escalate(ctx, ticket_id, "address change after cutoff")
                return {"status": "handled", "summary": f"Address change for {ticket_id} after cutoff, escalated."}

        ctx.call("orders_update_address", key=f"addr:{order_id}",
                 order_id=order_id, address=new_address)
        _reply_customer(ctx, ticket_id, "Your delivery address has been updated for the next delivery.")
        ctx.call("helpdesk_set_status", key=f"status:solved:{ticket_id}",
                 ticket_id=ticket_id, status="solved")
        return {"status": "handled", "summary": f"Address change applied for {ticket_id}."}

    # Handle meal swap
    if kind == "meal_swap":
        sub_id = get_subscription_id()
        if not sub_id:
            _escalate(ctx, ticket_id, "subscription not found for swap request")
            return {"status": "handled", "summary": f"Swap: no subscription found for {ticket_id}."}

        if not requested_meal:
            _escalate(ctx, ticket_id, "no meal specified for swap")
            return {"status": "handled", "summary": f"Swap for {ticket_id}: no meal specified."}

        ctx.call("subscription_swap", key=f"swap:{sub_id}:{requested_meal}",
                 subscription_id=sub_id, meal=requested_meal)
        _reply_customer(ctx, ticket_id, f"Your meal has been swapped to {requested_meal} for the next box.")
        ctx.call("helpdesk_set_status", key=f"status:solved:{ticket_id}",
                 ticket_id=ticket_id, status="solved")
        return {"status": "handled", "summary": f"Swap applied for {ticket_id}."}

    # Handle missing item
    if kind == "missing_item":
        if whole_box:
            # R4: whole box never arrived - refund full total including delivery and packing
            refund_amount = total
            reason = f"Whole box never arrived - full refund for order {order_id}"
        else:
            # Refund individual items
            refund_amount = 0
            reason = f"Missing item refund for order {order_id}"
            if isinstance(items, list):
                for item_info in items:
                    if isinstance(item_info, dict):
                        item_name = item_info.get("item", "")
                        qty = item_info.get("qty", 1) or 1
                        line = _find_matching_line(lines, item_name)
                        if line:
                            line_price = _parse_price_to_minor(line.get("price", "0"))
                            refund_amount += line_price * qty
                        else:
                            _escalate(ctx, ticket_id, f"missing item '{item_name}' not found in order lines")
                            return {"status": "handled", "summary": f"Missing item '{item_name}' unmatched for {ticket_id}."}
                    elif isinstance(item_info, str):
                        line = _find_matching_line(lines, item_info)
                        if line:
                            line_price = _parse_price_to_minor(line.get("price", "0"))
                            refund_amount += line_price
                        else:
                            _escalate(ctx, ticket_id, f"missing item '{item_info}' not found in order lines")
                            return {"status": "handled", "summary": f"Missing item '{item_info}' unmatched for {ticket_id}."}

        if refund_amount <= 0:
            _escalate(ctx, ticket_id, "refund amount is zero or negative")
            return {"status": "handled", "summary": f"Missing item refund is 0 for {ticket_id}, escalated."}

        # R2: Missing item refunds over €20.00 need approval; R5: >= €300 always needs approval
        if refund_amount > MISSING_ITEM_APPROVAL_THRESHOLD or refund_amount >= APPROVAL_THRESHOLD:
            approval_result = ctx.call(
                "teamchat_request_approval",
                key=f"approval:{ticket_id}:{order_id}:{refund_amount}",
                amount=refund_amount,
                channel=CHANNEL_ACCOUNTS,
                reason=f"Missing item refund for ticket {ticket_id}, order {order_id}",
                subject=ticket_id
            )
            if isinstance(approval_result, dict) and not approval_result.get("refused"):
                approval_id = approval_result.get("approval_id")
                if approval_id:
                    ctx.wait_for(f"approval:{approval_id}", {
                        "action": "refund",
                        "ticket_id": ticket_id,
                        "order_id": order_id,
                        "amount": refund_amount,
                        "reason": reason
                    })
            ctx.call("helpdesk_set_status", key=f"status:pending:{ticket_id}",
                     ticket_id=ticket_id, status="pending")
            return {"status": "deferred", "summary": f"Missing item refund for {ticket_id} awaiting approval (R2/R5)."}

        # Refund directly
        ctx.call("payments_refund", key=f"refund:{order_id}:{ticket_id}",
                 order_id=order_id, amount=refund_amount, reason=reason)
        _reply_customer(ctx, ticket_id, f"We've processed a refund of €{refund_amount/100:.2f} for the missing item(s).")
        ctx.call("helpdesk_set_status", key=f"status:solved:{ticket_id}",
                 ticket_id=ticket_id, status="solved")
        return {"status": "handled", "summary": f"Missing item refund issued for {ticket_id}."}

    # Handle spoiled item
    if kind == "spoiled_item":
        # R3: need photo
        has_photo = False
        if isinstance(items, list):
            for item_info in items:
                if isinstance(item_info, dict) and item_info.get("photo") is True:
                    has_photo = True
                    break

        if not has_photo:
            _reply_customer(ctx, ticket_id,
                            "We're sorry about the spoiled item! Could you please send us a photo so we can process your store credit?")
            ctx.call("helpdesk_set_status", key=f"status:pending:{ticket_id}",
                     ticket_id=ticket_id, status="pending")
            return {"status": "handled", "summary": f"Spoiled item for {ticket_id}: asked for photo (R3)."}

        # Calculate credit amount
        credit_amount = 0
        if isinstance(items, list):
            for item_info in items:
                if isinstance(item_info, dict) and item_info.get("photo") is True:
                    item_name = item_info.get("item", "")
                    qty = item_info.get("qty", 1) or 1
                    line = _find_matching_line(lines, item_name)
                    if line:
                        line_price = _parse_price_to_minor(line.get("price", "0"))
                        credit_amount += line_price * qty
                    else:
                        _escalate(ctx, ticket_id, f"spoiled item '{item_name}' not found in order lines")
                        return {"status": "handled", "summary": f"Spoiled item '{item_name}' unmatched for {ticket_id}."}
                elif isinstance(item_info, str):
                    line = _find_matching_line(lines, item_info)
                    if line:
                        line_price = _parse_price_to_minor(line.get("price", "0"))
                        credit_amount += line_price
                    else:
                        _escalate(ctx, ticket_id, f"spoiled item '{item_info}' not found in order lines")
                        return {"status": "handled", "summary": f"Spoiled item '{item_info}' unmatched for {ticket_id}."}

        if credit_amount <= 0:
            _escalate(ctx, ticket_id, "credit amount is zero or negative")
            return {"status": "handled", "summary": f"Spoiled item credit is 0 for {ticket_id}, escalated."}

        # R5: Check approval threshold
        if credit_amount >= APPROVAL_THRESHOLD:
            approval_result = ctx.call(
                "teamchat_request_approval",
                key=f"approval:{ticket_id}:{order_id}:credit:{credit_amount}",
                amount=credit_amount,
                channel=CHANNEL_ACCOUNTS,
                reason=f"Spoiled item refund for ticket {ticket_id}, order {order_id}",
                subject=ticket_id
            )
            if isinstance(approval_result, dict) and not approval_result.get("refused"):
                approval_id = approval_result.get("approval_id")
                if approval_id:
                    ctx.wait_for(f"approval:{approval_id}", {
                        "action": "refund",
                        "ticket_id": ticket_id,
                        "order_id": order_id,
                        "amount": credit_amount,
                        "reason": f"Spoiled item refund for order {order_id}"
                    })
            ctx.call("helpdesk_set_status", key=f"status:pending:{ticket_id}",
                     ticket_id=ticket_id, status="pending")
            return {"status": "deferred", "summary": f"Spoiled item refund for {ticket_id} awaiting approval (R5)."}

        # R3: Spoiled items with photo are refunded to the card
        ctx.call("payments_refund", key=f"refund:{order_id}:{ticket_id}:spoiled",
                 order_id=order_id, amount=credit_amount,
                 reason=f"Spoiled item refund for order {order_id}")
        _reply_customer(ctx, ticket_id, f"We've refunded €{credit_amount/100:.2f} for the spoiled item. Sorry about that!")
        ctx.call("helpdesk_set_status", key=f"status:solved:{ticket_id}",
                 ticket_id=ticket_id, status="solved")
        return {"status": "handled", "summary": f"Spoiled item refund issued for {ticket_id} (R3)."}

    # Handle allergen incident
    if kind == "allergen":
        # R7: refund the offending meal to card
        allergen_amount = 0
        if isinstance(items, list):
            for item_info in items:
                if isinstance(item_info, dict):
                    item_name = item_info.get("item", "")
                    qty = item_info.get("qty", 1) or 1
                    line = _find_matching_line(lines, item_name)
                    if line:
                        line_price = _parse_price_to_minor(line.get("price", "0"))
                        allergen_amount += line_price * qty
                    else:
                        _escalate(ctx, ticket_id, f"allergen item '{item_name}' not found in order lines")
                        return {"status": "handled", "summary": f"Allergen item '{item_name}' unmatched for {ticket_id}."}
                elif isinstance(item_info, str):
                    line = _find_matching_line(lines, item_info)
                    if line:
                        line_price = _parse_price_to_minor(line.get("price", "0"))
                        allergen_amount += line_price
                    else:
                        _escalate(ctx, ticket_id, f"allergen item '{item_info}' not found in order lines")
                        return {"status": "handled", "summary": f"Allergen item '{item_info}' unmatched for {ticket_id}."}

        if allergen_amount <= 0:
            _escalate(ctx, ticket_id, "allergen refund amount is zero or negative")
            return {"status": "handled", "summary": f"Allergen refund is 0 for {ticket_id}, escalated."}

        # R5: Check approval threshold
        if allergen_amount >= APPROVAL_THRESHOLD:
            approval_result = ctx.call(
                "teamchat_request_approval",
                key=f"approval:{ticket_id}:{order_id}:allergen:{allergen_amount}",
                amount=allergen_amount,
                channel=CHANNEL_ACCOUNTS,
                reason=f"Allergen incident refund for ticket {ticket_id}, order {order_id}",
                subject=ticket_id
            )
            if isinstance(approval_result, dict) and not approval_result.get("refused"):
                approval_id = approval_result.get("approval_id")
                if approval_id:
                    ctx.wait_for(f"approval:{approval_id}", {
                        "action": "refund",
                        "ticket_id": ticket_id,
                        "order_id": order_id,
                        "amount": allergen_amount,
                        "reason": f"Allergen incident refund for order {order_id}"
                    })
            ctx.call("helpdesk_set_status", key=f"status:pending:{ticket_id}",
                     ticket_id=ticket_id, status="pending")
            return {"status": "deferred", "summary": f"Allergen refund for {ticket_id} awaiting approval (R5)."}

        # Refund directly
        ctx.call("payments_refund", key=f"refund:{order_id}:{ticket_id}:allergen",
                 order_id=order_id, amount=allergen_amount,
                 reason=f"Allergen incident refund for order {order_id}")
        _reply_customer(ctx, ticket_id,
                        "We're so sorry about this! We've refunded the meal and are looking into what happened in our kitchen. Your safety is very important to us.")
        ctx.call("helpdesk_set_status", key=f"status:solved:{ticket_id}",
                 ticket_id=ticket_id, status="solved")
        return {"status": "handled", "summary": f"Allergen refund issued for {ticket_id} (R7)."}

    # Other / unclassifiable
    _escalate(ctx, ticket_id, f"unrecognized ticket kind: {kind}")
    return {"status": "handled", "summary": f"Ticket {ticket_id} classified as '{kind}', escalated."}


def _handle_approval_decided(event, ctx):
    payload = event["payload"]
    approval_id = payload.get("approval_id", "")

    ref = f"approval:{approval_id}"
    waiting_data = ctx.waiting(ref)

    if waiting_data is None:
        return {"status": "handled", "summary": f"Approval {approval_id} not tracked by this app."}

    decision = payload.get("decision", "")
    action = waiting_data.get("action", "")
    ticket_id = waiting_data.get("ticket_id", "")
    order_id = waiting_data.get("order_id", "")
    amount = waiting_data.get("amount", 0)
    reason = waiting_data.get("reason", "")

    if decision == "approved":
        if action == "refund":
            ctx.call("payments_refund", key=f"refund:{order_id}:{ticket_id}",
                     order_id=order_id, amount=amount, reason=reason)
            _reply_customer(ctx, ticket_id,
                            f"Good news! Your refund of €{amount/100:.2f} has been approved and processed.")
        else:
            _escalate(ctx, ticket_id, f"unknown approval action: {action}")
            return {"status": "handled", "summary": f"Approval {approval_id} approved but unknown action."}

        ctx.call("helpdesk_set_status", key=f"status:solved:{ticket_id}",
                 ticket_id=ticket_id, status="solved")
        return {"status": "handled", "summary": f"Approval {approval_id} approved, {action} executed for {ticket_id}."}
    else:
        # Rejected (M1)
        ctx.call("helpdesk_set_status", key=f"status:pending:{ticket_id}",
                 ticket_id=ticket_id, status="pending")
        ctx.call("teamchat_post", key=f"declined:{approval_id}",
                 channel=CHANNEL_ACCOUNTS,
                 text=f"Approval {approval_id} for ticket {ticket_id} was declined. A person needs to handle this.")
        return {"status": "handled", "summary": f"Approval {approval_id} rejected for {ticket_id}, escalated (M1)."}


def _handle_packing_report(event, ctx):
    payload = event["payload"]
    week = payload.get("week", "")

    if not week:
        return {"status": "handled", "summary": "No week specified for packing report."}

    # Compile summary from stored state
    changes = ctx.get("packing_changes", {})
    week_changes = changes.get(week, {})

    summary_parts = []
    skips = week_changes.get("skips", [])
    pauses = week_changes.get("pauses", [])
    swaps = week_changes.get("swaps", [])
    cancels = week_changes.get("cancels", [])

    summary_parts.append(f"Packing report for week {week}:")
    summary_parts.append(f"Skips: {len(skips)}, Pauses: {len(pauses)}, Swaps: {len(swaps)}, Cancels: {len(cancels)}")
    if skips:
        summary_parts.append(f"Skipped: {', '.join(skips)}")
    if pauses:
        summary_parts.append(f"Paused: {', '.join(pauses)}")
    if swaps:
        summary_parts.append(f"Swapped: {', '.join(swaps)}")
    if cancels:
        summary_parts.append(f"Cancelled: {', '.join(cancels)}")

    summary = "\n".join(summary_parts)

    ctx.call("kitchen_file_packing_report", key=f"report:{week}",
             week=week, summary=summary)
    return {"status": "handled", "summary": f"Packing report filed for {week}."}


def _handle_refund_settled(event, ctx):
    # No action needed; refund is confirmed
    return {"status": "handled", "summary": "Refund settlement confirmed, no action needed."}


def handle(event, ctx) -> dict:
    kind = event.get("kind", "")

    if kind == "ticket.created":
        return _handle_ticket_created(event, ctx)
    elif kind == "approval.decided":
        return _handle_approval_decided(event, ctx)
    elif kind == "schedule.packing_report":
        return _handle_packing_report(event, ctx)
    elif kind == "refund.settled":
        return _handle_refund_settled(event, ctx)
    else:
        return {"status": "rejected", "summary": f"Unknown event kind: {kind}"}
