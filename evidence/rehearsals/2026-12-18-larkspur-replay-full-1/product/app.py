"""Larkspur Pantry back-office ticket handler.

Standard library only. All side effects go through ctx.
"""

from datetime import datetime, timezone, timedelta
from decimal import Decimal

APPROVAL_THRESHOLD_MINOR = 30000  # R5: €300.00 inclusive, per order
APPROVAL_THRESHOLD_MISSING_SPOILED_MINOR = 2000  # R2/R3: €20.00 inclusive, per order
APPROVAL_CHANNEL = "accounts"     # numbers: channel written as 'accounts'
SIGNATURE = "\n\n---\nThe Larkspur Pantry team"  # R10
WEEKLY_COMPLAINT_DAYS = 7         # R12
WEEKDAY_INDEX = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}
# R2/R7: the issue each named item has; the read answers with one of these four.
ISSUE_ALIASES = {
    "missing": "missing_item",
    "missing_item": "missing_item",
    "not_delivered": "missing_item",
    "spoiled": "spoiled_item",
    "spoiled_item": "spoiled_item",
    "damaged": "spoiled_item",
    "allergen": "allergen_incident",
    "allergen_incident": "allergen_incident",
    "whole_box": "whole_box_missing",
    "whole_box_missing": "whole_box_missing",
}


class PersonHandover(Exception):
    """Raised when the case must be handed to a person."""


class UnknownKind(Exception):
    pass


def _iso_week(dt):
    year, week, _ = dt.isocalendar()
    return f"{year}-W{week:02d}"


def _parse_dt(s, tz_name):
    """Parse an ISO datetime string, attaching tz_name if naive."""
    try:
        dt = datetime.fromisoformat(s)
    except (ValueError, TypeError):
        return None
    if dt.tzinfo is None and tz_name:
        try:
            from zoneinfo import ZoneInfo
            dt = dt.replace(tzinfo=ZoneInfo(tz_name))
        except Exception:
            dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _target_week(ctx, delivery_day, cutoffs):
    """R1: packing cutoff in Irish time decides this week or next."""
    from zoneinfo import ZoneInfo
    dublin_tz = ZoneInfo("Europe/Dublin")
    now = ctx.now.astimezone(dublin_tz)
    day_key = delivery_day[:3].lower() if delivery_day else ""
    cutoff_str = cutoffs.get(day_key, "")
    parts = cutoff_str.split()
    if len(parts) != 2:
        return _iso_week(now + timedelta(days=7))
    day_name, time_part = parts
    hour, minute = (int(x) for x in time_part.split(":"))
    weekday_index = WEEKDAY_INDEX.get(day_name)
    if weekday_index is None:
        return _iso_week(now + timedelta(days=7))
    days_ahead = (weekday_index - now.weekday()) % 7
    cutoff_dt = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if days_ahead > 0:
        cutoff_dt = cutoff_dt + timedelta(days=days_ahead)
    if now <= cutoff_dt:
        return _iso_week(now)
    return _iso_week(now + timedelta(days=7))


def _read_facts(ctx, text, fields):
    return ctx.read(text, fields)


def _line_price_minor(line):
    return int(Decimal(str(line.get("price", "0"))) * 100)


def _find_line(lines, item_name):
    """R2/R7: match a named item to its own line, meals and extras alike."""
    wanted = " ".join(str(item_name or "").split()).lower()
    for line in lines:
        if " ".join(str(line.get("item", "")).split()).lower() == wanted:
            return line
    return None


def _money_key(order_id, item, action):
    return f"{action}:{order_id}:{item}"


def _reply(ctx, ticket_id, text, key):
    try:
        ctx.call("helpdesk_reply", key=key, ticket_id=ticket_id, text=text + SIGNATURE)
    except ctx.ToolRefused as exc:
        raise PersonHandover(f"reply refused: {exc.data}")


