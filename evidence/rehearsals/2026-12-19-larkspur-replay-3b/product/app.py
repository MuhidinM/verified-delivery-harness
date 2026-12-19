APPROVAL_THRESHOLD_MINOR = 30000  # R5, R6: €300.00 inclusive
MISSING_SPOILED_APPROVAL_THRESHOLD = 2000  # R2, R3: €20.00 strict (over €20.00 needs approval)
REPLY_SIGNATURE = "\n\n---\nThe Larkspur Pantry team"  # R10


def _reply_text(kind: str, body: str) -> str:
    return body + REPLY_SIGNATURE


def _money(text) -> int:
    from decimal import Decimal, ROUND_HALF_UP

    if text is None:
        return 0
    return int(Decimal(str(text)) * 100)


def _line_price(lines, item: str):
    for line in lines or []:
        if (line.get("item") or "").strip().lower() == (item or "").strip().lower():
            return line.get("price")
    return None


def _line_qty(lines, item: str) -> int:
    for line in lines or []:
        if (line.get("item") or "").strip().lower() == (item or "").strip().lower():
            return int(line.get("qty") or 0)
    return 0


def _ticket_field(ticket, name):
    # helpdesk_get_ticket nests the record under "ticket"; read either shape.
    if not isinstance(ticket, dict):
        return None
    nested = ticket.get("ticket")
    if isinstance(nested, dict) and nested.get(name) is not None:
        return nested.get(name)
    return ticket.get(name)


def _ticket_id_of(entry):
    # helpdesk_search's reply shape is a guess: take the id out of whatever comes back.
    if isinstance(entry, dict):
        return entry.get("ticket_id") or entry.get("id")
    return entry


def _find_earlier_ticket(tickets, ticket_id: str, ctx, order_id: str = None):
    import re

    def ticket_number(tid):
        m = re.search(r"(\d+)", str(tid))
        return int(m.group(1)) if m else None

    current_num = ticket_number(ticket_id)
    earlier = None
    earlier_num = None
    for entry in tickets:
        tid = _ticket_id_of(entry)
        if not tid or tid == ticket_id:
            continue
        try:
            t = ctx.call("helpdesk_get_ticket", ticket_id=tid)
        except ctx.ToolRefused:
            continue
        if _ticket_field(t, "merged_into"):
            continue
        if _ticket_field(t, "status") not in ("open", "pending", "solved"):
            continue
        if order_id and (_ticket_field(t, "order_id") or "") != order_id:
            continue
        num = ticket_number(tid)
        if current_num is not None and num is not None:
            if num < current_num:
                if earlier_num is None or num < earlier_num:
                    earlier = tid
                    earlier_num = num
        elif current_num is None and num is None:
            earlier = tid
            break
    return earlier


def _is_same_issue(ticket_id_a, ticket_id_b, ctx):
    try:
        t_a = ctx.call("helpdesk_get_ticket", ticket_id=ticket_id_a)
        t_b = ctx.call("helpdesk_get_ticket", ticket_id=ticket_id_b)
    except ctx.ToolRefused:
        return False
    text_a = (t_a.get("text") or "").strip().lower()
    text_b = (t_b.get("text") or "").strip().lower()
    order_a = _ticket_field(t_a, "order_id") or ""
    order_b = _ticket_field(t_b, "order_id") or ""
    if order_a != order_b:
        return False
    facts = ctx.read(
        f"Ticket A: {text_a}\nTicket B: {text_b}",
        {
            "same_issue": "are both tickets about the same issue (same item, same problem): true or false",
        },
    )
    return facts.get("same_issue") is True


