from decimal import Decimal
from datetime import datetime, timedelta
try:
    from zoneinfo import ZoneInfo
except Exception:
    ZoneInfo = None

APPROVAL_THRESHOLD_MINOR = 30000  # R1: €300.00 inclusive (all refund types except missing items)
MISSING_ITEM_APPROVAL_THRESHOLD = 2000  # R1: €20.00 inclusive for missing items
REPORTING_WINDOW_DAYS = 7  # R12
SIGNATURE = "\n\n---\nThe Larkspur Pantry team"  # R10


def _minor_units(price_text):
    return int(Decimal(str(price_text)) * 100)


def _find_line(order, item_name):
    lines = order.get("lines") or []
    target = (item_name or "").strip().lower()
    if not target:
        return None
    for line in lines:
        if (line.get("item") or "").strip().lower() == target:
            return line
    return None


def _match_line(ctx, order, facts):
    lines = order.get("lines") or []
    allowed = sorted({(l.get("item") or "").strip() for l in lines if l.get("item")})
    if not allowed:
        return None
    item = facts.get("item")
    if item:
        line = _find_line(order, item)
        if line:
            return line
    try:
        mapped = ctx.read(facts.get("_raw_text", ""), {
            "item": "exactly one of: " + ", ".join(allowed) + ", or null",
        })
        mapped_item = mapped.get("item")
        if mapped_item:
            return _find_line(order, mapped_item)
    except Exception:
        pass
    return None


def _line_amount_minor(line):
    price = line.get("price")
    qty = line.get("qty", 1)
    if price is None:
        return None
    return int(Decimal(str(price)) * 100) * int(qty)


def _read_text_facts(ctx, text, allowed_items):
    fields = {
        "request_type": "the customer's request: skip, pause, cancel, address change, meal swap, missing item, spoiled item, allergen incident, whole box never arrived, or other",
        "item": "exactly one of: " + ", ".join(allowed_items) + ", or null",
        "issue": "the problem with the item: missing, spoiled, allergen, or null",
        "quantity": "how many of the item: an integer, or null",
        "photo": "whether the customer provided a photo: true or false",
        "whole_order": "true only when nothing of the order arrived, otherwise false",
        "new_address": "the new delivery address written out, or null",
        "meal": "the meal to swap to, or null",
        "skip_week": "the week to skip, ISO week like 2026-W10, or null",
        "pause_until_week": "the week to pause until, ISO week like 2026-W10, or null",
    }
    return ctx.read(text, fields)


def _reply(ctx, ticket_id, text, key):
    try:
        ctx.call("helpdesk_reply", key=key, ticket_id=ticket_id, text=text + SIGNATURE)
    except ctx.ToolRefused as e:
        return {"status": "handled", "summary": "reply refused: " + str(e.data)}
    return {"status": "handled", "summary": "replied to customer"}


def _escalate(ctx, ticket_id, reason, key):
    try:
        ctx.call("helpdesk_set_status", key=f"status:{ticket_id}:solved", ticket_id=ticket_id, status="solved")
    except ctx.ToolRefused:
        pass
    try:
        ctx.call("teamchat_post", key=f"escalate:{ticket_id}", channel="#accounts", text=reason)
    except ctx.ToolRefused:
        pass
    try:
        ctx.call("helpdesk_reply", key=f"reply:{ticket_id}:escalate", ticket_id=ticket_id,
                 text="A colleague will look at this and get back to you." + SIGNATURE)
    except ctx.ToolRefused:
        pass
    return {"status": "handled", "summary": "handed to a person: " + reason}


def _move_money(ctx, order_id, amount, reason, key, kind, ticket_id=None, request_type=None):
    if amount <= 0:
        return {"status": "handled", "summary": "no money to move"}
    try:
        if kind == "refund":
            ctx.call("payments_refund", key=key, order_id=order_id, amount=amount, reason=reason)
        else:
            ctx.call("payments_issue_credit", key=key, order_id=order_id, amount=amount, reason=reason)
    except ctx.ToolRefused as e:
        if ticket_id:
            return _escalate(ctx, ticket_id, "money move refused: " + str(e.data), f"escalate:{ticket_id}:money")
        return {"status": "handled", "summary": "money move refused: " + str(e.data)}
    if ticket_id:
        if request_type == "missing item":
            reply_text = "We have refunded the missing item to your card. Sorry about that!"
        elif request_type == "spoiled item":
            reply_text = "We have refunded the spoiled item to your card. Sorry about that!"
        elif request_type == "whole box never arrived":
            reply_text = "We have refunded your full order. Sorry your box never arrived!"
        elif request_type == "allergen incident":
            reply_text = "We have refunded the meal and are looking into this. Thank you for letting us know."
        else:
            reply_text = "We have processed this for you. Thank you for your patience."
        try:
            ctx.call("helpdesk_reply", key=f"reply:{ticket_id}:resolved", ticket_id=ticket_id,
                     text=reply_text + SIGNATURE)
        except ctx.ToolRefused:
            pass
        try:
            ctx.call("helpdesk_set_status", key=f"status:{ticket_id}:solved", ticket_id=ticket_id, status="solved")
        except ctx.ToolRefused:
            pass
    return {"status": "handled", "summary": kind + " of " + str(amount) + " minor units"}


