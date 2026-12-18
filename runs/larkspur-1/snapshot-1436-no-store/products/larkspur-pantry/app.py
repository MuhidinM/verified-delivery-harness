from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

APPROVAL_THRESHOLD_MINOR = 30000  # R1: €300.00 inclusive
ACCOUNTS_CHANNEL = "#accounts"
SIGNATURE = "The Larkspur Pantry team"
IRISH_TZ = ZoneInfo("Europe/Dublin")

_DAY_NAMES = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
_CUTOFF_DAY = {"tue": "sun", "thu": "tue", "sat": "thu"}  # R4


def _parse_cutoff_time(text):
    """Parse 'sun 18:00' into a time object."""
    _, time_part = text.split()
    hour, minute = time_part.split(":")
    return time(int(hour), int(minute))


def _cutoff_datetime(delivery_day, cutoffs, now_irish):
    """Return the most recent cutoff datetime (aware, Irish time) that has passed."""
    cutoff_time = _parse_cutoff_time(cutoffs[delivery_day])
    cutoff_day_name = _CUTOFF_DAY[delivery_day]
    today = now_irish.date()
    days_since = (today.weekday() - _DAY_NAMES.index(cutoff_day_name)) % 7
    cutoff_date = today - timedelta(days=days_since)
    return datetime.combine(cutoff_date, cutoff_time, tzinfo=IRISH_TZ)


def _after_cutoff(delivery_day, cutoffs, now):
    now_irish = now.astimezone(IRISH_TZ)
    cutoff = _cutoff_datetime(delivery_day, cutoffs, now_irish)
    return now_irish > cutoff


def _next_delivery_date_after_cutoff(delivery_day, cutoffs, now):
    """Date of the next delivery on delivery_day after the relevant cutoff.
    If the cutoff has not yet passed (e.g. before 18:00 on cutoff day),
    the upcoming delivery is still open."""
    now_irish = now.astimezone(IRISH_TZ)
    cutoff = _cutoff_datetime(delivery_day, cutoffs, now_irish)
    if now_irish <= cutoff:
        return _upcoming_delivery_date(delivery_day, now)
    target = _DAY_NAMES.index(delivery_day)
    days_ahead = (target - cutoff.date().weekday()) % 7
    if days_ahead == 0:
        days_ahead = 7
    return cutoff.date() + timedelta(days=days_ahead)


def _next_delivery_date(delivery_day, cutoffs, now):
    """Date of the next delivery on `delivery_day` strictly after the most recent cutoff."""
    now_irish = now.astimezone(IRISH_TZ)
    cutoff = _cutoff_datetime(delivery_day, cutoffs, now_irish)
    target = _DAY_NAMES.index(delivery_day)
    days_ahead = (target - cutoff.date().weekday()) % 7
    if days_ahead == 0:
        days_ahead = 7
    return cutoff.date() + timedelta(days=days_ahead)


def _week_label(date_obj):
    return date_obj.isoformat()


def _upcoming_delivery_date(delivery_day, now):
    """Date of the next delivery on delivery_day strictly after now (Irish time)."""
    now_irish = now.astimezone(IRISH_TZ)
    target = _DAY_NAMES.index(delivery_day)
    days_ahead = (target - now_irish.date().weekday()) % 7
    if days_ahead == 0:
        days_ahead = 7
    return now_irish.date() + timedelta(days=days_ahead)


def _find_next_order(customer_id, current_order_id, ctx):
    """Find the next order for a customer, excluding the current one."""
    result = ctx.call("orders_search", customer=customer_id)
    for oid in result.get("order_ids", []):
        if oid != current_order_id:
            return oid
    return None


def _signed(text):
    return f"{text}\n\n---\n{SIGNATURE}"


def _key(action, *parts):
    return ":".join([action] + [str(p) for p in parts])