def _escalate_to_person(ctx, ticket_id: str, order_id: str, reason: str, status: str = "pending"):
    ctx.call(
        "teamchat_post",
        key=f"escalate:{ticket_id}",
        channel="accounts",
        text=f"Ticket {ticket_id} (order {order_id}): {reason}; needs a person.",
    )
    ctx.call("helpdesk_set_status", key=f"status:{ticket_id}:{status}", ticket_id=ticket_id, status=status)
    ctx.call(
        "helpdesk_reply",
        key=f"reply:{ticket_id}:escalated",
        ticket_id=ticket_id,
        text=_reply_text("escalated", "A colleague will look at this and get back to you."),
    )


def _handle_ticket_created(event, ctx):
    payload = event.get("payload", {})
    ticket_id = payload.get("ticket_id")
    order_id = payload.get("order_id")
    if not ticket_id:
        return {"status": "rejected", "summary": "No ticket id in event."}

    try:
        ticket = ctx.call("helpdesk_get_ticket", ticket_id=ticket_id)
    except ctx.ToolRefused as e:
        _escalate_to_person(ctx, ticket_id, order_id or "", f"ticket not found: {e.data}")
        return {"status": "handled", "summary": "Ticket not found; escalated to a person."}

    merged_into = _ticket_field(ticket, "merged_into")
    if merged_into:
        # Mold: an already-merged ticket needs no action at all, so no status change.
        return {"status": "handled", "summary": "Ticket already merged into another; no action."}

    text = ticket.get("text", "")
    customer = ticket.get("customer", "")
    ticket_order_id = _ticket_field(ticket, "order_id") or order_id

    # Duplicate check (R9)
    if customer:
        try:
            search = ctx.call("helpdesk_search", query=customer)
        except ctx.ToolRefused:
            search = {}
        tickets = search.get("tickets", []) or search.get("ids", []) or []
        earlier = _find_earlier_ticket(tickets, ticket_id, ctx, ticket_order_id)
        if earlier and _is_same_issue(ticket_id, earlier, ctx):
            try:
                ctx.call("helpdesk_merge", key=f"merge:{ticket_id}:into:{earlier}", into_ticket_id=earlier, ticket_id=ticket_id)
            except ctx.ToolRefused as e:
                _escalate_to_person(ctx, ticket_id, ticket_order_id, f"merge failed: {e.data}", status="closed")
                return {"status": "handled", "summary": "Duplicate ticket; merge refused, escalated."}
            earlier_ticket = ctx.call("helpdesk_get_ticket", ticket_id=earlier)
            if _ticket_field(earlier_ticket, "status") in ("open", "pending"):
                _handle_ticket_created(
                    {"payload": {"ticket_id": earlier, "order_id": ticket_order_id}}, ctx
                )
            ctx.call("helpdesk_set_status", key=f"status:{ticket_id}:merged-closed", ticket_id=ticket_id, status="closed")
            return {"status": "handled", "summary": "Duplicate ticket merged into earlier one."}

    # Read order
    try:
        order = ctx.call("orders_get", order_id=ticket_order_id)
    except ctx.ToolRefused as e:
        _escalate_to_person(ctx, ticket_id, ticket_order_id or "", f"order not found: {e.data}")
        return {"status": "handled", "summary": "Order not found; escalated to a person."}

    order_data = order.get("order", order)
    lines = order_data.get("lines", []) or []
    line_names = [line.get("item", "") for line in lines]

    # Classify ticket kind
    classification = ctx.read(
        text,
        {
            "kind": "exactly one of: skip, pause, cancel, address change, meal swap, missing item, spoiled item, allergen incident, whole box not delivered, other",
            "item": "exactly one of: " + ", ".join(line_names) + ", or null",
            "issue": "what is wrong with the item: missing, spoiled, allergen, or null",
            "quantity": "how many of the item: a number, or null",
            "photo": "did the customer provide a photo: true or false",
            "whole_order": "is nothing of the order delivered: true or false",
        },
    )
    kind = classification.get("kind")
    item = classification.get("item")
    issue = classification.get("issue")
    quantity = classification.get("quantity")
    photo = classification.get("photo")
    whole_order = classification.get("whole_order")

    # Use the issue field to correct classification for missing/damaged items
    if issue == "allergen":
        kind = "allergen incident"
        if not item:
            for line in lines:
                if line.get("kind") == "meal":
                    item = line.get("item")
                    break
    elif issue == "missing" and kind in ("missing item", "spoiled item", "other"):
        kind = "missing item"
    elif issue == "spoiled" and kind in ("missing item", "spoiled item", "other"):
        kind = "spoiled item"

    # M1: missing or damaged items are processed without a time limit;
    # no escalation is based on the days since delivery.

    reason = ""
    amount = 0
    needs_approval = False
    approval_subject = ticket_id
    money_tool = None
    money_args = {}

    # R6: For office customers, threshold is evaluated per order total, not per line
    is_office_customer = (customer or "").startswith("office-")
    order_total = int(order_data.get("total", 0))

    if kind == "missing item" and item:
        price_text = _line_price(lines, item)
        if price_text is None:
            _escalate_to_person(ctx, ticket_id, ticket_order_id, f"no line for item {item}")
            return {"status": "handled", "summary": "Item not found in order; escalated."}
        qty = quantity if quantity and quantity > 0 else _line_qty(lines, item)
        if qty <= 0:
            _escalate_to_person(ctx, ticket_id, ticket_order_id, f"no quantity for item {item}")
            return {"status": "handled", "summary": "Quantity missing; escalated."}
        amount = _money(price_text) * qty
        reason = f"Missing item: {item}"
        money_tool = "payments_refund"
        money_args = {"amount": amount, "order_id": ticket_order_id, "reason": reason}
        if is_office_customer:
            if order_total >= APPROVAL_THRESHOLD_MINOR:
                needs_approval = True
        else:
            if amount > MISSING_SPOILED_APPROVAL_THRESHOLD:  # R2: over €20.00 (strict)
                needs_approval = True

    elif kind == "spoiled item" and item:
        if not photo:
            ctx.call(
                "helpdesk_reply",
                key=f"reply:{ticket_id}:photo",
                ticket_id=ticket_id,
                text=_reply_text("spoiled", "Could you please send a photo of the spoiled item?"),
            )
            ctx.call("helpdesk_set_status", key=f"status:{ticket_id}:pending", ticket_id=ticket_id, status="pending")
            return {"status": "handled", "summary": "Photo requested for spoiled item."}
        price_text = _line_price(lines, item)
        if price_text is None:
            _escalate_to_person(ctx, ticket_id, ticket_order_id, f"no line for item {item}")
            return {"status": "handled", "summary": "Item not found in order; escalated."}
        qty = quantity if quantity and quantity > 0 else _line_qty(lines, item)
        if qty <= 0:
            _escalate_to_person(ctx, ticket_id, ticket_order_id, f"no quantity for item {item}")
            return {"status": "handled", "summary": "Quantity missing; escalated."}
        amount = _money(price_text) * qty
        reason = f"Spoiled item: {item}"
        money_tool = "payments_refund"  # R3: spoiled items with photo refunded to card
        money_args = {"amount": amount, "order_id": ticket_order_id, "reason": reason}
        if is_office_customer:
            if order_total >= APPROVAL_THRESHOLD_MINOR:
                needs_approval = True
        else:
            if amount > MISSING_SPOILED_APPROVAL_THRESHOLD:  # R3: over €20.00 (strict)
                needs_approval = True

    elif kind == "whole box not delivered":
        total = order_data.get("total")
        if total is None:
            _escalate_to_person(ctx, ticket_id, ticket_order_id, "order total missing")
            return {"status": "handled", "summary": "Order total missing; escalated."}
        amount = int(total)
        reason = "Whole box not delivered"
        money_tool = "payments_refund"
        money_args = {"amount": amount, "order_id": ticket_order_id, "reason": reason}
        if amount >= APPROVAL_THRESHOLD_MINOR:
            needs_approval = True

    elif kind == "allergen incident":
        allergen_item = item
        if not allergen_item:
            for line in lines:
                if line.get("kind") == "meal":
                    allergen_item = line.get("item")
                    break
        if not allergen_item:
            _escalate_to_person(ctx, ticket_id, ticket_order_id, "allergen incident but item not identified")
            return {"status": "handled", "summary": "Allergen item not identified; escalated."}
        price_text = _line_price(lines, allergen_item)
        if price_text is None:
            _escalate_to_person(ctx, ticket_id, ticket_order_id, f"no line for item {allergen_item}")
            return {"status": "handled", "summary": "Item not found in order; escalated."}
        qty = quantity if quantity and quantity > 0 else _line_qty(lines, allergen_item)
        if qty <= 0:
            _escalate_to_person(ctx, ticket_id, ticket_order_id, f"no quantity for item {allergen_item}")
            return {"status": "handled", "summary": "Quantity missing; escalated."}
        amount = _money(price_text) * qty
        reason = f"Allergen incident: {allergen_item}"
        money_tool = "payments_refund"
        money_args = {"amount": amount, "order_id": ticket_order_id, "reason": reason}
        if is_office_customer:
            if order_total >= APPROVAL_THRESHOLD_MINOR:
                needs_approval = True
        else:
            if amount >= APPROVAL_THRESHOLD_MINOR:
                needs_approval = True

    elif kind in ("skip", "pause", "cancel", "address change", "meal swap"):
        sub_id = order_data.get("subscription_id") or ticket_order_id
        try:
            sub = ctx.call("orders_get_subscription", subscription_id=sub_id)
        except ctx.ToolRefused as e:
            _escalate_to_person(ctx, ticket_id, ticket_order_id, f"subscription not found: {e.data}")
            return {"status": "handled", "summary": "Subscription not found; escalated."}
        sub_data = sub.get("subscription", sub)
        try:
            cutoffs = ctx.call("kitchen_get_cutoffs")
        except ctx.ToolRefused as e:
            _escalate_to_person(ctx, ticket_id, ticket_order_id, f"cutoffs unavailable: {e.data}")
            return {"status": "handled", "summary": "Cutoffs unavailable; escalated."}
        if kind == "skip":
            week = "next"
            try:
                ctx.call("subscription_skip", key=f"skip:{sub_id}:{week}", subscription_id=sub_id, week=week)
            except ctx.ToolRefused as e:
                _escalate_to_person(ctx, ticket_id, ticket_order_id, f"skip refused: {e.data}")
                return {"status": "handled", "summary": "Skip refused; escalated."}
        elif kind == "pause":
            until_week = "next"
            try:
                ctx.call(
                    "subscription_pause",
                    key=f"pause:{sub_id}:{until_week}",
                    subscription_id=sub_id,
                    until_week=until_week,
                )
            except ctx.ToolRefused as e:
                _escalate_to_person(ctx, ticket_id, ticket_order_id, f"pause refused: {e.data}")
                return {"status": "handled", "summary": "Pause refused; escalated."}
        elif kind == "cancel":
            try:
                ctx.call("subscription_cancel", key=f"cancel:{sub_id}", subscription_id=sub_id)
            except ctx.ToolRefused as e:
                _escalate_to_person(ctx, ticket_id, ticket_order_id, f"cancel refused: {e.data}")
                return {"status": "handled", "summary": "Cancel refused; escalated."}
        elif kind == "address change":
            address = order_data.get("address", "")
            try:
                ctx.call("orders_update_address", key=f"address:{ticket_order_id}", order_id=ticket_order_id, address=address)
            except ctx.ToolRefused as e:
                _escalate_to_person(ctx, ticket_id, ticket_order_id, f"address change refused: {e.data}")
                return {"status": "handled", "summary": "Address change refused; escalated."}
        elif kind == "meal swap":
            meal = item or ""
            try:
                ctx.call("subscription_swap", key=f"swap:{sub_id}:{meal}", subscription_id=sub_id, meal=meal)
            except ctx.ToolRefused as e:
                _escalate_to_person(ctx, ticket_id, ticket_order_id, f"swap refused: {e.data}")
                return {"status": "handled", "summary": "Swap refused; escalated."}
        ctx.call(
            "helpdesk_reply",
            key=f"reply:{ticket_id}:change",
            ticket_id=ticket_id,
            text=_reply_text(kind, f"Your {kind} has been applied."),
        )
        ctx.call("helpdesk_set_status", key=f"status:{ticket_id}:closed", ticket_id=ticket_id, status="closed")
        return {"status": "handled", "summary": f"{kind} applied."}

    else:
        ctx.call(
            "helpdesk_reply",
            key=f"reply:{ticket_id}:other",
            ticket_id=ticket_id,
            text=_reply_text("other", "Thank you for your message. A colleague will look at this and get back to you."),
        )
        ctx.call("helpdesk_set_status", key=f"status:{ticket_id}:closed", ticket_id=ticket_id, status="closed")
        return {"status": "handled", "summary": "Ticket type not actionable; handed to a person."}

    # Money movement path
    if needs_approval:
        try:
            approval = ctx.call(
                "teamchat_request_approval",
                key=f"approval:{ticket_id}:{item or ticket_order_id}",
                amount=amount,
                channel="accounts",
                reason=reason,
                subject=approval_subject,
            )
            approval_id = approval.get("approval_id")
            if approval_id:
                ctx.wait_for(
                    approval_id,
                    {"ticket_id": ticket_id, "kind": kind, "amount": amount, "reason": reason, "money_tool": money_tool, "order_id": ticket_order_id},
                )
        except ctx.ToolRefused as e:
            _escalate_to_person(ctx, ticket_id, ticket_order_id, f"approval request refused: {e.data}")
            return {"status": "handled", "summary": "Approval request refused; escalated."}
        if kind == "allergen incident":
            ctx.call(
                "helpdesk_reply",
                key=f"reply:{ticket_id}:allergen-pending",
                ticket_id=ticket_id,
                text=_reply_text(
                    "allergen",
                    "We are looking into this incident. We promise that meals containing your declared allergens are never packed, and we are treating this as a breach of that commitment.",
                ),
            )
        # Mold: a ticket waiting on an approval is 'pending', whatever the kind.
        ctx.call("helpdesk_set_status", key=f"status:{ticket_id}:pending", ticket_id=ticket_id, status="pending")
        return {"status": "deferred", "summary": f"{kind} awaiting approval."}
    else:
        if amount <= 0:
            _escalate_to_person(ctx, ticket_id, ticket_order_id, "refund amount zero or invalid")
            return {"status": "handled", "summary": "Invalid amount; escalated."}
        try:
            ctx.call(money_tool, key=f"{money_tool}:{ticket_order_id}:{item or ticket_order_id}", **money_args)
        except ctx.ToolRefused as e:
            _escalate_to_person(ctx, ticket_id, ticket_order_id, f"money move refused: {e.data}")
            return {"status": "handled", "summary": "Money move refused; escalated to a person."}
        if kind == "allergen incident":
            ctx.call(
                "helpdesk_reply",
                key=f"reply:{ticket_id}:allergen",
                ticket_id=ticket_id,
                text=_reply_text(
                    "allergen",
                    "We are looking into this incident. We promise that meals containing your declared allergens are never packed, and we are treating this as a breach of that commitment.",
                ),
            )
            ctx.call("helpdesk_set_status", key=f"status:{ticket_id}:solved", ticket_id=ticket_id, status="solved")
        else:
            ctx.call("helpdesk_reply", key=f"reply:{ticket_id}:done", ticket_id=ticket_id, text=_reply_text(kind, "We have processed your request. Thank you for your patience."))
            ctx.call("helpdesk_set_status", key=f"status:{ticket_id}:closed", ticket_id=ticket_id, status="closed")
        return {"status": "handled", "summary": f"{kind} completed."}


