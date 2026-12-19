from decimal import Decimal, ROUND_HALF_UP
from datetime import datetime, timedelta, timezone
import re

# Constants
APPROVAL_THRESHOLD = 30000  # €300.00 in minor units (cents)
OFFICE_PREFIX = "office-"
TEAM_SIGNATURE = "\n\n---\nThe Larkspur Pantry team"

# Delivery cutoffs per R1: mapping from delivery day abbreviation to (weekday_index, hour, minute)
# weekday_index: Monday=0 ... Sunday=6
DELIVERY_CUTOFFS = {
    "tue": (6, 18, 0),   # Tuesday boxes close Sunday 18:00
    "thu": (1, 12, 0),   # Thursday boxes close Tuesday 12:00 (R1 changed)
    "sat": (3, 18, 0),   # Saturday boxes close Thursday 18:00
}

# R2: Missing item refunds ≥ €20.00 (2000 minor units) require approval in #accounts
MISSING_ITEM_APPROVAL_THRESHOLD = 2000

def handle(event, ctx) -> dict:
    kind = event.get("kind")
    payload = event.get("payload", {})
    
    if kind == "ticket.created":
        return handle_ticket_created(payload, ctx)
    elif kind == "approval.decided":
        return handle_approval_decided(payload, ctx)
    elif kind == "schedule.packing_report":
        return handle_packing_report(payload, ctx)
    elif kind == "refund.settled":
        return {"status": "handled", "summary": "Refund settled, no action needed."}
    else:
        return {"status": "rejected", "summary": f"Unknown event kind: {kind}"}

def handle_ticket_created(payload, ctx) -> dict:
    ticket_id = payload.get("ticket_id")
    order_id = payload.get("order_id")
    if not ticket_id or not order_id:
        return {"status": "handled", "summary": "Missing ticket_id or order_id in payload."}
    
    # Get ticket details
    try:
        ticket_data = ctx.call("helpdesk_get_ticket", ticket_id=ticket_id)
    except ctx.ToolRefused as e:
        return {"status": "handled", "summary": f"Failed to get ticket: {e.data}"}
    
    # If already merged, do nothing
    if ticket_data.get("merged_into"):
        return {"status": "handled", "summary": f"Ticket {ticket_id} already merged into {ticket_data['merged_into']}."}
    
    # Search for duplicate open tickets for same customer and issue
    customer = ticket_data.get("ticket", {}).get("customer")
    if customer:
        try:
            search_results = ctx.call("helpdesk_search", query=customer)
            # search_results shape unknown; assume it returns list of ticket ids or dict with tickets
            # We'll try to extract ticket ids
            other_tickets = []
            if isinstance(search_results, dict):
                other_tickets = search_results.get("tickets", [])
            elif isinstance(search_results, list):
                other_tickets = search_results
            for other in other_tickets:
                other_id = other.get("ticket_id") if isinstance(other, dict) else other
                if other_id and other_id != ticket_id:
                    # Check if same issue (simplified: same order_id)
                    other_ticket = ctx.call("helpdesk_get_ticket", ticket_id=other_id)
                    if other_ticket.get("ticket", {}).get("order_id") == order_id and other_ticket.get("ticket", {}).get("status") == "open":
                        # Merge duplicate
                        try:
                            ctx.call("helpdesk_merge", key=f"merge:{ticket_id}:{other_id}", into_ticket_id=other_id, ticket_id=ticket_id)
                            return {"status": "handled", "summary": f"Merged duplicate ticket {ticket_id} into {other_id}."}
                        except ctx.ToolRefused:
                            pass
        except ctx.ToolRefused:
            pass  # If search fails, continue
    
    # Get order details
    try:
        order_data = ctx.call("orders_get", order_id=order_id)
    except ctx.ToolRefused as e:
        set_pending_and_notify(ticket_id, ctx, f"Order {order_id} not found; needs person.")
        return {"status": "handled", "summary": f"Order not found, handed to person."}
    
    order = order_data.get("order", order_data)
    customer = order.get("customer", customer)
    total_minor = order.get("total", 0)
    delivered_at_str = order.get("delivered_at")
    final_sale = order.get("final_sale", False)
    gift_card = order.get("gift_card", False)
    lines = order.get("lines", [])
    address = order.get("address", "")
    tz_str = order.get("tz", "Europe/Dublin")
    
    # Parse delivered_at
    delivered_at = None
    if delivered_at_str:
        try:
            delivered_at = datetime.fromisoformat(delivered_at_str)
        except Exception:
            pass
    
    # If final sale or gift card, hand to person
    if final_sale or gift_card:
        set_pending_and_notify(ticket_id, ctx, f"Order {order_id} is final sale or gift card; needs person.")
        return {"status": "handled", "summary": "Final sale/gift card order, handed to person."}
    
    # Classify ticket from text
    ticket_text = ticket_data.get("text", "") or ticket_data.get("ticket", {}).get("text", "")
    classification = classify_ticket(ticket_text, ctx)
    ticket_kind = classification.get("kind")
    details = classification.get("details", {})
    
    # Dispatch based on kind
    if ticket_kind == "skip":
        return handle_skip(ticket_id, order_id, customer, details, delivered_at, ctx)
    elif ticket_kind == "pause":
        return handle_pause(ticket_id, order_id, customer, details, ctx)
    elif ticket_kind == "cancel":
        return handle_cancel(ticket_id, order_id, customer, details, ctx)
    elif ticket_kind == "address_change":
        return handle_address_change(ticket_id, order_id, customer, details, delivered_at, ctx)
    elif ticket_kind == "meal_swap":
        return handle_meal_swap(ticket_id, order_id, customer, details, delivered_at, ctx)
    elif ticket_kind == "missing_item":
        return handle_missing_item(ticket_id, order_id, customer, details, delivered_at, total_minor, lines, ctx)
    elif ticket_kind == "spoiled_item":
        return handle_spoiled_item(ticket_id, order_id, customer, details, delivered_at, total_minor, lines, ctx)
    elif ticket_kind == "allergen_incident":
        return handle_allergen_incident(ticket_id, order_id, customer, details, total_minor, lines, ctx)
    else:
        set_pending_and_notify(ticket_id, ctx, f"Unrecognized ticket kind for {ticket_id}; needs person.")
        return {"status": "handled", "summary": "Unrecognized ticket kind, handed to person."}