def _classify(text, ctx):
    return ctx.read(
        text,
        {
            "request_type": "skip, pause, cancel, address change, meal swap, missing item, spoiled item, or other",
            "meal": "which meal it is about, or null",
            "photo_provided": "true if the customer attached or mentioned a photo, false otherwise",
            "new_address": "the new delivery address the customer wants, or null",
        },
    )


def _find_duplicate(ticket_id, order_id, issue_type, ctx):
    result = ctx.call("helpdesk_search", query=f"order:{order_id}")
    for other_id in result.get("ticket_ids", []):
        if other_id == ticket_id:
            continue
        other = ctx.call("helpdesk_get_ticket", ticket_id=other_id)
        if other.get("merged_into"):
            continue
        other_text = other.get("text", "")
        other_cls = ctx.read(other_text, {
            "request_type": "skip, pause, cancel, address change, meal swap, missing item, spoiled item, or other",
        })
        if other_cls.get("request_type") == issue_type:
            return other_id
    return None


def _reply(ctx, ticket_id, text, key):
    ctx.call("helpdesk_reply", key=key, ticket_id=ticket_id, text=_signed(text))


def _set_status(ctx, ticket_id, status, key):
    ctx.call("helpdesk_set_status", key=key, ticket_id=ticket_id, status=status)