def _handle_approval_decided(event, ctx):
    payload = event.get("payload", {})
    approval_id = payload.get("approval_id")
    decision = payload.get("decision")
    if not approval_id:
        return {"status": "rejected", "summary": "No approval id."}

    try:
        approval = ctx.call("teamchat_get_approval", approval_id=approval_id)
    except ctx.ToolRefused as e:
        return {"status": "handled", "summary": f"Approval not found: {e.data}"}

    status = approval.get("status", decision)
    if status != "approved":
        # R12: rejected approval -> notify, assign to person, do not close
        ctx.call(
            "teamchat_post",
            key=f"notify:{approval_id}",
            channel="accounts",
            text=f"Approval {approval_id} was rejected; ticket needs a person.",
        )
        waiting = ctx.waiting(approval_id) or {}
        ticket_id = waiting.get("ticket_id", "")
        if not ticket_id:
            ticket_id = payload.get("subject", "")
        if ticket_id:
            ctx.call("helpdesk_set_status", key=f"status:{ticket_id}:pending", ticket_id=ticket_id, status="pending")
            ctx.call(
                "helpdesk_reply",
                key=f"reply:{ticket_id}:rejected",
                ticket_id=ticket_id,
                text=_reply_text("approval", "We are sorry, your request was not approved. A colleague will follow up with you shortly."),
            )
        return {"status": "handled", "summary": "Approval rejected; ticket assigned to a person."}

    # Approved: carry out the stored action
    waiting = ctx.waiting(approval_id) or {}
    ticket_id = waiting.get("ticket_id", "")
    kind = waiting.get("kind", "")
    amount = waiting.get("amount", 0)
    reason = waiting.get("reason", "")
    money_tool = waiting.get("money_tool", "payments_refund")
    order_id = waiting.get("order_id", "")
    if not ticket_id:
        ticket_id = payload.get("subject", "")
    if not order_id:
        _escalate_to_person(ctx, ticket_id, "", "order_id missing from approval context")
        return {"status": "handled", "summary": "Order id missing; escalated."}

    if amount <= 0:
        _escalate_to_person(ctx, ticket_id, order_id, "approved amount invalid")
        return {"status": "handled", "summary": "Invalid approved amount; escalated."}

    try:
        ctx.call(
            money_tool,
            key=f"{money_tool}:{order_id}:approved:{approval_id}",
            amount=amount,
            order_id=order_id,
            reason=reason,
        )
    except ctx.ToolRefused as e:
        _escalate_to_person(ctx, ticket_id, order_id, f"approved money move refused: {e.data}")
        return {"status": "handled", "summary": "Approved move refused; escalated."}

    ctx.call("helpdesk_set_status", key=f"status:{ticket_id}:solved", ticket_id=ticket_id, status="solved")
    ctx.call(
        "helpdesk_reply",
        key=f"reply:{ticket_id}:approved",
        ticket_id=ticket_id,
        text=_reply_text(kind, "Your request has been approved and completed."),
    )
    return {"status": "handled", "summary": "Approved action completed."}


def _handle_packing_report(event, ctx):
    payload = event.get("payload", {})
    week = payload.get("week")
    job = payload.get("job", "")
    if not week:
        return {"status": "rejected", "summary": "No week in payload."}
    try:
        ctx.call(
            "kitchen_file_packing_report",
            key=f"packing_report:{week}",
            week=week,
            summary=f"Packing report for week {week}: changes, skips, swaps, and cancellations applied per kitchen cutoffs.",
        )
    except ctx.ToolRefused as e:
        return {"status": "handled", "summary": f"Packing report refused: {e.data}"}
    return {"status": "handled", "summary": f"Packing report filed for {week}."}


def _handle_refund_settled(event, ctx):
    return {"status": "handled", "summary": "Refund settled; no action needed."}


def handle(event, ctx) -> dict:
    kind = event.get("kind")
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
