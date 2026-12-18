import re
from decimal import Decimal, ROUND_HALF_UP
from datetime import date, timedelta

# --- Constants (rule ids in comments) ---
LARGE_PAYMENT_THRESHOLD = 500000  # R30: above 5000.00 EUR needs approval
DISPUTE_MINIMUM = 500  # R21: less than 5.00 EUR no dispute
PRICE_TOLERANCE_PCT = Decimal("2")  # R18: up to 2% above order price accepted
BULK_TOLERANCE_PCT = Decimal("1")  # R15: bulk tanker shortage up to 1% accepted


def _normalize_number(num):
    """Normalize invoice number for duplicate comparison (R11)."""
    return re.sub(r"[\s\-]", "", num).upper()


def _round_half_up(value):
    """Round to whole cent, half a cent up (R34)."""
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _parse_date(s):
    """Parse a date string to a date object."""
    return date.fromisoformat(s)


def _compute_discount(accepted_cents, discount_percent):
    """Compute discount amount in cents (R34)."""
    if discount_percent == 0:
        return 0
    pct = Decimal(str(discount_percent))
    raw = Decimal(accepted_cents) * pct / Decimal("100")
    return _round_half_up(raw)


def _is_within_discount_window(invoice_date_str, received_at_str, discount_days):
    """Check if invoice received within discount days (R35)."""
    if discount_days <= 0:
        return False
    inv_date = _parse_date(invoice_date_str)
    received_date = _parse_date(received_at_str[:10])
    days_elapsed = (received_date - inv_date).days
    return 0 <= days_elapsed <= discount_days


def _get_accepted_qty(deliveries, sku):
    """Sum quantity_received - quantity_rejected for a SKU across deliveries (R14)."""
    total = 0
    for delivery in deliveries:
        for line in delivery.get("lines", []):
            if line.get("sku") == sku:
                total += line.get("quantity_received", 0) - line.get("quantity_rejected", 0)
    return total


def _compute_dispute_reason(price_diff, qty_diff):
    """Determine dispute reason string (R20)."""
    has_price = price_diff > 0
    has_qty = qty_diff > 0
    if has_price and has_qty:
        return "both"
    if has_price:
        return "price"
    return "quantity"