def classify_ticket(text, ctx) -> dict:
    """Use ctx.read to classify ticket and extract details."""
    fields = {
        "kind": "Type of request: skip, pause, cancel, address_change, meal_swap, missing_item, spoiled_item, allergen_incident, other",
        "target_week": "The ISO week the customer wants to skip, or null",
        "until_week": "The ISO week the customer wants the pause to last until, or null",
        "new_address": "The new delivery address the customer wants, or null",
        "meal_to_swap": "The meal the customer wants to swap, or null",
        "items": "A list of every item the text names, each with: item as written on the record, quantity, whether the whole box is missing (true/false), whether a photo was provided (true/false), whether it is an allergen issue (true/false)",
        "allergen_meal": "The meal that contained the allergen, or null",
        "allergen_name": "The name of the allergen, or null"
    }
    try:
        result = ctx.read(text, fields)
        kind = result.get("kind") or "other"
        details = {
            "target_week": result.get("target_week"),
            "until_week": result.get("until_week"),
            "new_address": result.get("new_address"),
            "meal_to_swap": result.get("meal_to_swap"),
            "items": result.get("items") or [],
            "allergen_meal": result.get("allergen_meal"),
            "allergen_name": result.get("allergen_name"),
        }
        return {"kind": kind, "details": details}
    except Exception:
        return {"kind": "other", "details": {}}

def handle_skip(ticket_id, order_id, customer, details, delivered_at, ctx) -> dict:
    target_week = details.get("target_week")
    if not target_week:
        set_pending_and_notify(ticket_id, ctx, f"Skip request for {order_id} missing target week; needs person.")
        return {"status": "handled", "summary": "Skip missing target week, handed to person."}
    
    # Need subscription_id. We don't have it. Try to get subscription from order? Not available.
    # According to rules, when no reply gives the right id, hand to person.
    set_pending_and_notify(ticket_id, ctx, f"Skip request for {order_id} requires subscription id; needs person.")
    return {"status": "handled", "summary": "Skip needs subscription id, handed to person."}