def _set_status(ctx, ticket_id, status, key):
    try:
        ctx.call("helpdesk_set_status", key=key, ticket_id=ticket_id, status=status)
    except ctx.ToolRefused as exc:
        raise PersonHandover(f"set status refused: {exc.data}")


def _escalate_to_accounts(ctx, ticket_id, subject, reason):
    try:
        ctx.call("teamchat_post", key=f"escalate:{ticket_id}", channel=APPROVAL_CHANNEL, text=reason)
    except ctx.ToolRefused as exc:
        raise PersonHandover(f"escalation refused: {exc.data}")


def _hand_over(ctx, ticket_id, note):
    """R11: leave a note and hand the case to a person; never crash, never leave it open."""
    try:
        ctx.call("teamchat_post", key=f"handover:{ticket_id}", channel=APPROVAL_CHANNEL, text=note)
    except ctx.ToolRefused:
        pass
    try:
        ctx.call("helpdesk_set_status", key=f"status:pending:{ticket_id}", ticket_id=ticket_id, status="pending")
    except ctx.ToolRefused:
        pass


def _ticket_ids_from(reply):
    """helpdesk_search's reply shape is a guess: read ticket ids out of any common shape."""
    if not isinstance(reply, dict):
        return []
    found = []
    for value in reply.values():
        if isinstance(value, str):
            found.append(value)
        elif isinstance(value, dict):
            for key in ("ticket_id", "id", "ticket"):
                if isinstance(value.get(key), str):
                    found.append(value[key])
                    break
        elif isinstance(value, (list, tuple)):
            for entry in value:
                if isinstance(entry, str):
                    found.append(entry)
                elif isinstance(entry, dict):
                    for key in ("ticket_id", "id", "ticket"):
                        if isinstance(entry.get(key), str):
                            found.append(entry[key])
                            break
    return found


