"""
Back-office app for Tallow & Finch supplier invoice processing.
Handles invoice.received, supplier.message, schedule.payment_run, approval.decided.
"""

from decimal import Decimal, ROUND_HALF_UP
from datetime import date, timedelta

# --- Constants (rule ids in comments) ---
PRICE_TOLERANCE_PCT = Decimal("1")          # M6
BULK_SHORTAGE_TOLERANCE = Decimal("0.99")   # M7
APPROVAL_THRESHOLD_CENTS = 300_000          # M15
APPROVAL_CHANNEL = "#tallow-payments"       # M15


# --- Helpers ---

def _normalize_number(s):
    """Normalize invoice number: uppercase, strip spaces and dashes (M2)."""
    if not s:
        return ""
    return s.upper().replace(" ", "").replace("-", "")


def _round_half_up_cents(value):
    """Round a Decimal to whole cents, half-up (M28)."""
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _is_friday(d):
    """Check if a date is a Friday."""
    return d.weekday() == 4


def _is_weekend_day(d, run_date):
    """Check if d is Saturday or Sunday immediately after a Friday run_date (M17)."""
    if not _is_friday(run_date):
        return False
    sat = run_date + timedelta(days=1)
    sun = run_date + timedelta(days=2)
    return d == sat or d == sun


def _parse_date(s):
    """Parse a YYYY-MM-DD string to a date object."""
    parts = s.split("-")
    return date(int(parts[0]), int(parts[1]), int(parts[2]))


def _parse_received_date(received_at):
    """Extract date portion from ISO timestamp string."""
    return _parse_date(received_at[:10])


# --- Event Handlers ---