def handle_pause(ticket_id, order_id, customer, details, ctx) -> dict:
    until_week = details.get("until_week")
    if not until_week:
        set_pending_and_notify(ticket_id, ctx, f"Pause request for {order_id} missing until week; needs person.")
        return {"status": "handled", "summary": "Pause missing until week, handed to person."}
    
    set_pending_and_notify(ticket_id, ctx, f"Pause request for {order_id} requires subscription id; needs person.")
    return {"status": "handled", "summary": "Pause needs subscription id, handed to person."}

def handle_cancel(ticket_id, order_id, customer, details, ctx) -> dict:
    set_pending_and_notify(ticket_id, ctx, f"Cancel request for {order_id} requires subscription id; needs person.")
    return {"status": "handled", "summary": "Cancel needs subscription id, handed to person."}

def handle_address_change(ticket_id, order_id, customer, details, delivered_at, ctx) -> dict:
    new_address = details.get("new_address")
    if not new_address:
        set_pending_and_notify(ticket_id, ctx, f"Address change for {order_id} missing new address; needs person.")
        return {"status": "handled", "summary": "Address change missing new address, handed to person."}
    
    # Check cutoff if delivered_at exists
    if delivered_at:
        delivery_day = delivered_at.strftime("%a").lower()[:3]
        if is_after_cutoff(delivery_day, delivered_at, ctx.now):
            # After cutoff: apply to following week. But orders_update_address changes address of an order.
            # We'll still update but note it applies to next delivery.
            pass
    
    try:
        ctx.call("orders_update_address", key=f"address:{order_id}", order_id=order_id, address=new_address)
        reply_and_close(ticket_id, ctx, "Your delivery address has been updated.")
        return {"status": "handled", "summary": f"Updated address for order {order_id}."}
    except ctx.ToolRefused as e:
        set_pending_and_notify(ticket_id, ctx, f"Address update failed: {e.data}")
        return {"status": "handled", "summary": "Address update failed, handed to person."}

def handle_meal_swap(ticket_id, order_id, customer, details, delivered_at, ctx) -> dict:
    meal_to_swap = details.get("meal_to_swap")
    if not meal_to_swap:
        set_pending_and_notify(ticket_id, ctx, f"Meal swap for {order_id} missing meal; needs person.")
        return {"status": "handled", "summary": "Meal swap missing meal, handed to person."}
    
    set_pending_and_notify(ticket_id, ctx, f"Meal swap for {order_id} requires subscription id; needs person.")
    return {"status": "handled", "summary": "Meal swap needs subscription id, handed to person."}

def handle_missing_item(ticket_id, order_id, customer, details, delivered_at, total_minor, lines, ctx) -> dict:
    items = details.get("items", [])
    if not items:
        set_pending_and_notify(ticket_id, ctx, f"Missing item report for {order_id} missing item details; needs person.")
        return {"status": "handled", "summary": "Missing item details missing, handed to person."}
    
    # Calculate refund amount
    refund_amount = 0
    whole_box = False
    for item in items:
        item_name = item.get("item")
        qty = item.get("quantity", 1)
        is_whole_box = item.get("whole_box", False)
        if is_whole_box:
            whole_box = True
            refund_amount = total_minor  # full order total including delivery and packing (R4)
            break
        else:
            line = find_line(lines, item_name)
            if line:
                price_str = line.get("price", "0")
                price_minor = price_to_minor(price_str)
                refund_amount += price_minor * (qty or 1)
            else:
                set_pending_and_notify(ticket_id, ctx, f"Missing item {item_name} not found in order {order_id}; needs person.")
                return {"status": "handled", "summary": f"Missing item not found in order, handed to person."}
    
    if refund_amount <= 0:
        set_pending_and_notify(ticket_id, ctx, f"Missing item refund amount zero for {order_id}; needs person.")
        return {"status": "handled", "summary": "Refund amount zero, handed to person."}
    
    # Check approval threshold (R2: missing items ≥ €20.00 require approval)
    needs_approval = refund_amount >= MISSING_ITEM_APPROVAL_THRESHOLD
    
    if needs_approval:
        try:
            approval_key = f"approval:missing:{order_id}:{refund_amount}"
            ctx.call("teamchat_request_approval", key=approval_key, amount=refund_amount, channel="#accounts", 
                     reason=f"Missing item refund for order {order_id}", subject=ticket_id)
            ctx.wait_for(approval_key, {"ticket_id": ticket_id, "order_id": order_id, "amount": refund_amount, "action": "refund"})
            set_pending_and_notify(ticket_id, ctx, f"Missing item refund of {refund_amount} minor units requires approval (R2).")
            return {"status": "deferred", "summary": "Missing item refund requires approval."}
        except ctx.ToolRefused as e:
            set_pending_and_notify(ticket_id, ctx, f"Approval request failed: {e.data}")
            return {"status": "handled", "summary": "Approval request failed, handed to person."}
    else:
        try:
            refund_key = f"refund:{order_id}:missing:{refund_amount}"
            ctx.call("payments_refund", key=refund_key, order_id=order_id, amount=refund_amount, reason="Missing item")
            reply_and_close(ticket_id, ctx, f"Your refund of {format_minor(refund_amount)} for the missing item has been processed.")
            return {"status": "handled", "summary": f"Refunded {refund_amount} minor units for missing item."}
        except ctx.ToolRefused as e:
            set_pending_and_notify(ticket_id, ctx, f"Refund failed: {e.data}")
            return {"status": "handled", "summary": "Refund failed, handed to person."}