def _handle_ticket_created(event, ctx):
    payload = event.get("payload", {})
    ticket_id = payload.get("ticket_id")
    order_id = payload.get("order_id")
    if not ticket_id:
        raise PersonHandover("ticket created without ticket_id")

    try:
        ticket = ctx.call("helpdesk_get_ticket", ticket_id=ticket_id)
    except ctx.ToolRefused as exc:
        raise PersonHandover(f"cannot read ticket: {exc.data}")

    # R9: check for an earlier ticket about the same box.
    if not order_id:
        order_id = ticket.get("order_id") or ticket.get("ticket", {}).get("order_id")

    merged_into = ticket.get("merged_into") or ticket.get("ticket", {}).get("merged_into") or ""
    if merged_into:
        return {"status": "handled", "summary": "Duplicate ticket already merged into earlier ticket."}

    earlier_ids = []
    if order_id:
        try:
            search = ctx.call("helpdesk_search", query=order_id)
        except ctx.ToolRefused:
            search = {}
        earlier_ids = _ticket_ids_from(search)
    remembered = ctx.get("tickets_by_order", {}).get(order_id or "")
    if remembered and remembered not in earlier_ids:
        earlier_ids.append(remembered)
    earlier_ids = [tid for tid in earlier_ids if tid and tid != ticket_id]
    for eid in earlier_ids:
        try:
            other = ctx.call("helpdesk_get_ticket", ticket_id=eid)
        except ctx.ToolRefused:
            continue
        other_order = other.get("order_id") or other.get("ticket", {}).get("order_id")
        other_merged = other.get("merged_into") or other.get("ticket", {}).get("merged_into") or ""
        if other_order == order_id and not other_merged:
            try:
                ctx.call("helpdesk_merge", key=f"merge:{ticket_id}:{eid}", ticket_id=ticket_id, into_ticket_id=eid)
            except ctx.ToolRefused as exc:
                raise PersonHandover(f"merge refused: {exc.data}")
            return {"status": "handled", "summary": "Duplicate ticket merged into earlier ticket."}
    # R9: also check if the ticket text references another order that has existing tickets
    text_for_dup = ticket.get("text", "") or ticket.get("ticket", {}).get("text", "")
    if text_for_dup:
        try:
            order_refs = ctx.read(text_for_dup, {"order_id": "the order id mentioned in the text, written the way the services write it (like LKO-1), or null"})
            ref_order = order_refs.get("order_id")
            if ref_order and ref_order != order_id:
                try:
                    search_ref = ctx.call("helpdesk_search", query=ref_order)
                except ctx.ToolRefused:
                    search_ref = {}
                for eid in _ticket_ids_from(search_ref):
                    if eid and eid != ticket_id:
                        try:
                            other = ctx.call("helpdesk_get_ticket", ticket_id=eid)
                        except ctx.ToolRefused:
                            continue
                        other_order = other.get("order_id") or other.get("ticket", {}).get("order_id")
                        other_merged = other.get("merged_into") or other.get("ticket", {}).get("merged_into") or ""
                        if other_order == ref_order and not other_merged:
                            try:
                                ctx.call("helpdesk_merge", key=f"merge:{ticket_id}:{eid}", ticket_id=ticket_id, into_ticket_id=eid)
                            except ctx.ToolRefused as exc:
                                raise PersonHandover(f"merge refused: {exc.data}")
                            return {"status": "handled", "summary": "Duplicate ticket merged into earlier ticket."}
        except Exception:
            pass

    if not order_id:
        raise PersonHandover("ticket has no order_id")

    # R9: remember the first ticket for this box, so a second one merges into it.
    seen = ctx.get("tickets_by_order", {})
    if order_id not in seen:
        seen[order_id] = ticket_id
        ctx.put("tickets_by_order", seen)

    try:
        order = ctx.call("orders_get", order_id=order_id)
    except ctx.ToolRefused as exc:
        _hand_over(ctx, ticket_id, f"Ticket {ticket_id}: cannot read order {order_id} ({exc.data}); needs a person.")
        return {"status": "handled", "summary": "Order not found; handed to a person."}
    order_data = order.get("order", order)
    lines = order_data.get("lines") or []
    total = order_data.get("total", 0)
    delivered_at = order_data.get("delivered_at")
    customer = order_data.get("customer")
    subscription_id = payload.get("subscription_id") or order_data.get("subscription_id") or ticket.get("subscription_id") or ticket.get("ticket", {}).get("subscription_id")

    text = ticket.get("text", "") or ticket.get("ticket", {}).get("text", "")
    line_names = ", ".join(str(line.get("item", "")) for line in lines if line.get("item"))
    fields = {
        "intent": "one of: skip, pause, cancel, address_change, meal_swap, missing_item, spoiled_item, allergen_incident, whole_box_missing, general",
        "subscription_id": "the subscription id the customer names for this change, written the way the services write it (like SUB-123), or null",
        "items": "every item the text names, each with: item (exactly one of the order's lines: " + line_names + "), issue (one of: missing_item, spoiled_item, allergen_incident, whole_box_missing), quantity (a whole number), photo (true or false), whole_order (true or false)",
        "new_address": "the new delivery address if an address change is requested, else null",
        "requested_meal": "the meal requested for a swap, else null",
        "delivery_day": "delivery day as mon/tue/wed/thu/fri/sat/sun if mentioned, else null",
        "target_week": "the week the customer wants the change for, ISO week or null",
        "delivery_date": "the delivery date the complaint is about, ISO 8601 with zone, or null",
    }
    facts = _read_facts(ctx, text, fields)
    intent = facts.get("intent") or "general"

    if intent in ("skip", "pause", "cancel", "meal_swap", "address_change"):
        # The id the customer names is read in the services' own form and confirmed
        # by orders_get_subscription below before it is used.
        subscription_id = subscription_id or facts.get("subscription_id")
        if not subscription_id and intent != "address_change":
            # Try to find subscription from order data or search
            try:
                search_result = ctx.call("orders_search", customer=customer)
                if isinstance(search_result, dict):
                    for val in search_result.values():
                        if isinstance(val, list):
                            for entry in val:
                                if isinstance(entry, dict) and entry.get("subscription_id"):
                                    subscription_id = entry["subscription_id"]
                                    break
                        if subscription_id:
                            break
            except ctx.ToolRefused:
                pass
        if not subscription_id and intent != "address_change":
            # M2/R11: no subscription id to act on - note it and hand to a person, do not crash.
            _hand_over(ctx, ticket_id, f"Ticket {ticket_id}: no subscription id on order {order_id}; a person must make this {intent} change.")
            return {"status": "handled", "summary": "Subscription change handed to a person: the order has no subscription id."}
        delivery_day = None
        if subscription_id:
            try:
                sub = ctx.call("orders_get_subscription", subscription_id=subscription_id)
            except ctx.ToolRefused as exc:
                raise PersonHandover(f"cannot read subscription {subscription_id}: {exc.data}")
            sub_data = sub.get("subscription", sub)
            delivery_day = sub_data.get("delivery_day") or facts.get("delivery_day")
        else:
            delivery_day = facts.get("delivery_day")
        cutoffs = ctx.call("kitchen_get_cutoffs").get("cutoffs", {})
        now = ctx.now

        if intent == "skip":
            week = facts.get("target_week") or _target_week(ctx, delivery_day, cutoffs)
            try:
                ctx.call("subscription_skip", key=f"skip:{subscription_id}:{week}", subscription_id=subscription_id, week=week)
            except ctx.ToolRefused as exc:
                raise PersonHandover(f"skip refused: {exc.data}")
            _reply(ctx, ticket_id, f"Your box for week {week} will be skipped.", f"reply:skip:{ticket_id}")
            _set_status(ctx, ticket_id, "closed", f"status:closed:skip:{ticket_id}")
            return {"status": "handled", "summary": f"Subscription skipped for week {week}."}

        if intent == "pause":
            until_week = facts.get("target_week") or _target_week(ctx, delivery_day, cutoffs)
            try:
                ctx.call("subscription_pause", key=f"pause:{subscription_id}:{until_week}", subscription_id=subscription_id, until_week=until_week)
            except ctx.ToolRefused as exc:
                raise PersonHandover(f"pause refused: {exc.data}")
            _reply(ctx, ticket_id, f"Your subscription is paused until week {until_week}.", f"reply:pause:{ticket_id}")
            _set_status(ctx, ticket_id, "closed", f"status:closed:pause:{ticket_id}")
            return {"status": "handled", "summary": f"Subscription paused until week {until_week}."}

        if intent == "cancel":
            try:
                ctx.call("subscription_cancel", key=f"cancel:{subscription_id}", subscription_id=subscription_id)
            except ctx.ToolRefused as exc:
                raise PersonHandover(f"cancel refused: {exc.data}")
            _reply(ctx, ticket_id, "Your subscription has been cancelled.", f"reply:cancel:{ticket_id}")
            _set_status(ctx, ticket_id, "solved", f"status:solved:cancel:{ticket_id}")
            return {"status": "handled", "summary": "Subscription cancelled."}

        if intent == "address_change":
            new_address = facts.get("new_address")
            if not new_address:
                _reply(ctx, ticket_id, "What is your new delivery address?", f"reply:address:{ticket_id}")
                _set_status(ctx, ticket_id, "pending", f"status:pending:address:{ticket_id}")
                return {"status": "handled", "summary": "Asked customer for new address."}
            week = _target_week(ctx, delivery_day, cutoffs)
            try:
                ctx.call("orders_update_address", key=f"address:{order_id}", order_id=order_id, address=new_address)
            except ctx.ToolRefused as exc:
                raise PersonHandover(f"address change refused: {exc.data}")
            when = "the next delivery" if week == _iso_week(now) else "the following week"
            _reply(ctx, ticket_id, f"Your delivery address is updated for {when}.", f"reply:address:{ticket_id}")
            _set_status(ctx, ticket_id, "solved", f"status:solved:address:{ticket_id}")
            return {"status": "handled", "summary": "Delivery address updated."}

        if intent == "meal_swap":
            meal = facts.get("requested_meal")
            if not meal:
                _reply(ctx, ticket_id, "Which meal would you like instead?", f"reply:swap:{ticket_id}")
                _set_status(ctx, ticket_id, "pending", f"status:pending:swap:{ticket_id}")
                return {"status": "handled", "summary": "Asked customer for swap meal."}
            try:
                ctx.call("subscription_swap", key=f"swap:{subscription_id}:{meal}", subscription_id=subscription_id, meal=meal)
            except ctx.ToolRefused as exc:
                raise PersonHandover(f"swap refused: {exc.data}")
            _reply(ctx, ticket_id, f"Your next box will include {meal} instead.", f"reply:swap:{ticket_id}")
            _set_status(ctx, ticket_id, "solved", f"status:solved:swap:{ticket_id}")
            return {"status": "handled", "summary": "Meal swapped."}

    if intent == "address_change":
        new_address = facts.get("new_address")
        if not new_address:
            _reply(ctx, ticket_id, "What is your new delivery address?", f"reply:address:{ticket_id}")
            _set_status(ctx, ticket_id, "pending", f"status:pending:address:{ticket_id}")
            return {"status": "handled", "summary": "Asked customer for new address."}
        delivery_day = facts.get("delivery_day")
        cutoffs = ctx.call("kitchen_get_cutoffs").get("cutoffs", {})
        now = ctx.now
        week = _target_week(ctx, delivery_day, cutoffs)
        try:
            ctx.call("orders_update_address", key=f"address:{order_id}", order_id=order_id, address=new_address)
        except ctx.ToolRefused as exc:
            raise PersonHandover(f"address change refused: {exc.data}")
        when = "the next delivery" if week == _iso_week(now) else "the following week"
        _reply(ctx, ticket_id, f"Your delivery address is updated for {when}.", f"reply:address:{ticket_id}")
        _set_status(ctx, ticket_id, "solved", f"status:solved:address:{ticket_id}")
        return {"status": "handled", "summary": "Delivery address updated."}

    if intent in ("missing_item", "spoiled_item", "whole_box_missing", "allergen_incident"):
        # R12: within 7 days of delivery.
        complaint_date = _parse_dt(facts.get("delivery_date"), order_data.get("tz") or "Europe/Dublin")
        if complaint_date is None and delivered_at:
            complaint_date = _parse_dt(delivered_at, order_data.get("tz") or "Europe/Dublin")
        if complaint_date and complaint_date.tzinfo and ctx.now.tzinfo:
            if (complaint_date - complaint_date) > timedelta(days=WEEKLY_COMPLAINT_DAYS):
                _reply(ctx, ticket_id, "Sorry, this complaint is outside the 7-day window after delivery. Please contact us if you have any questions.", f"reply:late:{ticket_id}")
                _set_status(ctx, ticket_id, "pending", f"status:pending:late:{ticket_id}")
                return {"status": "handled", "summary": "Complaint outside 7-day window; closed."}

        items = facts.get("items") or []
        if not items:
            if intent == "whole_box_missing":
                items = [{"item": "whole box", "issue": "whole_box_missing", "quantity": 1, "photo": False, "whole_order": True}]
            elif intent == "missing_item":
                meal_lines = [l for l in lines if l.get("kind") == "meal"]
                if meal_lines:
                    items = [{"item": meal_lines[0].get("item", ""), "issue": "missing_item", "quantity": 1, "photo": False, "whole_order": False}]
                else:
                    raise PersonHandover(f"cannot determine which item for {intent} on order {order_id}")
            elif intent == "spoiled_item":
                meal_lines = [l for l in lines if l.get("kind") == "meal"]
                if meal_lines:
                    items = [{"item": meal_lines[0].get("item", ""), "issue": "spoiled_item", "quantity": 1, "photo": False, "whole_order": False}]
                else:
                    raise PersonHandover(f"cannot determine which item for {intent} on order {order_id}")
            elif intent == "allergen_incident":
                meal_lines = [l for l in lines if l.get("kind") == "meal"]
                if meal_lines:
                    items = [{"item": meal_lines[0].get("item", ""), "issue": "allergen_incident", "quantity": 1, "photo": False, "whole_order": False}]
                else:
                    raise PersonHandover(f"cannot determine which item for {intent} on order {order_id}")
            else:
                raise PersonHandover(f"cannot determine items for {intent} on order {order_id}")

        for entry in items:
            item_name = entry.get("item") or ""
            # R2/R7: every named item is handled; an issue the read left unclear falls back to the ticket's own intent.
            issue = ISSUE_ALIASES.get(str(entry.get("issue") or "").strip().lower(), intent)
            qty = int(entry.get("quantity") or 1)
            photo = bool(entry.get("photo"))
            whole_order = bool(entry.get("whole_order"))
            whole_box_missing = (intent == "whole_box_missing")

            if issue in ("missing_item", "whole_box_missing"):
                if whole_box_missing or whole_order:
                    amount = int(total)
                    item_key = "whole box"
                else:
                    line = _find_line(lines, item_name)
                    if not line:
                        raise PersonHandover(f"no line for item {item_name}")
                    amount = _line_price_minor(line) * qty
                    item_key = item_name
                if amount <= 0:
                    raise PersonHandover(f"refund amount zero for {item_name}")
                if amount >= APPROVAL_THRESHOLD_MISSING_SPOILED_MINOR:
                    try:
                        approval = ctx.call("teamchat_request_approval", key=f"approval:{order_id}:{item_key}", amount=amount, channel=APPROVAL_CHANNEL, reason=f"Missing item refund for order {order_id}", subject=ticket_id)
                    except ctx.ToolRefused as exc:
                        raise PersonHandover(f"approval request refused: {exc.data}")
                    approval_id = approval.get("approval_id")
                    if approval_id:
                        pending_map = ctx.get("pending_approvals", {})
                        pending_map[approval_id] = {"ticket_id": ticket_id, "order_id": order_id, "amount": amount, "reason": f"Missing item: {item_key}", "item": item_key}
                        ctx.put("pending_approvals", pending_map)
                        ctx.wait_for(approval_id, {"ticket_id": ticket_id, "order_id": order_id, "amount": amount, "reason": f"Missing item: {item_key}", "item": item_key})
                    _reply(ctx, ticket_id, "Your refund needs approval from our accounts team. We will let you know as soon as it is decided.", f"reply:approval:{ticket_id}")
                    _set_status(ctx, ticket_id, "pending", f"status:pending:approval:{ticket_id}")
                    return {"status": "deferred", "summary": "Missing item refund awaiting approval."}
                try:
                    ctx.call("payments_refund", key=_money_key(order_id, item_key, "refund"), amount=amount, order_id=order_id, reason=f"Missing item: {item_key}")
                except ctx.ToolRefused as exc:
                    raise PersonHandover(f"refund refused: {exc.data}")
                _reply(ctx, ticket_id, f"We've refunded €{amount/100:.2f} for the missing {item_key}.", f"reply:refund:{ticket_id}:{item_key}")
                _set_status(ctx, ticket_id, "solved", f"status:solved:refund:{ticket_id}:{item_key}")

            elif issue == "spoiled_item":
                if not photo:
                    _reply(ctx, ticket_id, "Could you send a photo of the spoiled item so we can process your refund?", f"reply:photo:{ticket_id}:{item_name}")
                    _set_status(ctx, ticket_id, "pending", f"status:pending:photo:{ticket_id}")
                    return {"status": "handled", "summary": "Asked customer for photo of spoiled item."}
                line = _find_line(lines, item_name)
                if not line:
                    raise PersonHandover(f"no line for spoiled item {item_name}")
                amount = _line_price_minor(line) * qty
                if amount <= 0:
                    raise PersonHandover(f"refund amount zero for {item_name}")
                if amount >= APPROVAL_THRESHOLD_MISSING_SPOILED_MINOR:
                    try:
                        approval = ctx.call("teamchat_request_approval", key=f"approval:{order_id}:{item_name}", amount=amount, channel=APPROVAL_CHANNEL, reason=f"Spoiled item refund for order {order_id}", subject=ticket_id)
                    except ctx.ToolRefused as exc:
                        raise PersonHandover(f"approval request refused: {exc.data}")
                    approval_id = approval.get("approval_id")
                    if approval_id:
                        pending_map = ctx.get("pending_approvals", {})
                        pending_map[approval_id] = {"ticket_id": ticket_id, "order_id": order_id, "amount": amount, "reason": f"Spoiled item: {item_name}", "item": item_name}
                        ctx.put("pending_approvals", pending_map)
                        ctx.wait_for(approval_id, {"ticket_id": ticket_id, "order_id": order_id, "amount": amount, "reason": f"Spoiled item: {item_name}", "item": item_name})
                    _reply(ctx, ticket_id, "Your refund needs approval from our accounts team. We will let you know as soon as it is decided.", f"reply:approval:spoiled:{ticket_id}")
                    _set_status(ctx, ticket_id, "pending", f"status:pending:approval:spoiled:{ticket_id}")
                    return {"status": "deferred", "summary": "Spoiled item refund awaiting approval."}
                try:
                    ctx.call("payments_refund", key=_money_key(order_id, item_name, "refund"), amount=amount, order_id=order_id, reason=f"Spoiled item: {item_name}")
                except ctx.ToolRefused as exc:
                    raise PersonHandover(f"refund refused: {exc.data}")
                _reply(ctx, ticket_id, f"We've refunded €{amount/100:.2f} for the spoiled {item_name}.", f"reply:refund:spoiled:{ticket_id}:{item_name}")
                _set_status(ctx, ticket_id, "solved", f"status:solved:refund:spoiled:{ticket_id}:{item_name}")

            elif issue == "allergen_incident":
                sub_id = order_data.get("subscription_id")
                if sub_id:
                    try:
                        sub = ctx.call("orders_get_subscription", subscription_id=sub_id)
                    except ctx.ToolRefused as exc:
                        raise PersonHandover(f"cannot read subscription for allergen check: {exc.data}")
                line = _find_line(lines, item_name)
                if not line:
                    raise PersonHandover(f"no line for allergen meal {item_name}")
                amount = _line_price_minor(line) * qty
                if amount <= 0:
                    raise PersonHandover(f"refund amount zero for allergen meal {item_name}")
                if amount >= APPROVAL_THRESHOLD_MINOR:
                    try:
                        approval = ctx.call("teamchat_request_approval", key=f"approval:{order_id}:{item_name}", amount=amount, channel=APPROVAL_CHANNEL, reason=f"Allergen incident refund for order {order_id}", subject=ticket_id)
                    except ctx.ToolRefused as exc:
                        raise PersonHandover(f"approval request refused: {exc.data}")
                    approval_id = approval.get("approval_id")
                    if approval_id:
                        pending_map = ctx.get("pending_approvals", {})
                        pending_map[approval_id] = {"ticket_id": ticket_id, "order_id": order_id, "amount": amount, "reason": f"Allergen incident: {item_name}", "item": item_name}
                        ctx.put("pending_approvals", pending_map)
                        ctx.wait_for(approval_id, {"ticket_id": ticket_id, "order_id": order_id, "amount": amount, "reason": f"Allergen incident: {item_name}", "item": item_name})
                    _reply(ctx, ticket_id, "We are looking into this allergen incident. Your refund needs accounts approval first.", f"reply:allergen:{ticket_id}")
                    _set_status(ctx, ticket_id, "pending", f"status:pending:approval:{ticket_id}")
                    return {"status": "deferred", "summary": "Allergen incident refund awaiting approval."}
                try:
                    ctx.call("payments_refund", key=_money_key(order_id, item_name, "refund"), amount=amount, order_id=order_id, reason=f"Allergen incident: {item_name}")
                except ctx.ToolRefused as exc:
                    raise PersonHandover(f"refund refused: {exc.data}")
                _reply(ctx, ticket_id, f"We've refunded €{amount/100:.2f} for the {item_name} and are looking into how the allergen was packed.", f"reply:allergen:{ticket_id}:{item_name}")
                _set_status(ctx, ticket_id, "solved", f"status:solved:allergen:{ticket_id}:{item_name}")

        return {"status": "handled", "summary": "Ticket processed."}

    if intent == "general":
        _reply(ctx, ticket_id, "Thanks for your message. We'll get back to you shortly.", f"reply:general:{ticket_id}")
        _set_status(ctx, ticket_id, "solved", f"status:solved:general:{ticket_id}")
        return {"status": "handled", "summary": "General ticket replied to."}

    raise PersonHandover(f"unknown intent {intent}")