def _handle_ticket_created(event, ctx):
    payload = event["payload"]
    ticket_id = payload["ticket_id"]
    order_id = payload["order_id"]

    ticket = ctx.call("helpdesk_get_ticket", ticket_id=ticket_id)
    text = ticket.get("text", "")

    classification = _classify(text, ctx)
    request_type = (classification.get("request_type") or "").strip().lower()
    meal = classification.get("meal")
    photo_provided = classification.get("photo_provided") is True

    duplicate_id = _find_duplicate(ticket_id, order_id, request_type, ctx)
    if duplicate_id:
        ctx.call(
            "helpdesk_merge",
            key=_key("merge", ticket_id, duplicate_id),
            ticket_id=ticket_id,
            into_ticket_id=duplicate_id,
        )
        return {"status": "handled", "summary": "Duplicate ticket merged into the original."}

    try:
        order = ctx.call("orders_get", order_id=order_id)
    except ctx.ToolRefused:
        ctx.call(
            "teamchat_post",
            key=_key("escalate", ticket_id),
            channel=ACCOUNTS_CHANNEL,
            text=f"Ticket {ticket_id}: order {order_id} not found; needs a person.",
        )
        _set_status(ctx, ticket_id, "pending", _key("status", ticket_id, "pending"))
        return {"status": "handled", "summary": "Order not found; escalated to a person."}

    now = ctx.now

    if request_type in ("skip", "pause", "cancel", "meal swap"):
        try:
            sub = ctx.call("orders_get_subscription", subscription_id=order_id)
        except ctx.ToolRefused:
            ctx.call(
                "teamchat_post",
                key=_key("escalate", ticket_id),
                channel=ACCOUNTS_CHANNEL,
                text=f"Ticket {ticket_id}: subscription not found for order {order_id}; needs a person.",
            )
            _reply(ctx, ticket_id, "We could not process your request right away. Someone will be in touch shortly.", _key("reply", ticket_id, "escalate"))
            _set_status(ctx, ticket_id, "solved", _key("status", ticket_id, "solved"))
            return {"status": "handled", "summary": "Subscription not found; escalated to a person."}

        subscription_id = order_id
        delivery_day = sub.get("delivery_day")

        if request_type == "cancel" and sub.get("status") == "cancelled":
            _reply(ctx, ticket_id, "Your subscription is already cancelled.", _key("reply", ticket_id, "cancel"))
            _set_status(ctx, ticket_id, "solved", _key("status", ticket_id, "solved"))
            return {"status": "handled", "summary": "Subscription already cancelled; confirmed."}

        cutoffs = ctx.call("kitchen_get_cutoffs")
        if _after_cutoff(delivery_day, cutoffs["cutoffs"], now):
            target_week = _week_label(_next_delivery_date_after_cutoff(delivery_day, cutoffs["cutoffs"], now))
        else:
            target_week = _week_label(_upcoming_delivery_date(delivery_day, now))

        if request_type == "skip":
            ctx.call(
                "subscription_skip",
                key=_key("skip", subscription_id, target_week),
                subscription_id=subscription_id,
                week=target_week,
            )
        elif request_type == "pause":
            ctx.call(
                "subscription_pause",
                key=_key("pause", subscription_id, target_week),
                subscription_id=subscription_id,
                until_week=target_week,
            )
        elif request_type == "cancel":
            ctx.call(
                "subscription_cancel",
                key=_key("cancel", subscription_id),
                subscription_id=subscription_id,
            )
        elif request_type == "meal swap":
            ctx.call(
                "subscription_swap",
                key=_key("swap", subscription_id, meal),
                subscription_id=subscription_id,
                meal=meal,
            )

        _reply(
            ctx,
            ticket_id,
            f"Your {request_type} is set for the week of {target_week}.",
            _key("reply", ticket_id, request_type),
        )
        _set_status(ctx, ticket_id, "solved", _key("status", ticket_id, "solved"))
        return {"status": "handled", "summary": f"Subscription {request_type} applied for {target_week}."}

    if request_type == "address change":
        address = classification.get("new_address") or text
        cutoffs = ctx.call("kitchen_get_cutoffs")
        delivery_day = order.get("delivery_day", "tue")
        customer_id = order.get("customer")
        if _after_cutoff(delivery_day, cutoffs["cutoffs"], now):
            target_order_id = _find_next_order(customer_id, order_id, ctx) if customer_id else None
            if target_order_id:
                ctx.call(
                    "orders_update_address",
                    key=_key("address", target_order_id),
                    order_id=target_order_id,
                    address=address,
                )
            _reply(
                ctx,
                ticket_id,
                "Your address change will apply from the next delivery.",
                _key("reply", ticket_id, "address"),
            )
        else:
            ctx.call(
                "orders_update_address",
                key=_key("address", order_id),
                order_id=order_id,
                address=address,
            )
            _reply(ctx, ticket_id, "Delivery address updated.", _key("reply", ticket_id, "address"))
        _set_status(ctx, ticket_id, "solved", _key("status", ticket_id, "solved"))
        _set_status(ctx, ticket_id, "solved", _key("status", ticket_id, "solved"))
        return {"status": "handled", "summary": "Address change handled."}

    if request_type in ("missing item", "spoiled item"):
        price = order.get("meal_price") or order.get("total", 0)
        if price >= APPROVAL_THRESHOLD_MINOR:
            approval_id = ctx.call(
                "teamchat_request_approval",
                key=_key("approval", ticket_id),
                channel=ACCOUNTS_CHANNEL,
                subject=ticket_id,
                amount=price,
                reason=f"{request_type} for order {order_id}",
            )
            ctx.wait_for(approval_id, {"ticket_id": ticket_id, "action": request_type, "amount": price})
            _set_status(ctx, ticket_id, "pending", _key("status", ticket_id, "pending"))
            _reply(ctx, ticket_id, "Your request is being reviewed by accounts.", _key("reply", ticket_id, "pending"))
            return {"status": "deferred", "summary": f"{request_type} awaits approval."}

        if request_type == "missing item":
            ctx.call(
                "payments_refund",
                key=_key("refund", order_id, meal or ticket_id),
                order_id=order_id,
                amount=price,
                reason="Missing item",
            )
            _reply(ctx, ticket_id, "Card refund issued for the missing item.", _key("reply", ticket_id, "refund"))
        else:
            if not photo_provided:
                _reply(ctx, ticket_id, "Please send a photo of the spoiled item.", _key("reply", ticket_id, "photo"))
                _set_status(ctx, ticket_id, "pending", _key("status", ticket_id, "pending"))
                return {"status": "handled", "summary": "Photo requested for spoiled item."}
            ctx.call(
                "payments_issue_credit",
                key=_key("credit", order_id, meal or ticket_id),
                order_id=order_id,
                amount=price,
                reason="Spoiled item",
            )
            _reply(ctx, ticket_id, "Store credit issued for the spoiled item.", _key("reply", ticket_id, "credit"))
        _set_status(ctx, ticket_id, "solved", _key("status", ticket_id, "solved"))
        return {"status": "handled", "summary": f"{request_type} resolved."}

    _reply(ctx, ticket_id, "We received your ticket and will get back to you.", _key("reply", ticket_id, "other"))
    _set_status(ctx, ticket_id, "solved", _key("status", ticket_id, "solved"))
    return {"status": "handled", "summary": "Ticket opened; no action needed yet."}