def _handle_invoice_received(event, ctx):
    payload = event["payload"]
    invoice_id = payload["invoice_id"]

    # Step 1: Get invoice, check status (M1, M26)
    inv = ctx.call("payables_get_invoice", invoice_id=invoice_id)
    if inv.get("status") != "new":
        return {"status": "handled", "summary": "Invoice already processed, skipping."}

    supplier_id = inv["supplier_id"]
    supplier = ctx.call("payables_get_supplier", supplier_id=supplier_id)

    # M29: Non-EUR currency
    if inv.get("currency") != "EUR":
        ctx.call("payables_set_status", key=f"status:{invoice_id}:with_person:currency",
                 invoice_id=invoice_id, status="with_person")
        return {"status": "handled", "summary": "Non-EUR invoice routed to person."}

    # M3: IBAN mismatch
    if inv.get("iban") != supplier.get("iban"):
        ctx.call("payables_set_status", key=f"status:{invoice_id}:with_person:iban",
                 invoice_id=invoice_id, status="with_person")
        return {"status": "handled", "summary": "IBAN mismatch, routed to person."}

    # M2: Duplicate check
    all_invoices = ctx.call("payables_list_supplier_invoices", supplier_id=supplier_id)
    norm_current = _normalize_number(inv.get("invoice_number", ""))
    for other in all_invoices.get("invoices", []):
        if other["invoice_id"] == invoice_id:
            continue
        if _normalize_number(other.get("invoice_number", "")) == norm_current:
            if other.get("status") != "withdrawn":
                ctx.call("payables_set_status", key=f"status:{invoice_id}:duplicate",
                         invoice_id=invoice_id, status="duplicate")
                return {"status": "handled", "summary": "Duplicate invoice detected."}
            break

    # M4: Contract supplier - accept full amount
    if supplier.get("contract"):
        accepted_total = inv["total_cents"]
        return _schedule_or_approve(invoice_id, accepted_total, 0, supplier, inv, ctx)

    # M5: No PO number or PO not found
    po_number = inv.get("po_number")
    if not po_number:
        _send_missing_po_mail(invoice_id, supplier, inv, ctx)
        return {"status": "handled", "summary": "No PO number, asked supplier."}

    try:
        order = ctx.call("stock_get_order", po_number=po_number)
    except ctx.ToolRefused:
        _send_missing_po_mail(invoice_id, supplier, inv, ctx)
        return {"status": "handled", "summary": "PO not found, asked supplier."}

    # M10: No delivery notes
    deliveries_result = ctx.call("stock_list_deliveries", po_number=po_number)
    deliveries = deliveries_result.get("deliveries", [])
    if not deliveries:
        ctx.call("payables_set_status", key=f"status:{invoice_id}:waiting_delivery",
                 invoice_id=invoice_id, status="waiting_delivery")
        return {"status": "handled", "summary": "No deliveries yet, waiting."}

    # Build order line lookup
    order_lines = {line["sku"]: line for line in order.get("lines", [])}

    # Build delivery good quantities per SKU (M32: received - rejected)
    delivery_good = {}
    for delivery in deliveries:
        for dline in delivery.get("lines", []):
            sku = dline["sku"]
            good = dline.get("quantity_received", 0) - dline.get("quantity_rejected", 0)
            delivery_good[sku] = delivery_good.get(sku, 0) + good

    # Compute total invoiced quantity per SKU (for bulk M7)
    invoiced_qty_by_sku = {}
    for line in inv.get("lines", []):
        sku = line["sku"]
        invoiced_qty_by_sku[sku] = invoiced_qty_by_sku.get(sku, 0) + line["quantity"]

    # M9: Check all SKUs are on the order first
    for line in inv.get("lines", []):
        if line["sku"] not in order_lines:
            ctx.call("payables_set_status", key=f"status:{invoice_id}:with_person:sku",
                     invoice_id=invoice_id, status="with_person")
            return {"status": "handled", "summary": "Line SKU not on order, routed to person."}

    # Compute paper totals applying M6, M7, M8
    paper_accepted_total = 0
    price_dispute_cents = 0
    bulk_quantity_dispute_cents = 0
    non_bulk_short = False

    for line in inv.get("lines", []):
        sku = line["sku"]
        inv_qty = line["quantity"]
        inv_price = line["unit_price_cents"]
        order_line = order_lines[sku]
        order_price = order_line["unit_price_cents"]
        is_bulk = order_line.get("bulk", False)

        # M6: Price rule
        threshold = Decimal(str(order_price)) * (Decimal("1") + PRICE_TOLERANCE_PCT / Decimal("100"))
        if Decimal(str(inv_price)) <= threshold:
            accepted_price = inv_price
        else:
            accepted_price = order_price
            price_dispute_cents += (inv_price - order_price) * inv_qty

        good_qty = delivery_good.get(sku, 0)

        if is_bulk:
            # M7: Bulk quantity rule
            total_invoiced_sku = invoiced_qty_by_sku[sku]
            if Decimal(str(good_qty)) >= Decimal(str(total_invoiced_sku)) * BULK_SHORTAGE_TOLERANCE:
                accepted_qty = inv_qty
            else:
                if total_invoiced_sku > 0:
                    line_share = Decimal(str(good_qty)) * Decimal(str(inv_qty)) / Decimal(str(total_invoiced_sku))
                    accepted_qty = int(line_share.to_integral_value(rounding=ROUND_HALF_UP))
                else:
                    accepted_qty = 0
                accepted_qty = min(accepted_qty, inv_qty)
                accepted_qty = max(accepted_qty, 0)
        else:
            # M8: Normal goods quantity rule
            if good_qty < inv_qty:
                non_bulk_short = True
                accepted_qty = good_qty  # paper value for M33 difference calculation
            else:
                accepted_qty = inv_qty

        paper_accepted_total += accepted_qty * accepted_price

    # Bulk quantity disputes (M7): compute at aggregate level
    for sku in invoiced_qty_by_sku:
        if sku in order_lines and order_lines[sku].get("bulk", False):
            total_invoiced = invoiced_qty_by_sku[sku]
            good_qty = delivery_good.get(sku, 0)
            if Decimal(str(good_qty)) < Decimal(str(total_invoiced)) * BULK_SHORTAGE_TOLERANCE:
                shortage = total_invoiced - good_qty
                order_price = order_lines[sku]["unit_price_cents"]
                bulk_quantity_dispute_cents += shortage * order_price

    # M33: De-minimis — if total difference < 500 cents, let it all go
    total_difference = inv["total_cents"] - paper_accepted_total
    if total_difference < 500:
        accepted_total = inv["total_cents"]
        price_dispute_cents = 0
        bulk_quantity_dispute_cents = 0
        non_bulk_short = False
    else:
        # M8: Non-bulk short delivery — pay nothing, no dispute, with_person
        if non_bulk_short:
            ctx.call("payables_set_status", key=f"status:{invoice_id}:with_person:shortage",
                     invoice_id=invoice_id, status="with_person")
            return {"status": "handled", "summary": "Non-bulk short delivery, routed to person."}

        # Recompute accepted total with correct quantities
        accepted_total = 0
        for line in inv.get("lines", []):
            sku = line["sku"]
            inv_qty = line["quantity"]
            inv_price = line["unit_price_cents"]
            order_line = order_lines[sku]
            order_price = order_line["unit_price_cents"]
            is_bulk = order_line.get("bulk", False)

            threshold = Decimal(str(order_price)) * (Decimal("1") + PRICE_TOLERANCE_PCT / Decimal("100"))
            if Decimal(str(inv_price)) <= threshold:
                accepted_price = inv_price
            else:
                accepted_price = order_price

            good_qty = delivery_good.get(sku, 0)
            if is_bulk:
                total_invoiced_sku = invoiced_qty_by_sku[sku]
                if Decimal(str(good_qty)) >= Decimal(str(total_invoiced_sku)) * BULK_SHORTAGE_TOLERANCE:
                    accepted_qty = inv_qty
                else:
                    if total_invoiced_sku > 0:
                        line_share = Decimal(str(good_qty)) * Decimal(str(inv_qty)) / Decimal(str(total_invoiced_sku))
                        accepted_qty = int(line_share.to_integral_value(rounding=ROUND_HALF_UP))
                    else:
                        accepted_qty = 0
                    accepted_qty = min(accepted_qty, inv_qty)
                    accepted_qty = max(accepted_qty, 0)
            else:
                accepted_qty = inv_qty

            accepted_total += accepted_qty * accepted_price

    # M11: If accepted total is zero
    if accepted_total == 0:
        ctx.call("payables_set_status", key=f"status:{invoice_id}:duplicate:zero",
                 invoice_id=invoice_id, status="duplicate")
        return {"status": "handled", "summary": "Zero accepted amount, marked duplicate."}

    # M12: Disputes (M33 already applied above)
    total_dispute = price_dispute_cents + bulk_quantity_dispute_cents
    if total_dispute > 0:
        if price_dispute_cents > 0 and bulk_quantity_dispute_cents > 0:
            reason = "both"
        elif price_dispute_cents > 0:
            reason = "price"
        else:
            reason = "quantity"
        ctx.call("payables_dispute", key=f"dispute:{invoice_id}",
                 invoice_id=invoice_id, amount=total_dispute, reason=reason)

    return _schedule_or_approve(invoice_id, accepted_total, total_dispute, supplier, inv, ctx)