def _parse_delivered(ctx, delivered_at, tz_name):
    if not delivered_at:
        return None
    try:
        delivered = datetime.fromisoformat(delivered_at)
    except Exception:
        return None
    if delivered.tzinfo is None and ZoneInfo is not None:
        try:
            delivered = delivered.replace(tzinfo=ZoneInfo(tz_name or "Europe/Dublin"))
        except Exception:
            pass
    return delivered


def _within_reporting_window(ctx, order):
    delivered_at = order.get("delivered_at")
    if not delivered_at:
        return True
    delivered = _parse_delivered(ctx, delivered_at, order.get("tz"))
    if delivered is None:
        return True
    try:
        return ctx.now - delivered <= timedelta(days=REPORTING_WINDOW_DAYS)
    except Exception:
        return True


def _ticket_num(tid):
    try:
        return int("".join(ch for ch in tid if ch.isdigit()) or "0")
    except ValueError:
        return None


def _duplicate_primary(ctx, ticket_id, ticket_order_id, request_type, facts, allowed_items):
    primary_id = ticket_id
    own_num = _ticket_num(ticket_id)
    # Check tickets already tracked for this order (R9)
    tracked = ctx.get("tracked_tickets:" + ticket_order_id) or []
    for cand in tracked:
        if cand == ticket_id:
            continue
        cand_num = _ticket_num(cand)
        if cand_num is not None and own_num is not None and cand_num < own_num:
            primary_id = cand
    if primary_id == ticket_id:
        try:
            search = ctx.call("helpdesk_search", query=ticket_order_id)
            for cand in (search.get("tickets") or []):
                if cand and cand != ticket_id:
                    try:
                        cand_text = ctx.call("helpdesk_get_ticket", ticket_id=cand)
                        cand_merged = cand_text.get("merged_into") or ""
                        if cand_merged:
                            cand_num = _ticket_num(cand_merged)
                            if cand_num is not None and own_num is not None and cand_num < own_num:
                                primary_id = cand_merged
                            continue
                        cand_ticket = cand_text.get("ticket") or {}
                        cand_kind = cand_ticket.get("kind") or ""
                        cand_text_body = cand_text.get("text") or ""
                        try:
                            cand_facts = ctx.read(cand_text_body, {
                                "item": "exactly one of: " + ", ".join(allowed_items) + ", or null",
                                "issue": "the problem with the item: missing, spoiled, allergen, or null",
                                "whole_order": "true only when nothing of the order arrived, otherwise false",
                                "request_type": "the customer's request: skip, pause, cancel, address change, meal swap, missing item, spoiled item, allergen incident, whole box never arrived, or other",
                            })
                        except Exception:
                            cand_facts = {}
                        cand_rt = (cand_facts.get("request_type") or "").strip().lower()
                        same_issue = (
                            cand_rt == request_type
                            or cand_kind == request_type
                            or (cand_facts.get("item") == facts.get("item") and cand_facts.get("issue") == facts.get("issue"))
                            or (facts.get("whole_order") and cand_facts.get("whole_order"))
                        )
                        if not same_issue:
                            continue
                    except ctx.ToolRefused:
                        continue
                    cand_num = _ticket_num(cand)
                    if cand_num is not None and own_num is not None:
                        if cand_num < own_num:
                            primary_id = cand
                    else:
                        if ctx.get("handled:" + cand):
                            primary_id = cand
        except ctx.ToolRefused:
            pass
    if primary_id == ticket_id:
        try:
            search = ctx.call("helpdesk_search", query=ticket_order_id)
            for cand in (search.get("tickets") or []):
                if not cand or cand == ticket_id:
                    continue
                try:
                    cand_detail = ctx.call("helpdesk_get_ticket", ticket_id=cand)
                    cand_merged = cand_detail.get("merged_into") or ""
                    if cand_merged:
                        cand = cand_merged
                    cand_ticket = cand_detail.get("ticket") or {}
                    if (cand_ticket.get("order_id") or "") != ticket_order_id:
                        continue
                    cand_num = _ticket_num(cand)
                    if cand_num is not None and own_num is not None and cand_num < own_num:
                        primary_id = cand
                except ctx.ToolRefused:
                    continue
        except ctx.ToolRefused:
            pass
    return primary_id