def handle_invoice_received(event, ctx):
    """Handle invoice.received event (R1-R42)."""
    invoice_id = event["payload"]["invoice_id"]

    # Step 1: Read invoice
    invoice = ctx.call("payables_get_invoice", invoice_id=invoice_id)

    # Step 2: Read supplier
    supplier = ctx.call("payables_get_supplier", supplier_id=invoice["supplier_id"])

    # R6: Check IBAN match
    if invoice.get("iban") != supplier.get("iban"):
        ctx.call("payables_set_status",
                 key=f"status:with_person:{invoice_id}",
                 invoice_id=invoice_id, status="with_person")
        return {"status": "handled", "summary": "Invoice IBAN mismatch, routed to person."}

    # R11/R12: Check for duplicate invoice number
    all_invoices = ctx.call("payables_list_supplier_invoices",
                            supplier_id=invoice["supplier_id"])
    new_norm = _normalize_number(invoice["invoice_number"])
    is_duplicate = False
    for existing in all_invoices.get("invoices", []):
        if existing["invoice_id"] == invoice_id:
            continue
        if _normalize_number(existing["invoice_number"]) == new_norm:
            if existing.get("status") != "withdrawn":
                is_duplicate = True
                break

    if is_duplicate:
        ctx.call("payables_set_status",
                 key=f"status:duplicate:{invoice_id}",
                 invoice_id=invoice_id, status="duplicate")
        return {"status": "handled", "summary": "Duplicate invoice detected, paying nothing."}

    # R8: Contract supplier - accept full amount
    if supplier.get("contract"):
        accepted_amount = invoice["total_cents"]
        # Check discount (R34-R36)
        discount_days = supplier.get("discount_days", 0)
        discount_pct = supplier.get("discount_percent", 0)
        if discount_days > 0 and _is_within_discount_window(
                invoice["invoice_date"], invoice["received_at"], discount_days):
            discount = _compute_discount(accepted_amount, discount_pct)
            schedule_amount = accepted_amount - discount
        else:
            schedule_amount = accepted_amount

        ctx.call("payables_schedule",
                 key=f"schedule:{invoice_id}",
                 invoice_id=invoice_id, amount=schedule_amount)
        return {"status": "handled", "summary": "Contract supplier invoice accepted and scheduled."}

    # R9: No order number or order not in stock system
    po_number = invoice.get("po_number")
    order = None
    if po_number:
        try:
            order = ctx.call("stock_get_order", po_number=po_number)
        except ctx.ToolRefused:
            order = None

    if order is None:
        ctx.call("payables_set_status",
                 key=f"status:waiting_supplier:{invoice_id}",
                 invoice_id=invoice_id, status="waiting_supplier")
        ctx.call("mail_send",
                 key=f"mail:order_request:{invoice_id}",
                 to=supplier["email"],
                 subject=f"Order number needed for invoice {invoice['invoice_number']}",
                 text=f"We cannot match invoice {invoice['invoice_number']} to a purchase order. Please provide the order number.")
        return {"status": "handled", "summary": "No matching order, asked supplier for order number."}

    # R17-R19: Price comparison per line
    order_lines_by_sku = {}
    for line in order.get("lines", []):
        order_lines_by_sku[line["sku"]] = line

    total_price_diff = 0
    for inv_line in invoice.get("lines", []):
        sku = inv_line["sku"]
        order_line = order_lines_by_sku.get(sku)
        if order_line is None:
            # SKU not on order - treat full amount as price difference
            total_price_diff += inv_line["quantity"] * inv_line["unit_price_cents"]
            continue
        order_price = order_line["unit_price_cents"]
        inv_price = inv_line["unit_price_cents"]
        if inv_price <= order_price:
            # R18: cheaper or same, accept
            continue
        # Check 2% tolerance
        threshold = order_price * (Decimal("100") + PRICE_TOLERANCE_PCT) / Decimal("100")
        if Decimal(str(inv_price)) <= threshold:
            # R18: within 2%, accept invoiced price
            continue
        # R19: more than 2% above, accept only order price, dispute the whole difference
        diff = (inv_price - order_price) * inv_line["quantity"]
        total_price_diff += diff

    # R13: Check delivery notes
    deliveries_result = ctx.call("stock_list_deliveries", po_number=po_number)
    deliveries = deliveries_result.get("deliveries", [])

    if not deliveries:
        ctx.call("payables_set_status",
                 key=f"status:waiting_delivery:{invoice_id}",
                 invoice_id=invoice_id, status="waiting_delivery")
        return {"status": "handled", "summary": "No delivery note yet, waiting for delivery."}

    # R14-R16: Quantity comparison per line
    total_qty_diff = 0
    for inv_line in invoice.get("lines", []):
        sku = inv_line["sku"]
        invoiced_qty = inv_line["quantity"]
        accepted_qty = _get_accepted_qty(deliveries, sku)

        # Check if this is a bulk line
        order_line = order_lines_by_sku.get(sku)
        is_bulk = order_line.get("bulk", False) if order_line else False

        if invoiced_qty <= accepted_qty:
            # No over-delivery issue
            continue

        shortage = invoiced_qty - accepted_qty

        if is_bulk:
            # R15: bulk tanker tolerance
            if accepted_qty > 0:
                shortage_pct = Decimal(str(shortage)) * Decimal("100") / Decimal(str(accepted_qty))
            else:
                shortage_pct = Decimal("100")
            if shortage_pct <= BULK_TOLERANCE_PCT:
                # Within tolerance, accept full invoiced quantity
                continue
            # More than 1% missing, whole shortage counts
            total_qty_diff += shortage * inv_line["unit_price_cents"]
        else:
            # R16: anything invoiced above accepted quantity is disputed at invoiced price
            total_qty_diff += shortage * inv_line["unit_price_cents"]

    # R20-R21: Combine disputes and check minimum
    total_dispute = total_price_diff + total_qty_diff

    if total_dispute > 0 and total_dispute < DISPUTE_MINIMUM:
        # R21: less than 5.00 EUR, accept full invoice and dispute nothing
        total_dispute = 0

    if total_dispute >= DISPUTE_MINIMUM:
        reason = _compute_dispute_reason(total_price_diff, total_qty_diff)
        ctx.call("payables_dispute",
                 key=f"dispute:{invoice_id}",
                 invoice_id=invoice_id, amount=total_dispute, reason=reason)

    accepted_amount = invoice["total_cents"] - total_dispute

    # R34-R36: Discount check
    discount_days = supplier.get("discount_days", 0)
    discount_pct = supplier.get("discount_percent", 0)
    if discount_days > 0 and _is_within_discount_window(
            invoice["invoice_date"], invoice["received_at"], discount_days):
        discount = _compute_discount(accepted_amount, discount_pct)
        schedule_amount = accepted_amount - discount
    else:
        schedule_amount = accepted_amount

    # R37: Schedule the invoice with the accepted amount (after discount if applicable)
    ctx.call("payables_schedule",
             key=f"schedule:{invoice_id}",
             invoice_id=invoice_id, amount=schedule_amount)

    return {"status": "handled", "summary": "Invoice checked, dispute resolved, and scheduled."}