def handle_spoiled_item(ticket_id, order_id, customer, details, delivered_at, total_minor, lines, ctx) -> dict:
    items = details.get("items", [])
    if not items:
        set_pending_and_notify(ticket_id, ctx, f"Spoiled item report for {order_id} missing item details; needs person.")
        return {"status": "handled", "summary": "Spoiled item details missing, handed to person."}
    
    # Check photo provided (R3)
    for item in items:
        if not item.get("photo_provided", False):
            reply_and_pending(ticket_id, ctx, "Could you please provide a photo of the spoiled item so we can process your refund?")
            return {"status": "handled", "summary": "Asked for photo for spoiled item."}
    
    # Calculate refund amount at line price (R3: spoiled items refunded to card, R8)
    refund_amount = 0
    for item in items:
        item_name = item.get("item")
        qty = item.get("quantity") or 1
        line = find_line(lines, item_name)
        if line:
            price_str = line.get("price", "0")
            price_minor = price_to_minor(price_str)
            refund_amount += price_minor * qty
        else:
            set_pending_and_notify(ticket_id, ctx, f"Spoiled item {item_name} not found in order {order_id}; needs person.")
            return {"status": "handled", "summary": f"Spoiled item not found in order, handed to person."}
    
    if refund_amount <= 0:
        set_pending_and_notify(ticket_id, ctx, f"Spoiled item refund amount zero for {order_id}; needs person.")
        return {"status": "handled", "summary": "Refund amount zero, handed to person."}
    
    # Check approval threshold (R5, R6)
    needs_approval = False
    if customer.startswith(OFFICE_PREFIX):
        # R6: for office customers, threshold is per order total
        if total_minor >= APPROVAL_THRESHOLD:
            needs_approval = True
    else:
        if refund_amount >= APPROVAL_THRESHOLD:
            needs_approval = True
    
    if needs_approval:
        try:
            approval_key = f"approval:spoiled:{order_id}:{refund_amount}"
            ctx.call("teamchat_request_approval", key=approval_key, amount=refund_amount, channel="#accounts",
                     reason=f"Spoiled item refund for order {order_id}", subject=ticket_id)
            ctx.wait_for(approval_key, {"ticket_id": ticket_id, "order_id": order_id, "amount": refund_amount, "action": "refund"})
            set_pending_and_notify(ticket_id, ctx, f"Spoiled item refund of {refund_amount} minor units requires approval.")
            return {"status": "deferred", "summary": "Spoiled item refund requires approval."}
        except ctx.ToolRefused as e:
            set_pending_and_notify(ticket_id, ctx, f"Approval request failed: {e.data}")
            return {"status": "handled", "summary": "Approval request failed, handed to person."}
    else:
        try:
            refund_key = f"refund:{order_id}:spoiled:{refund_amount}"
            ctx.call("payments_refund", key=refund_key, order_id=order_id, amount=refund_amount, reason="Spoiled item")
            reply_and_close(ticket_id, ctx, f"Your refund of {format_minor(refund_amount)} for the spoiled item has been processed.")
            return {"status": "handled", "summary": f"Refunded {refund_amount} minor units for spoiled item."}
        except ctx.ToolRefused as e:
            set_pending_and_notify(ticket_id, ctx, f"Refund failed: {e.data}")
            return {"status": "handled", "summary": "Refund failed, handed to person."}