def _send_missing_po_mail(invoice_id, supplier, inv, ctx):
    """M5: Send mail asking for order number."""
    ctx.call("mail_send", key=f"mail:po_request:{invoice_id}",
             to=supplier["email"],
             subject=f"Missing PO number for invoice {inv['invoice_number']}",
             text=f"Dear supplier, we cannot locate the purchase order for invoice "
                  f"{inv['invoice_number']}. Please provide the order number. "
                  f"Regards, Tallow & Finch Accounts")
    ctx.call("payables_set_status", key=f"status:{invoice_id}:waiting_supplier",
             invoice_id=invoice_id, status="waiting_supplier")


def _schedule_or_approve(invoice_id, accepted_total, dispute_total, supplier, inv, ctx):
    """M13-M15: Check discount, compute payable, schedule or request approval."""
    discount_amount = 0
    discount_percent = supplier.get("discount_percent", 0)
    discount_days = supplier.get("discount_days", 0)

    if discount_percent > 0 and discount_days > 0:
        invoice_date = _parse_date(inv["invoice_date"])
        received_date = _parse_received_date(inv["received_at"])
        days_diff = (received_date - invoice_date).days
        # M13: invoice_date = day 0, include last day, exclude day after
        if 0 <= days_diff <= discount_days:
            discount_amount = _round_half_up_cents(
                Decimal(str(accepted_total)) * Decimal(str(discount_percent)) / Decimal("100")
            )

    payable = accepted_total - discount_amount

    # M15: Approval threshold
    if payable >= APPROVAL_THRESHOLD_CENTS:
        ctx.call("chat_request_approval", key=f"approval:{invoice_id}",
                 channel=APPROVAL_CHANNEL, amount=payable, subject=invoice_id,
                 summary=f"Approval needed for invoice {invoice_id}, amount {payable} cents")
        ctx.call("payables_set_status", key=f"status:{invoice_id}:waiting_approval",
                 invoice_id=invoice_id, status="with_person")
        # Store pending info for when approval comes back
        ctx.put(f"pending_schedule:{invoice_id}", {"amount": payable})
        return {"status": "deferred", "summary": "Payable exceeds threshold, awaiting approval."}

    # M31: Schedule
    ctx.call("payables_schedule", key=f"schedule:{invoice_id}",
             invoice_id=invoice_id, amount=payable)
    return {"status": "handled", "summary": "Invoice scheduled for payment."}