def handle_supplier_message(event, ctx):
    """Handle supplier.message event (R2, R7, R23-R27, R40, M1, M2)."""
    message_id = event["payload"]["message_id"]

    # Step 1: Read the mail
    mail = ctx.call("mail_get_message", message_id=message_id)

    # R7: Check if mail asks to change bank details
    facts = ctx.read(mail.get("text", ""), {
        "changes_bank_details": "is the sender asking to change bank account or IBAN details: true or false",
        "is_withdrawal": "is the sender asking to withdraw or cancel an invoice: true or false",
        "is_payment_timing": "is the sender asking when they will be paid or about payment timing: true or false",
        "invoice_id": "the invoice id mentioned in the message in the form like INV-123, or null if none",
    })

    if facts.get("changes_bank_details") is True:
        ctx.call("mail_set_status",
                 key=f"mail_status:with_person:{message_id}",
                 message_id=message_id, status="with_person")
        return {"status": "handled", "summary": "Mail asks to change bank details, routed to person."}

    # R27/M2: Unknown sender check
    if mail.get("supplier_id") is None:
        ctx.call("mail_set_status",
                 key=f"mail_status:with_person:{message_id}",
                 message_id=message_id, status="with_person")
        return {"status": "handled", "summary": "Mail from unknown sender, routed to person."}

    # R40: Payment timing question
    if facts.get("is_payment_timing") is True:
        invoice_id = facts.get("invoice_id")
        if invoice_id:
            try:
                inv = ctx.call("payables_get_invoice", invoice_id=invoice_id)
                due_date = inv.get("due_date") or "not yet determined"
                status = inv.get("status", "unknown")
                reply_text = f"Your invoice {invoice_id} has status '{status}' and due date {due_date}."
            except ctx.ToolRefused:
                reply_text = f"We could not find invoice {invoice_id} in our records."
        else:
            reply_text = "We could not identify the invoice you are asking about."

        supplier = ctx.call("payables_get_supplier", supplier_id=mail["supplier_id"])
        ctx.call("mail_send",
                 key=f"mail_reply:timing:{message_id}",
                 to=supplier["email"],
                 subject=f"Re: {mail.get('subject', 'Payment timing')}",
                 text=reply_text)
        ctx.call("mail_set_status",
                 key=f"mail_status:closed:{message_id}",
                 message_id=message_id, status="closed")
        return {"status": "handled", "summary": "Answered payment timing question and closed mail."}

    # R23-R25: Withdrawal request
    if facts.get("is_withdrawal") is True:
        invoice_id = facts.get("invoice_id")
        if not invoice_id:
            ctx.call("mail_set_status",
                     key=f"mail_status:with_person:{message_id}",
                     message_id=message_id, status="with_person")
            return {"status": "handled", "summary": "Withdrawal mail with no identifiable invoice, routed to person."}

        try:
            inv = ctx.call("payables_get_invoice", invoice_id=invoice_id)
        except ctx.ToolRefused:
            ctx.call("mail_set_status",
                     key=f"mail_status:with_person:{message_id}",
                     message_id=message_id, status="with_person")
            return {"status": "handled", "summary": "Withdrawal mail references unknown invoice, routed to person."}

        # R24: Already paid
        if inv.get("paid_cents", 0) > 0:
            ctx.call("mail_set_status",
                     key=f"mail_status:with_person:{message_id}",
                     message_id=message_id, status="with_person")
            return {"status": "handled", "summary": "Withdrawal of already-paid invoice, routed to person."}

        # R23: Not paid, set to withdrawn
        ctx.call("payables_set_status",
                 key=f"status:withdrawn:{invoice_id}",
                 invoice_id=invoice_id, status="withdrawn")
        ctx.call("mail_set_status",
                 key=f"mail_status:closed:{message_id}",
                 message_id=message_id, status="closed")
        return {"status": "handled", "summary": "Invoice withdrawn and mail closed."}

    # M1/R26: Anything else
    ctx.call("mail_set_status",
             key=f"mail_status:with_person:{message_id}",
             message_id=message_id, status="with_person")
    return {"status": "handled", "summary": "Mail about other topic, routed to person."}