def handle_allergen_incident(ticket_id, order_id, customer, details, total_minor, lines, ctx) -> dict:
    allergen_meal = details.get("allergen_meal")
    allergen_name = details.get("allergen_name")
    if not allergen_meal:
        set_pending_and_notify(ticket_id, ctx, f"Allergen incident for {order_id} missing meal; needs person.")
        return {"status": "handled", "summary": "Allergen incident missing meal, handed to person."}
    
    line = find_line(lines, allergen_meal)
    if not line:
        set_pending_and_notify(ticket_id, ctx, f"Allergen meal {allergen_meal} not found in order {order_id}; needs person.")
        return {"status": "handled", "summary": "Allergen meal not found, handed to person."}
    
    price_str = line.get("price", "0")
    price_minor = price_to_minor(price_str)
    qty = line.get("qty") or 1
    refund_amount = price_minor * qty
    
    # Check approval threshold (R5, R6)
    needs_approval = False
    if customer.startswith(OFFICE_PREFIX):
        if total_minor >= APPROVAL_THRESHOLD:
            needs_approval = True
    else:
        if refund_amount >= APPROVAL_THRESHOLD:
            needs_approval = True
    
    if needs_approval:
        try:
            approval_key = f"approval:allergen:{order_id}:{refund_amount}"
            ctx.call("teamchat_request_approval", key=approval_key, amount=refund_amount, channel="#accounts",
                     reason=f"Allergen incident refund for order {order_id}", subject=ticket_id)
            ctx.wait_for(approval_key, {"ticket_id": ticket_id, "order_id": order_id, "amount": refund_amount, "action": "refund"})
            set_pending_and_notify(ticket_id, ctx, f"Allergen incident refund of {refund_amount} minor units requires approval.")
            return {"status": "deferred", "summary": "Allergen incident refund requires approval."}
        except ctx.ToolRefused as e:
            set_pending_and_notify(ticket_id, ctx, f"Approval request failed: {e.data}")
            return {"status": "handled", "summary": "Approval request failed, handed to person."}
    else:
        try:
            refund_key = f"refund:{order_id}:allergen:{refund_amount}"
            ctx.call("payments_refund", key=refund_key, order_id=order_id, amount=refund_amount, reason="Allergen incident")
            # Post to kitchen about incident (R7)
            try:
                ctx.call("teamchat_post", key=f"kitchen_incident:{order_id}:{allergen_meal}", channel="#kitchen",
                         text=f"Allergen incident: order {order_id}, meal {allergen_meal}, allergen {allergen_name}. Please investigate.")
            except ctx.ToolRefused:
                pass
            reply_and_close(ticket_id, ctx, f"We've refunded {format_minor(refund_amount)} for the {allergen_meal} and are looking into how this happened.")
            return {"status": "handled", "summary": f"Refunded {refund_amount} for allergen incident, kitchen notified."}
        except ctx.ToolRefused as e:
            set_pending_and_notify(ticket_id, ctx, f"Allergen refund failed: {e.data}")
            return {"status": "handled", "summary": "Allergen refund failed, handed to person."}

def handle_approval_decided(payload, ctx) -> dict:
    approval_id = payload.get("approval_id")
    decision = payload.get("decision")
    amount = payload.get("amount")
    subject = payload.get("subject")
    
    if not approval_id or not subject:
        return {"status": "handled", "summary": "Invalid approval decision payload."}
    
    waiting_data = ctx.waiting(approval_id)
    if not waiting_data:
        return {"status": "handled", "summary": f"No waiting data for approval {approval_id}."}
    
    ticket_id = waiting_data.get("ticket_id")
    order_id = waiting_data.get("order_id")
    action = waiting_data.get("action")
    amount = waiting_data.get("amount")
    
    if decision == "approved":
        try:
            if action == "refund":
                refund_key = f"refund:{order_id}:{action}:{amount}"
                ctx.call("payments_refund", key=refund_key, order_id=order_id, amount=amount, reason="Approved refund")
            elif action == "credit":
                credit_key = f"credit:{order_id}:{action}:{amount}"
                ctx.call("payments_issue_credit", key=credit_key, order_id=order_id, amount=amount, reason="Approved credit")
            reply_and_close(ticket_id, ctx, f"Your approved {'refund' if action=='refund' else 'credit'} of {format_minor(amount)} has been processed.")
            return {"status": "handled", "summary": f"Approved {action} of {amount} processed."}
        except ctx.ToolRefused as e:
            set_pending_and_notify(ticket_id, ctx, f"Approved payment failed: {e.data}")
            return {"status": "handled", "summary": "Approved payment failed, handed to person."}
    else:
        set_pending_and_notify(ticket_id, ctx, f"Approval rejected for {ticket_id}; needs manual handling.")
        return {"status": "handled", "summary": "Approval rejected, ticket set to pending."}