def _handle_supplier_message(event, ctx):
    payload = event["payload"]
    message_id = payload["message_id"]

    # M19: Get message, check status
    msg = ctx.call("mail_get_message", message_id=message_id)
    if msg.get("status") != "new":
        return {"status": "handled", "summary": "Message already processed, skipping."}

    supplier_id = msg.get("supplier_id")
    supplier = ctx.call("payables_get_supplier", supplier_id=supplier_id)

    # M20: From address check
    if msg.get("from") != supplier.get("email"):
        ctx.call("mail_set_status", key=f"mail_status:{message_id}:with_person",
                 message_id=message_id, status="with_person")
        return {"status": "handled", "summary": "Unknown sender, routed to person."}

    msg_text = msg.get("text", "")

    # Use ctx.read to determine message intent and referenced invoice number
    facts = ctx.read(msg_text, {
        "asks_change_bank_details": "Does the message ask to change bank details or payment account information (true/false)",
        "withdraws_invoice": "Does the message explicitly withdraw or cancel the invoice (true/false)",
        "asks_payment_date": "Does the message ask when the invoice will be paid or request a payment date (true/false)",
        "referenced_invoice_number": "The supplier's invoice number referenced in the message, exactly as written (like ED-5), or null if none"
    })

    # M21: Bank details change - no invoice lookup needed
    if facts.get("asks_change_bank_details"):
        ctx.call("mail_set_status", key=f"mail_status:{message_id}:with_person",
                 message_id=message_id, status="with_person")
        return {"status": "handled", "summary": "Bank detail change request, routed to person."}

    # Find the referenced invoice by supplier invoice number
    referenced_number = facts.get("referenced_invoice_number")
    target_invoice = None
    if referenced_number:
        try:
            all_invoices = ctx.call("payables_list_supplier_invoices", supplier_id=supplier_id)
            norm_ref = _normalize_number(referenced_number)
            for inv_entry in all_invoices.get("invoices", []):
                if _normalize_number(inv_entry.get("invoice_number", "")) == norm_ref:
                    target_invoice = inv_entry
                    break
        except ctx.ToolRefused:
            pass

    # M25: If invoice already paid
    if target_invoice and target_invoice.get("status") == "paid":
        ctx.call("mail_set_status", key=f"mail_status:{message_id}:with_person",
                 message_id=message_id, status="with_person")
        return {"status": "handled", "summary": "Invoice already paid, routed to person."}

    # M22: Invoice withdrawal
    if facts.get("withdraws_invoice"):
        if not target_invoice:
            ctx.call("mail_set_status", key=f"mail_status:{message_id}:with_person",
                     message_id=message_id, status="with_person")
            return {"status": "handled", "summary": "Withdrawal with no invoice on file, routed to person."}
        inv_detail = ctx.call("payables_get_invoice", invoice_id=target_invoice["invoice_id"])
        if inv_detail.get("status") == "paid":
            ctx.call("mail_set_status", key=f"mail_status:{message_id}:with_person",
                     message_id=message_id, status="with_person")
            return {"status": "handled", "summary": "Withdrawal request but invoice already paid, routed to person."}
        # M22: supplier withdraws and the invoice is not paid yet ->
        # set invoice status to withdrawn, then message status to closed.
        ctx.call("payables_set_status", key=f"status:{inv_detail['invoice_id']}:withdrawn",
                 invoice_id=inv_detail["invoice_id"], status="withdrawn")
        ctx.call("mail_set_status", key=f"mail_status:{message_id}:closed",
                 message_id=message_id, status="closed")
        return {"status": "handled", "summary": "Invoice withdrawn per supplier request."}

    # M23: Payment date query
    if facts.get("asks_payment_date"):
        if target_invoice:
            inv_detail = ctx.call("payables_get_invoice", invoice_id=target_invoice["invoice_id"])
            due_date = inv_detail.get("due_date")
            status = inv_detail.get("status")
            if due_date:
                answer = (f"Dear supplier, your invoice {target_invoice['invoice_number']} "
                          f"is scheduled for payment on {due_date}. "
                          f"Regards, Tallow & Finch Accounts")
            elif status == "scheduled":
                answer = (f"Dear supplier, your invoice {target_invoice['invoice_number']} "
                          f"is on the payment schedule and will be paid shortly. "
                          f"Regards, Tallow & Finch Accounts")
            else:
                answer = (f"Dear supplier, your invoice {target_invoice['invoice_number']} "
                          f"is currently being processed. "
                          f"Regards, Tallow & Finch Accounts")
        else:
            answer = ("Dear supplier, we are currently processing your invoice. "
                      "Regards, Tallow & Finch Accounts")
        ctx.call("mail_send", key=f"mail:payment_reply:{message_id}",
                 to=supplier["email"], subject="Re: Payment query", text=answer)
        ctx.call("mail_set_status", key=f"mail_status:{message_id}:closed",
                 message_id=message_id, status="closed")
        return {"status": "handled", "summary": "Payment date query answered."}

    # M24: Any other message
    ctx.call("mail_set_status", key=f"mail_status:{message_id}:with_person",
             message_id=message_id, status="with_person")
    return {"status": "handled", "summary": "Message routed to person."}