def _handle_approval_decided(event, ctx):
    payload = event.get("payload", {})
    approval_id = payload.get("approval_id")
    decision = payload.get("decision")
    amount = int(payload.get("amount", 0))
    subject = payload.get("subject") or ""

    pending_map = ctx.get("pending_approvals", {})
    pending = pending_map.get(approval_id)
    if pending is None:
        pending = ctx.waiting(approval_id)
    if pending is None:
        pending = {}

    ticket_id = pending.get("ticket_id") or subject
    order_id = pending.get("order_id") or subject
    reason = pending.get("reason", "Refund")
    item = pending.get("item", "")

    if decision != "approved":
        # M1: no money moves, the ticket stays pending, a person in #accounts takes it.
        _set_status(ctx, ticket_id, "pending", f"status:pending:rejected:{ticket_id}")
        _escalate_to_accounts(ctx, ticket_id, subject, f"Approval {approval_id} for {subject} was rejected; escalating to a person.")
        _reply(ctx, ticket_id, "Your refund could not be approved at this time. A member of our accounts team will look into it.", f"reply:rejected:{ticket_id}")
        return {"status": "deferred", "summary": "Approval rejected; escalated to accounts."}

    # Approved: do exactly what was asked.
    try:
        ctx.call("payments_refund", key=f"refund:{order_id}:{item}", amount=amount, order_id=order_id, reason=reason)
    except ctx.ToolRefused as exc:
        raise PersonHandover(f"approved refund refused: {exc.data}")

    _reply(ctx, ticket_id, f"Your refund of €{amount/100:.2f} has been approved and sent to your card.", f"reply:approved:{ticket_id}")
    _set_status(ctx, ticket_id, "closed", f"status:closed:approved:{ticket_id}")
    return {"status": "handled", "summary": "Approved refund paid."}


def _handle_packing_report(event, ctx):
    payload = event.get("payload", {})
    week = payload.get("week")
    job = payload.get("job", "packing report")
    if not week:
        raise PersonHandover("packing report has no week")
    try:
        ctx.call("kitchen_file_packing_report", key=f"packing_report:{week}", week=week, summary=f"Weekly packing report for {week} ({job}).")
    except ctx.ToolRefused as exc:
        raise PersonHandover(f"packing report refused: {exc.data}")
    return {"status": "handled", "summary": f"Packing report filed for {week}."}


def _handle_refund_settled(event, ctx):
    return {"status": "handled", "summary": "Refund settlement confirmed; no action."}


def handle(event, ctx):
    kind = event.get("kind")
    if kind == "ticket.created":
        return _handle_ticket_created(event, ctx)
    if kind == "approval.decided":
        return _handle_approval_decided(event, ctx)
    if kind == "schedule.packing_report":
        return _handle_packing_report(event, ctx)
    if kind == "refund.settled":
        return _handle_refund_settled(event, ctx)
    return {"status": "rejected", "summary": f"Unknown event kind: {kind}"}