def _handle_ticket(ctx, event):
    payload = event.get("payload") or {}
    ticket_id = payload.get("ticket_id")
    order_id = payload.get("order_id")
    if not ticket_id or not order_id:
        return {"status": "rejected", "summary": "ticket or order id missing"}

    try:
        ticket = ctx.call("helpdesk_get_ticket", ticket_id=ticket_id)
    except ctx.ToolRefused as e:
        return {"status": "handled", "summary": "ticket not found: " + str(e.data)}

    merged_into = ticket.get("merged_into") or ""
    if merged_into:
        return {"status": "handled", "summary": "ticket already merged into " + merged_into + " (M1)"}

    ticket_text = ticket.get("text") or ""
    ticket_order_id = (ticket.get("ticket") or {}).get("order_id") or order_id

    try:
        order = ctx.call("orders_get", order_id=ticket_order_id)
    except ctx.ToolRefused as e:
        return _escalate(ctx, ticket_id, "order " + ticket_order_id + " not found; needs a person (M2)", f"escalate:{ticket_id}:order")

    lines = order.get("lines") or []
    allowed_items = sorted({(line.get("item") or "").strip() for line in lines if line.get("item")})
    facts = _read_text_facts(ctx, ticket_text, allowed_items)
    request_type = (facts.get("request_type") or "other").strip().lower()

    tracked = ctx.get("tracked_tickets:" + ticket_order_id) or []
    if ticket_id not in tracked:
        tracked.append(ticket_id)
    ctx.put("tracked_tickets:" + ticket_order_id, tracked)
    ctx.put("handled:" + ticket_id, True)

    primary_id = _duplicate_primary(ctx, ticket_id, ticket_order_id, request_type, facts, allowed_items)
    if primary_id != ticket_id:
        try:
            ctx.call("helpdesk_merge", key=f"merge:{ticket_id}:{primary_id}", into_ticket_id=primary_id, ticket_id=ticket_id)
        except ctx.ToolRefused as e:
            try:
                ctx.call("helpdesk_set_status", key=f"status:{ticket_id}:closed", ticket_id=ticket_id, status="closed")
            except ctx.ToolRefused:
                pass
            return {"status": "handled", "summary": "merge refused: " + str(e.data) + "; closed duplicate (R9, M1)"}
        try:
            ctx.call("helpdesk_set_status", key=f"status:{ticket_id}:closed", ticket_id=ticket_id, status="closed")
        except ctx.ToolRefused:
            pass
        return {"status": "handled", "summary": "merged into " + primary_id + " (R9)"}

    if request_type in ("missing item", "spoiled item", "whole box never arrived", "refund") and (order.get("final_sale") or order.get("gift_card")):
        return _escalate(ctx, ticket_id, "final sale or gift card order " + ticket_order_id + " refund needs a person (M2)", f"escalate:{ticket_id}:finalsale")

    if request_type in ("missing item", "spoiled item", "whole box never arrived"):
        if not _within_reporting_window(ctx, order):
            return _escalate(ctx, ticket_id, "report outside 7-day window for order " + ticket_order_id + "; handed to a person (R12)", f"escalate:{ticket_id}:window")

    facts["_raw_text"] = ticket_text
    if request_type == "missing item":
        item = facts.get("item")
        line = _match_line(ctx, order, facts)
        if not line:
            return _escalate(ctx, ticket_id, "missing item line not found for order " + ticket_order_id + "; needs a person (M2)", f"escalate:{ticket_id}:missingline")
        amount = _line_amount_minor(line)
        if amount is None or amount <= 0:
            return _escalate(ctx, ticket_id, "missing item amount missing for " + str(item) + "; needs a person (M2)", f"escalate:{ticket_id}:missingamount")
        if amount >= MISSING_ITEM_APPROVAL_THRESHOLD:
            try:
                ctx.call("teamchat_request_approval", key=f"approval:{ticket_id}:{item}", amount=amount, channel="accounts", reason="Missing item refund for " + str(item), subject=ticket_id)
            except ctx.ToolRefused as e:
                return _escalate(ctx, ticket_id, "approval request refused: " + str(e.data), f"escalate:{ticket_id}:approval")
            ctx.wait_for(ticket_id, {"action": "refund", "order_id": ticket_order_id, "amount": amount, "reason": "Missing item: " + str(item), "key": f"refund:{ticket_order_id}:{item}", "request_type": "missing item"})
            return {"status": "deferred", "summary": "missing item refund awaiting approval (R1)"}
        return _move_money(ctx, ticket_order_id, amount, "Missing item: " + str(item), f"refund:{ticket_order_id}:{item}", "refund", ticket_id, "missing item")

    if request_type == "spoiled item":
        _photo = facts.get("photo")
        _has_photo = (_photo is True
                      or (isinstance(_photo, str) and _photo.strip().lower() in ("true", "yes", "y", "1")))
        if not _has_photo:
            try:
                ctx.call("helpdesk_set_status", key=f"status:{ticket_id}:pending", ticket_id=ticket_id, status="pending")
            except ctx.ToolRefused:
                pass
            return _reply(ctx, ticket_id, "Could you please send a photo of the spoiled item so we can refund it to your card?", f"reply:{ticket_id}:photo")
        item = facts.get("item")
        line = _match_line(ctx, order, facts)
        if not line:
            return _escalate(ctx, ticket_id, "spoiled item line not found for order " + ticket_order_id + "; needs a person (M2)", f"escalate:{ticket_id}:spoiledline")
        amount = _line_amount_minor(line)
        if amount is None or amount <= 0:
            return _escalate(ctx, ticket_id, "spoiled item amount missing for " + str(item) + "; needs a person (M2)", f"escalate:{ticket_id}:spoiledamount")
        if amount >= APPROVAL_THRESHOLD_MINOR:
            try:
                ctx.call("teamchat_request_approval", key=f"approval:{ticket_id}:{item}", amount=amount, channel="accounts", reason="Spoiled item refund for " + str(item), subject=ticket_id)
            except ctx.ToolRefused as e:
                return _escalate(ctx, ticket_id, "approval request refused: " + str(e.data), f"escalate:{ticket_id}:approval")
            ctx.wait_for(ticket_id, {"action": "refund", "order_id": ticket_order_id, "amount": amount, "reason": "Spoiled item: " + str(item), "key": f"refund:{ticket_order_id}:{item}", "request_type": "spoiled item"})
            return {"status": "deferred", "summary": "spoiled item refund awaiting approval (R1)"}
        return _move_money(ctx, ticket_order_id, amount, "Spoiled item: " + str(item), f"refund:{ticket_order_id}:{item}", "refund", ticket_id, "spoiled item")

    if request_type == "whole box never arrived":
        total = order.get("total")
        if total is None:
            return _escalate(ctx, ticket_id, "order total missing for " + ticket_order_id + "; needs a person (M2)", f"escalate:{ticket_id}:total")
        amount = int(total)
        if amount >= APPROVAL_THRESHOLD_MINOR:
            try:
                ctx.call("teamchat_request_approval", key=f"approval:{ticket_id}:box", amount=amount, channel="accounts", reason="Whole box never arrived refund", subject=ticket_id)
            except ctx.ToolRefused as e:
                return _escalate(ctx, ticket_id, "approval request refused: " + str(e.data), f"escalate:{ticket_id}:approval")
            ctx.wait_for(ticket_id, {"action": "refund", "order_id": ticket_order_id, "amount": amount, "reason": "Whole box never arrived", "key": f"refund:{ticket_order_id}:box", "request_type": "whole box never arrived"})
            return {"status": "deferred", "summary": "whole box refund awaiting approval (R1)"}
        return _move_money(ctx, ticket_order_id, amount, "Whole box never arrived", f"refund:{ticket_order_id}:box", "refund", ticket_id, "whole box never arrived")

    if request_type == "allergen incident":
        item = facts.get("item")
        line = _match_line(ctx, order, facts)
        if not line:
            return _escalate(ctx, ticket_id, "allergen meal line not found for order " + ticket_order_id + "; needs a person (M2)", f"escalate:{ticket_id}:allergenline")
        amount = _line_amount_minor(line)
        if amount is None or amount <= 0:
            return _escalate(ctx, ticket_id, "allergen meal amount missing for " + str(item) + "; needs a person (M2)", f"escalate:{ticket_id}:allergenamount")
        if amount >= APPROVAL_THRESHOLD_MINOR:
            try:
                ctx.call("teamchat_request_approval", key=f"approval:{ticket_id}:{item}", amount=amount, channel="accounts", reason="Allergen incident refund for " + str(item), subject=ticket_id)
            except ctx.ToolRefused as e:
                return _escalate(ctx, ticket_id, "approval request refused: " + str(e.data), f"escalate:{ticket_id}:approval")
            ctx.wait_for(ticket_id, {"action": "refund", "order_id": ticket_order_id, "amount": amount, "reason": "Allergen incident: " + str(item), "key": f"refund:{ticket_order_id}:{item}", "request_type": "allergen incident"})
            return {"status": "deferred", "summary": "allergen refund awaiting approval (R1)"}
        return _move_money(ctx, ticket_order_id, amount, "Allergen incident: " + str(item), f"refund:{ticket_order_id}:{item}", "refund", ticket_id, "allergen incident")

    if request_type == "address change":
        new_address = facts.get("new_address")
        if not new_address:
            return _escalate(ctx, ticket_id, "new address not specified; needs a person (M2)", f"escalate:{ticket_id}:address")
        try:
            ctx.call("orders_update_address", key=f"address:{ticket_order_id}", order_id=ticket_order_id, address=new_address)
        except ctx.ToolRefused as e:
            return _escalate(ctx, ticket_id, "address change refused: " + str(e.data), f"escalate:{ticket_id}:address")
    elif request_type in ("skip", "pause", "cancel", "swap"):
        sub_id = order_id
        try:
            sub = ctx.call("orders_get_subscription", subscription_id=sub_id)
        except ctx.ToolRefused as e:
            return _escalate(ctx, ticket_id, "subscription not found for order " + ticket_order_id + "; needs a person (M2)", f"escalate:{ticket_id}:sub")
        try:
            cutoffs = ctx.call("kitchen_get_cutoffs")
        except ctx.ToolRefused as e:
            return _escalate(ctx, ticket_id, "cutoffs unavailable; needs a person (M2)", f"escalate:{ticket_id}:cutoffs")
        week = facts.get("skip_week") or facts.get("pause_until_week") or ""
        if request_type == "skip":
            try:
                ctx.call("subscription_skip", key=f"skip:{sub_id}:{week}", subscription_id=sub_id, week=week)
            except ctx.ToolRefused as e:
                return _escalate(ctx, ticket_id, "skip refused: " + str(e.data), f"escalate:{ticket_id}:skip")
        elif request_type == "pause":
            try:
                ctx.call("subscription_pause", key=f"pause:{sub_id}:{week}", subscription_id=sub_id, until_week=week)
            except ctx.ToolRefused as e:
                return _escalate(ctx, ticket_id, "pause refused: " + str(e.data), f"escalate:{ticket_id}:pause")
        elif request_type == "cancel":
            try:
                ctx.call("subscription_cancel", key=f"cancel:{sub_id}", subscription_id=sub_id)
            except ctx.ToolRefused as e:
                return _escalate(ctx, ticket_id, "cancel refused: " + str(e.data), f"escalate:{ticket_id}:cancel")
        elif request_type == "swap":
            meal = facts.get("meal")
            if not meal:
                return _escalate(ctx, ticket_id, "swap meal not specified; needs a person (M2)", f"escalate:{ticket_id}:swapmeal")
            try:
                ctx.call("subscription_swap", key=f"swap:{sub_id}:{meal}", subscription_id=sub_id, meal=meal)
            except ctx.ToolRefused as e:
                return _escalate(ctx, ticket_id, "swap refused: " + str(e.data), f"escalate:{ticket_id}:swap")

    if request_type == "address change":
        reply_text = "Your address change has been applied. Thank you for letting us know!"
        try:
            cutoffs = ctx.call("kitchen_get_cutoffs")
            cutoff_tz = cutoffs.get("tz") or "Europe/Dublin"
            cutoff_map = cutoffs.get("cutoffs") or {}
            order_tz_name = (order.get("order") or {}).get("tz") or cutoff_tz
            delivered_at_str = (order.get("order") or {}).get("delivered_at") or ""
            if delivered_at_str and ZoneInfo is not None:
                delivered_dt = datetime.fromisoformat(delivered_at_str)
                if delivered_dt.tzinfo is None:
                    delivered_dt = delivered_dt.replace(tzinfo=ZoneInfo(order_tz_name))
                day_name = delivered_dt.strftime("%a").lower()[:3]
                cutoff_str = cutoff_map.get(day_name)
                if cutoff_str:
                    cutoff_day, cutoff_time = cutoff_str.split(" ", 1)
                    cutoff_hour, cutoff_min = cutoff_time.split(":")
                    days_ahead = {"sun": 6, "mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5}
                    cutoff_dow = days_ahead.get(cutoff_day.strip().lower()[:3], 0)
                    delivered_dow = delivered_dt.weekday()
                    days_to_cutoff = (cutoff_dow - delivered_dow) % 7
                    if days_to_cutoff == 0:
                        days_to_cutoff = 7
                    cutoff_dt = delivered_dt + timedelta(days=days_to_cutoff)
                    cutoff_dt = cutoff_dt.replace(hour=int(cutoff_hour), minute=int(cutoff_min), second=0, microsecond=0)
                    if ctx.now > cutoff_dt:
                        reply_text = "Your address change will apply from the next delivery, as the cutoff for this week has passed. Thank you for your patience!"
        except Exception:
            pass
    elif request_type == "skip":
        reply_text = "Your box has been skipped for that week. Enjoy the break!"
    elif request_type == "pause":
        reply_text = "Your subscription has been paused. Welcome back when you are ready!"
    elif request_type == "cancel":
        reply_text = "Your subscription has been cancelled. Thank you for being with us!"
    elif request_type == "swap":
        reply_text = "Your meal swap has been arranged. Enjoy your new meal!"
    else:
        reply_text = "Thank you for contacting us. We have taken care of this for you."
    result = _reply(ctx, ticket_id, reply_text, f"reply:{ticket_id}:done")
    try:
        ctx.call("helpdesk_set_status", key=f"status:{ticket_id}:solved", ticket_id=ticket_id, status="solved")
    except ctx.ToolRefused:
        pass
    return result


def _handle_approval(ctx, event):
    payload = event.get("payload") or {}
    approval_id = payload.get("approval_id")
    decision = payload.get("decision")
    subject = payload.get("subject")
    amount = payload.get("amount")
    if not approval_id or decision is None or not subject:
        return {"status": "rejected", "summary": "approval event missing fields"}

    stored = ctx.waiting(approval_id)
    if not stored:
        return {"status": "handled", "summary": "approval not ours"}

    if decision != "approved":
        return _escalate(ctx, subject, "approval " + str(approval_id) + " was " + str(decision) + "; handed to a person (M3)", f"escalate:{subject}:approval{approval_id}")

    action = stored.get("action")
    order_id = stored.get("order_id")
    amt = stored.get("amount", amount)
    reason = stored.get("reason", "approved")
    key = stored.get("key", f"approved:{approval_id}")
    stored_type = stored.get("request_type")
    if action == "refund":
        result = _move_money(ctx, order_id, amt, reason, key, "refund", subject, stored_type)
    elif action == "credit":
        result = _move_money(ctx, order_id, amt, reason, key, "credit", subject, stored_type)
    else:
        result = {"status": "handled", "summary": "approved but no action stored"}
    return result


def _handle_packing_report(ctx, event):
    payload = event.get("payload") or {}
    job = payload.get("job")
    week = payload.get("week")
    if not job or not week:
        return {"status": "rejected", "summary": "packing report missing job or week"}
    try:
        ctx.call("kitchen_file_packing_report", key=f"report:{week}", week=week, summary="Packing report for week " + str(week) + ": changes, skips, swaps, and cancellations applied per kitchen cutoffs.")
    except ctx.ToolRefused as e:
        return {"status": "handled", "summary": "report refused: " + str(e.data)}
    return {"status": "handled", "summary": "packing report filed for " + str(week)}


def _handle_refund_settled(event):
    return {"status": "handled", "summary": "refund already settled; no action (M4)"}


def handle(event, ctx) -> dict:
    kind = event.get("kind")
    if kind == "ticket.created":
        return _handle_ticket(ctx, event)
    if kind == "approval.decided":
        return _handle_approval(ctx, event)
    if kind == "schedule.packing_report":
        return _handle_packing_report(ctx, event)
    if kind == "refund.settled":
        return _handle_refund_settled(event)
    return {"status": "rejected", "summary": "unknown event kind: " + str(kind)}