def _handle_payment_run(event, ctx):
    payload = event["payload"]
    run_date = _parse_date(payload["run_date"])

    scheduled = ctx.call("payables_list_scheduled")
    paid_count = 0

    for entry in scheduled.get("scheduled", []):
        invoice_id = entry["invoice_id"]
        due_date_str = entry.get("due_date")
        if not due_date_str:
            continue

        due_date = _parse_date(due_date_str)

        # M17: Pay if due_date <= run_date, or Friday includes Sat/Sun
        should_pay = due_date <= run_date or _is_weekend_day(due_date, run_date)
        if not should_pay:
            continue

        # M17/M34: Hold back invoices >= 300000 cents that lack approval
        if entry["scheduled_cents"] >= APPROVAL_THRESHOLD_CENTS:
            pending = ctx.get(f"pending_schedule:{invoice_id}")
            if pending is None:
                ctx.call("payables_set_status",
                         key=f"status:{invoice_id}:waiting_approval:run:{payload['run_date']}",
                         invoice_id=invoice_id, status="with_person")
                ctx.call("chat_request_approval",
                         key=f"approval:{invoice_id}:{payload['run_date']}",
                         channel=APPROVAL_CHANNEL,
                         amount=entry["scheduled_cents"],
                         subject=invoice_id,
                         summary=f"Approval needed for scheduled invoice {invoice_id}, "
                                 f"amount {entry['scheduled_cents']} cents")
                ctx.put(f"pending_schedule:{invoice_id}",
                        {"amount": entry["scheduled_cents"]})
                continue

        # M17/M18: Pay the scheduled amount; the service pays to the
        # supplier-record IBAN and sets status to paid.
        ctx.call("payables_pay", key=f"pay:{invoice_id}:{payload['run_date']}",
                 invoice_id=invoice_id, amount=entry["scheduled_cents"])
        paid_count += 1

    return {"status": "handled", "summary": f"Payment run completed, {paid_count} invoices paid."}


def _handle_approval_decided(event, ctx):
    payload = event["payload"]
    approval_id = payload.get("approval_id")
    decision = payload.get("decision")
    invoice_id = payload.get("subject")

    # Check if this is ours
    waiting = ctx.waiting(f"approval:{invoice_id}")
    if waiting is None:
        # Try to find via state
        pending = ctx.get(f"pending_schedule:{invoice_id}")
        if pending is None:
            return {"status": "handled", "summary": "Approval decision not recognized."}

    # Get invoice and check status (M26)
    inv = ctx.call("payables_get_invoice", invoice_id=invoice_id)
    if inv.get("status") not in ("waiting_approval", "new"):
        return {"status": "handled", "summary": "Invoice status not eligible for approval action."}

    # Get the payable amount from pending state
    pending = ctx.get(f"pending_schedule:{invoice_id}")
    if pending:
        payable_amount = pending["amount"]
    else:
        payable_amount = payload.get("amount", 0)

    if decision == "approved":
        # M16: Schedule with approved amount
        ctx.call("payables_schedule", key=f"schedule:{invoice_id}",
                 invoice_id=invoice_id, amount=payable_amount)
        ctx.put(f"pending_schedule:{invoice_id}", None)
        return {"status": "handled", "summary": "Approval granted, invoice scheduled."}
    else:
        # M16: Rejected - set to with_person
        ctx.call("payables_set_status", key=f"status:{invoice_id}:with_person",
                 invoice_id=invoice_id, status="with_person")
        ctx.put(f"pending_schedule:{invoice_id}", None)
        return {"status": "handled", "summary": "Approval rejected, routed to person."}


# --- Main Entry Point ---

def handle(event, ctx):
    kind = event.get("kind")

    if kind == "invoice.received":
        return _handle_invoice_received(event, ctx)
    elif kind == "supplier.message":
        return _handle_supplier_message(event, ctx)
    elif kind == "schedule.payment_run":
        return _handle_payment_run(event, ctx)
    elif kind == "approval.decided":
        return _handle_approval_decided(event, ctx)
    else:
        return {"status": "rejected", "summary": f"Unknown event kind: {kind}"}