def _handle_approval_decided(event, ctx):
    payload = event["payload"]
    approval_id = payload["approval_id"]
    decision = payload.get("decision")

    approval = ctx.call("teamchat_get_approval", approval_id=approval_id)
    if approval.get("status") != decision:
        decision = approval.get("status", decision)

    waiting = ctx.waiting(approval_id)
    if not waiting:
        return {"status": "handled", "summary": "Approval decision not for this app."}

    ticket_id = waiting["ticket_id"]
    action = waiting["action"]
    amount = waiting["amount"]

    if decision == "approved":
        order_id = event["payload"].get("order_id")
        ticket = ctx.call("helpdesk_get_ticket", ticket_id=ticket_id)
        order_id = ticket.get("order_id") or order_id
        if action == "missing item":
            ctx.call(
                "payments_refund",
                key=_key("refund", order_id, approval_id),
                order_id=order_id,
                amount=amount,
                reason="Approved missing item refund",
            )
            _reply(ctx, ticket_id, "Your refund has been approved and issued.", _key("reply", ticket_id, "refund"))
        else:
            ctx.call(
                "payments_issue_credit",
                key=_key("credit", order_id, approval_id),
                order_id=order_id,
                amount=amount,
                reason="Approved spoiled item credit",
            )
            _reply(ctx, ticket_id, "Your store credit has been approved and issued.", _key("reply", ticket_id, "credit"))
        _set_status(ctx, ticket_id, "solved", _key("status", ticket_id, "solved"))
        return {"status": "handled", "summary": "Approved refund/credit issued."}

    _set_status(ctx, ticket_id, "pending", _key("status", ticket_id, "pending"))
    ctx.call(
        "teamchat_post",
        key=_key("escalate", ticket_id),
        channel=ACCOUNTS_CHANNEL,
        text=_signed(f"Ticket {ticket_id}: approval {amount} was rejected; needs a person."),
    )
    return {"status": "handled", "summary": "Approval rejected; escalated to a person."}


def _handle_refund_settled(event, ctx):
    return {"status": "handled", "summary": "Refund settled; no action needed."}


def _handle_packing_report(event, ctx):
    payload = event["payload"]
    week = payload["week"]
    summary = f"Packing report for week {week}: changes, skips, swaps, and cancellations applied per kitchen cutoffs."
    ctx.call(
        "kitchen_file_packing_report",
        key=_key("packing_report", week),
        week=week,
        summary=summary,
    )
    return {"status": "handled", "summary": f"Packing report filed for {week}."}


HANDLERS = {
    "ticket.created": _handle_ticket_created,
    "approval.decided": _handle_approval_decided,
    "refund.settled": _handle_refund_settled,
    "schedule.packing_report": _handle_packing_report,
}


def handle(event, ctx) -> dict:
    kind = event.get("kind")
    handler = HANDLERS.get(kind)
    if handler is None:
        return {"status": "rejected", "summary": f"Unknown event kind: {kind}"}
    return handler(event, ctx)