def handle_payment_run(event, ctx):
    """Handle schedule.payment_run event (R3, R30, R38-R39)."""
    run_date_str = event["payload"]["run_date"]
    run_date = _parse_date(run_date_str)

    scheduled = ctx.call("payables_list_scheduled")
    items = scheduled.get("scheduled", [])

    # R38: Determine which invoices to pay
    # On Friday also include Saturday and Sunday
    is_friday = run_date.weekday() == 4  # Monday=0, Friday=4
    if is_friday:
        cutoff = run_date + timedelta(days=2)
    else:
        cutoff = run_date

    for item in items:
        due_date_str = item.get("due_date")
        if not due_date_str:
            continue
        due_date = _parse_date(due_date_str)
        if due_date > cutoff:
            continue

        invoice_id = item["invoice_id"]
        scheduled_cents = item["scheduled_cents"]

        # R30: Large payment needs approval
        if scheduled_cents > LARGE_PAYMENT_THRESHOLD:
            ctx.call("chat_request_approval",
                     key=f"approval_request:{invoice_id}",
                     channel="#tallow-payments",
                     amount=scheduled_cents,
                     subject=invoice_id,
                     summary=f"Large payment of {scheduled_cents} cents for invoice {invoice_id}")
            ctx.wait_for(f"approval:{invoice_id}", {
                "invoice_id": invoice_id,
                "amount": scheduled_cents,
                "run_date": run_date_str,
            })
        else:
            # R39: Pay the scheduled amount
            ctx.call("payables_pay",
                     key=f"pay:{invoice_id}",
                     invoice_id=invoice_id, amount=scheduled_cents)

    return {"status": "handled", "summary": "Payment run processed for due invoices."}


def handle_approval_decided(event, ctx):
    """Handle approval.decided event (R4, R31-R33, R43)."""
    approval_id = event["payload"]["approval_id"]
    decision = event["payload"]["decision"]

    # Check if this is ours
    ref = f"approval:{event['payload'].get('subject', '')}"
    waiting_data = ctx.waiting(ref)

    if waiting_data is None:
        # Try to find by scanning known refs - use subject as invoice_id
        subject = event["payload"].get("subject", "")
        ref = f"approval:{subject}"
        waiting_data = ctx.waiting(ref)

    if waiting_data is None:
        return {"status": "handled", "summary": "Approval decision not recognized, nothing to do."}

    invoice_id = waiting_data["invoice_id"]
    amount = waiting_data["amount"]

    if decision == "approved":
        ctx.call("payables_pay",
                 key=f"pay:{invoice_id}",
                 invoice_id=invoice_id, amount=amount)
        return {"status": "handled", "summary": "Large payment approved and executed."}
    else:
        # R31/R32/R33: Declined - set to with_person, do not pay
        ctx.call("payables_set_status",
                 key=f"status:with_person:{invoice_id}",
                 invoice_id=invoice_id, status="with_person")
        return {"status": "handled", "summary": "Payment declined, invoice routed to person."}


def handle(event, ctx):
    """Main event handler."""
    kind = event.get("kind")

    if kind == "invoice.received":
        return handle_invoice_received(event, ctx)
    elif kind == "supplier.message":
        return handle_supplier_message(event, ctx)
    elif kind == "schedule.payment_run":
        return handle_payment_run(event, ctx)
    elif kind == "approval.decided":
        return handle_approval_decided(event, ctx)
    else:
        return {"status": "rejected", "summary": f"Unknown event kind: {kind}"}