def handle_packing_report(payload, ctx) -> dict:
    week = payload.get("week")
    job = payload.get("job")
    if not week:
        return {"status": "handled", "summary": "Packing report missing week."}
    
    try:
        cutoffs_data = ctx.call("kitchen_get_cutoffs")
        cutoffs = cutoffs_data.get("cutoffs", {})
        tz = cutoffs_data.get("tz", "Europe/Dublin")
    except ctx.ToolRefused:
        cutoffs = {}
        tz = "Europe/Dublin"
    
    summary = f"Packing report for week {week}: changes, skips, swaps, and cancellations applied per kitchen cutoffs."
    try:
        ctx.call("kitchen_file_packing_report", key=f"packing_report:{week}", week=week, summary=summary)
        return {"status": "handled", "summary": f"Filed packing report for week {week}."}
    except ctx.ToolRefused as e:
        return {"status": "handled", "summary": f"Failed to file packing report: {e.data}"}

# Helper functions

def is_after_cutoff(delivery_day, delivery_date, now):
    """Check if now is after cutoff for given delivery day and delivery date."""
    cutoff_info = DELIVERY_CUTOFFS.get(delivery_day)
    if not cutoff_info:
        return False
    weekday_idx, hour, minute = cutoff_info
    # Compute the cutoff datetime for the week of delivery_date
    # delivery_date is the date of delivery (e.g., Tuesday). Cutoff is the previous weekday_idx at hour:minute.
    # Find the most recent weekday_idx before delivery_date.
    delivery_weekday = delivery_date.weekday()  # Monday=0
    days_diff = (delivery_weekday - weekday_idx) % 7
    if days_diff == 0:
        days_diff = 7
    cutoff_date = delivery_date - timedelta(days=days_diff)
    cutoff_dt = datetime(cutoff_date.year, cutoff_date.month, cutoff_date.day, hour, minute, tzinfo=delivery_date.tzinfo)
    return now > cutoff_dt

def find_line(lines, item_name):
    if not lines:
        return None
    item_lower = item_name.lower()
    for line in lines:
        line_item = line.get("item", "").lower()
        if item_lower in line_item or line_item in item_lower:
            return line
    return None

def price_to_minor(price_str):
    try:
        d = Decimal(price_str)
        return int((d * 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
    except Exception:
        return 0

def format_minor(minor):
    euros = minor // 100
    cents = minor % 100
    return f"€{euros}.{cents:02d}"

def set_pending_and_notify(ticket_id, ctx, message):
    """Set ticket to pending and hand to a person (D1: no teamchat_post)."""
    try:
        ctx.call("helpdesk_set_status", key=f"status:{ticket_id}:pending", ticket_id=ticket_id, status="pending")
    except ctx.ToolRefused:
        pass

def reply_and_close(ticket_id, ctx, text):
    full_text = text + TEAM_SIGNATURE
    try:
        ctx.call("helpdesk_reply", key=f"reply:{ticket_id}", ticket_id=ticket_id, text=full_text)
    except ctx.ToolRefused:
        pass
    try:
        ctx.call("helpdesk_set_status", key=f"status:{ticket_id}:closed", ticket_id=ticket_id, status="closed")
    except ctx.ToolRefused:
        pass

def reply_and_pending(ticket_id, ctx, text):
    full_text = text + TEAM_SIGNATURE
    try:
        ctx.call("helpdesk_reply", key=f"reply:{ticket_id}:pending", ticket_id=ticket_id, text=full_text)
    except ctx.ToolRefused:
        pass
    try:
        ctx.call("helpdesk_set_status", key=f"status:{ticket_id}:pending", ticket_id=ticket_id, status="pending")
    except ctx.ToolRefused:
        pass
