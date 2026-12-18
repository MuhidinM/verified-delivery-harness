from decimal import Decimal, ROUND_HALF_UP

APPROVAL_THRESHOLD_CENTS = 300000   # R30, R31
PRICE_TOLERANCE_PERCENT = 1         # R14, R15
BULK_TANKER_TOLERANCE_PERCENT = 1   # R51
DISPUTE_MINIMUM_CENTS = 500         # R18, R19
PAYMENT_RUN_HOUR_UTC = 17           # R45
STANDARD_PAYMENT_DAYS = 14          # numbers


def _key(*parts):
    return ":".join(str(p) for p in parts)


def _normalize_invoice_number(number):
    return "".join(ch.lower() for ch in number if ch not in (" ", "-"))


def _round_half_up_cents(amount_cents):
    return int(Decimal(str(amount_cents)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _is_working_day(d):
    return d.weekday() < 5


def _is_friday(d):
    return d.weekday() == 4


def _weekend_after_friday(d):
    return [d.fromordinal(d.toordinal() + 1), d.fromordinal(d.toordinal() + 2)]


def _read_text_facts(ctx, text, fields):
    return ctx.read(text, fields)


def _handle_invoice_received(ctx, payload):
    invoice = payload.get("invoice")
    if not invoice:
        return {"status": "handled", "summary": "No invoice to process."}

    invoice_id = invoice.get("invoice_id") or invoice.get("id")
    if not invoice_id:
        return {"status": "handled", "summary": "Invoice has no id."}

    inv = ctx.call("payables_get_invoice", invoice_id=invoice_id)
    if inv.get("refused"):
        return {"status": "handled", "summary": "Invoice not found."}

    supplier_id = inv.get("supplier_id")
    supplier = ctx.call("payables_get_supplier", supplier_id=supplier_id)
    if supplier.get("refused"):
        return {"status": "handled", "summary": "Supplier not found."}

    # R1, R2, R3: duplicate check before anything else
    existing = ctx.call("payables_list_supplier_invoices", supplier_id=supplier_id)
    incoming_number = inv.get("invoice_number", "")
    incoming_norm = _normalize_invoice_number(incoming_number)
    for old in existing.get("invoices", []):
        old_number = old.get("invoice_number", "")
        if old.get("invoice_id") == invoice_id:
            continue
        if _normalize_invoice_number(old_number) == incoming_norm:
            ctx.call("payables_set_status", key=_key("duplicate", invoice_id), invoice_id=invoice_id, status="duplicate")
            return {"status": "handled", "summary": "Duplicate invoice; paid nothing."}

    # R4: IBAN check before anything else
    if inv.get("iban") != supplier.get("iban"):
        ctx.call("payables_set_status", key=_key("with_person", invoice_id), invoice_id=invoice_id, status="with_person")
        return {"status": "handled", "summary": "IBAN mismatch; handed to a person."}

    # R5: email asking to change bank details
    remark = inv.get("remark") or ""
    facts = _read_text_facts(ctx, remark, {
        "asks_bank_change": "does the remark ask to change bank details: true or false",
    })
    if facts.get("asks_bank_change"):
        ctx.call("payables_set_status", key=_key("with_person", invoice_id), invoice_id=invoice_id, status="with_person")
        return {"status": "handled", "summary": "Bank detail change request; handed to a person."}

    is_contract = bool(supplier.get("contract"))

    # R6: contract supplier accepts full amount, no order/delivery note needed
    if is_contract:
        accepted_amount = int(inv.get("total_cents", 0))
        disputed_amount = 0
        dispute_reason = None
    else:
        po_number = inv.get("po_number")
        if not po_number:
            # R7: cannot match to order or delivery note
            ctx.call("mail_send", key=_key("ask_order", invoice_id), to=supplier.get("email"), subject="Order number needed", text="Please provide the order number for invoice " + invoice_id)
            ctx.call("payables_set_status", key=_key("waiting_supplier", invoice_id), invoice_id=invoice_id, status="waiting_supplier")
            return {"status": "handled", "summary": "No order; asked supplier for order number."}

        order = ctx.call("stock_get_order", po_number=po_number)
        if order.get("refused"):
            ctx.call("mail_send", key=_key("ask_order", invoice_id), to=supplier.get("email"), subject="Order number needed", text="Please provide the order number for invoice " + invoice_id)
            ctx.call("payables_set_status", key=_key("waiting_supplier", invoice_id), invoice_id=invoice_id, status="waiting_supplier")
            return {"status": "handled", "summary": "Order not found; asked supplier for order number."}

        # R9: no delivery note yet
        deliveries = ctx.call("stock_list_deliveries", po_number=po_number)
        if deliveries.get("refused") or not deliveries.get("deliveries"):
            ctx.call("payables_set_status", key=_key("waiting_delivery", invoice_id), invoice_id=invoice_id, status="waiting_delivery")
            return {"status": "handled", "summary": "No delivery note yet; waiting."}

        # R50, R51: short deliveries route to with_person, no payment, no dispute
        order_lines = {l.get("sku"): l for l in order.get("lines", [])}
        accepted_qty_by_sku = {}
        for dn in deliveries.get("deliveries", []):
            for line in dn.get("lines", []):
                sku = line.get("sku")
                good = int(line.get("quantity_received", 0)) - int(line.get("quantity_rejected", 0))
                accepted_qty_by_sku[sku] = accepted_qty_by_sku.get(sku, 0) + max(good, 0)

        price_dispute_cents = 0
        accepted_amount = 0
        short_delivery = False

        for inv_line in inv.get("lines", []):
            sku = inv_line.get("sku")
            invoiced_qty = int(inv_line.get("quantity", 0))
            invoiced_price = int(inv_line.get("unit_price_cents", 0))
            order_line = order_lines.get(sku)
            if not order_line:
                continue
            order_price = int(order_line.get("unit_price_cents", 0))
            bulk = bool(order_line.get("bulk", False))
            accepted_qty = accepted_qty_by_sku.get(sku, 0)

            # R50: regular line - if invoiced qty exceeds accepted good qty, with_person
            # R51: bulk tanker line - if invoiced qty exceeds accepted good qty by >1%, with_person
            if bulk:
                shortage = invoiced_qty - accepted_qty
                if shortage > 0:
                    tolerance = invoiced_qty * Decimal(BULK_TANKER_TOLERANCE_PERCENT) / Decimal(100)
                    if shortage > tolerance:
                        short_delivery = True
                        break
            else:
                if invoiced_qty > accepted_qty:
                    short_delivery = True
                    break

            # price comparison (R14, R15, R16)
            if invoiced_price <= order_price:
                accept_price = invoiced_price
                price_dispute = 0
            else:
                diff_percent = Decimal(invoiced_price - order_price) * Decimal(100) / Decimal(order_price) if order_price else Decimal(0)
                if diff_percent <= Decimal(PRICE_TOLERANCE_PERCENT):
                    accept_price = invoiced_price
                    price_dispute = 0
                else:
                    accept_price = order_price
                    price_dispute = invoiced_price - order_price

            price_dispute_cents += price_dispute * invoiced_qty
            accepted_amount += invoiced_qty * accept_price

        if short_delivery:
            ctx.call("payables_set_status", key=_key("with_person", invoice_id), invoice_id=invoice_id, status="with_person")
            return {"status": "handled", "summary": "Short delivery; invoice with person."}

        disputed_amount = price_dispute_cents
        dispute_reason = "price" if price_dispute_cents > 0 else None

    # R17, R18, R19: combine disputes, minimum threshold
    if disputed_amount > 0:
        if disputed_amount < DISPUTE_MINIMUM_CENTS:
            accepted_amount = int(inv.get("total_cents", 0))
            disputed_amount = 0
            dispute_reason = None
        elif disputed_amount == DISPUTE_MINIMUM_CENTS:
            pass  # dispute it (R19)
        else:
            ctx.call("payables_dispute", key=_key("dispute", invoice_id), invoice_id=invoice_id, amount=disputed_amount, reason=dispute_reason or "both")

    # R20-R24: early-payment discount
    discount_percent = int(supplier.get("discount_percent", 0))
    discount_days = int(supplier.get("discount_days", 0))
    received_at = inv.get("received_at")
    invoice_date = inv.get("invoice_date")

    pays_now = False
    discount_cents = 0
    if discount_percent > 0 and discount_days > 0 and received_at and invoice_date:
        # R21, R22: invoice date day 0, received_at decides deadline
        from datetime import datetime, timedelta
        received_dt = datetime.fromisoformat(received_at.replace("Z", "+00:00"))
        deadline = received_dt.date() + timedelta(days=discount_days)
        run_date = ctx.now.date()
        if run_date <= deadline:
            pays_now = True
            if accepted_amount > 0:
                discount_cents = _round_half_up_cents(accepted_amount * Decimal(discount_percent) / Decimal(100))  # R23
            else:
                discount_cents = 0  # R24

    amount_to_pay = accepted_amount - discount_cents

    # R30, R31: approval threshold on money leaving bank (>= 3000 euro)
    needs_approval = amount_to_pay >= APPROVAL_THRESHOLD_CENTS

    if needs_approval:
        ctx.call("chat_request_approval", key=_key("approval", invoice_id), channel="#tallow-payments", amount=amount_to_pay, subject=invoice_id, summary="Payment for invoice " + invoice_id)
        ctx.wait_for("approval:" + invoice_id, {"invoice_id": invoice_id, "amount": amount_to_pay})
        return {"status": "deferred", "summary": "Payment above limit; awaiting approval."}

    if pays_now:
        ctx.call("payables_pay", key=_key("pay", invoice_id), invoice_id=invoice_id, amount=amount_to_pay)
        return {"status": "handled", "summary": "Paid now with early-payment discount."}
    else:
        ctx.call("payables_schedule", key=_key("schedule", invoice_id), invoice_id=invoice_id, amount=accepted_amount)
        return {"status": "handled", "summary": "Scheduled for payment."}


def _handle_supplier_message(ctx, payload):
    message_id = payload.get("message_id")
    if not message_id:
        return {"status": "handled", "summary": "No message id."}

    msg = ctx.call("mail_get_message", message_id=message_id)
    if msg.get("refused"):
        return {"status": "handled", "summary": "Message not found."}

    from_addr = msg.get("from", "")
    supplier_id = msg.get("supplier_id")
    supplier = ctx.call("payables_get_supplier", supplier_id=supplier_id) if supplier_id else {}

    # R37: unknown address
    known_addresses = set()
    if supplier:
        known_addresses.add(supplier.get("email", ""))
    # also check invoice IBAN match? No, R37 is about mail address unknown
    if from_addr not in known_addresses and from_addr:
        ctx.call("mail_set_status", key=_key("with_person", message_id), message_id=message_id, status="with_person")
        return {"status": "handled", "summary": "Unknown sender; handed to a person."}

    text = msg.get("text", "")
    subject = msg.get("subject", "")

    # R5: asks to change bank details
    facts = _read_text_facts(ctx, text, {
        "asks_bank_change": "does the mail ask to change bank details: true or false",
        "is_withdrawal": "does the mail say they are withdrawing an invoice: true or false",
        "asks_payment_date": "does the mail only ask when the payment will come: true or false",
    })

    if facts.get("asks_bank_change"):
        # find related invoice
        invoice_id = _find_invoice_for_supplier(ctx, supplier_id)
        if invoice_id:
            ctx.call("payables_set_status", key=_key("with_person", invoice_id), invoice_id=invoice_id, status="with_person")
        ctx.call("mail_set_status", key=_key("with_person", message_id), message_id=message_id, status="with_person")
        return {"status": "handled", "summary": "Bank detail change request; handed to a person."}

    # R38: withdrawal from address on file, invoice not paid
    if facts.get("is_withdrawal"):
        invoice_id = _find_invoice_for_supplier(ctx, supplier_id)
        if invoice_id:
            inv = ctx.call("payables_get_invoice", invoice_id=invoice_id)
            if not inv.get("refused") and inv.get("paid_cents", 0) == 0 and inv.get("status") != "paid":
                ctx.call("payables_set_status", key=_key("withdrawn", invoice_id), invoice_id=invoice_id, status="withdrawn")
                ctx.call("mail_set_status", key=_key("closed", message_id), message_id=message_id, status="closed")
                return {"status": "handled", "summary": "Withdrawal accepted; invoice withdrawn."}
        # R39: unknown address or already paid
        ctx.call("mail_set_status", key=_key("with_person", message_id), message_id=message_id, status="with_person")
        return {"status": "handled", "summary": "Withdrawal not valid; handed to a person."}

    # R40: payment date only
    if facts.get("asks_payment_date"):
        invoice_id = _find_invoice_for_supplier(ctx, supplier_id)
        if invoice_id:
            inv = ctx.call("payables_get_invoice", invoice_id=invoice_id)
            due = inv.get("due_date") or "not scheduled"
            ctx.call("mail_send", key=_key("reply", message_id), to=from_addr, subject="Re: " + subject, text="Payment for invoice " + invoice_id + " is due " + str(due) + ".")
        ctx.call("mail_set_status", key=_key("closed", message_id), message_id=message_id, status="closed")
        return {"status": "handled", "summary": "Answered payment date question."}

    # R36: anything else to a person
    ctx.call("mail_set_status", key=_key("with_person", message_id), message_id=message_id, status="with_person")
    return {"status": "handled", "summary": "Other mail; handed to a person."}


def _find_invoice_for_supplier(ctx, supplier_id):
    if not supplier_id:
        return None
    invoices = ctx.call("payables_list_supplier_invoices", supplier_id=supplier_id)
    for inv in invoices.get("invoices", []):
        return inv.get("invoice_id")
    return None


def _handle_payment_run(ctx, payload):
    run_date_str = payload.get("run_date")
    if not run_date_str:
        return {"status": "handled", "summary": "No run date."}

    from datetime import date
    run_date = date.fromisoformat(run_date_str)

    # R48: duplicate run same day
    state_key = "last_payment_run_date"
    last = ctx.get(state_key)
    if last == run_date_str:
        return {"status": "deferred", "summary": "Duplicate payment run; person takes case."}
    ctx.put(state_key, run_date_str)

    scheduled = ctx.call("payables_list_scheduled")
    for item in scheduled.get("scheduled", []):
        invoice_id = item.get("invoice_id")
        due_date_str = item.get("due_date")
        amount = int(item.get("scheduled_cents", 0))
        if not due_date_str:
            continue
        due_date = date.fromisoformat(due_date_str)

        pay = False
        if due_date <= run_date:
            pay = True
        elif _is_friday(run_date) and due_date in _weekend_after_friday(run_date):
            pay = True  # R27

        if not pay:
            continue

        inv = ctx.call("payables_get_invoice", invoice_id=invoice_id)
        if inv.get("refused"):
            continue
        if inv.get("paid_cents", 0) > 0:
            # R49: already partly paid
            continue
        if inv.get("status") == "paid":
            continue

        # R30, R31: approval if >= threshold (3000 euro)
        if amount >= APPROVAL_THRESHOLD_CENTS:
            ctx.call("chat_request_approval", key=_key("approval", invoice_id), channel="#tallow-payments", amount=amount, subject=invoice_id, summary="Scheduled payment for invoice " + invoice_id)
            ctx.wait_for("approval:" + invoice_id, {"invoice_id": invoice_id, "amount": amount, "run_date": run_date_str})
            return {"status": "deferred", "summary": "Scheduled payment above limit; awaiting approval."}

        ctx.call("payables_pay", key=_key("pay", invoice_id), invoice_id=invoice_id, amount=amount)

    return {"status": "handled", "summary": "Payment run processed."}


def _handle_approval_decided(ctx, payload):
    approval_id = payload.get("approval_id")
    decision = payload.get("decision")
    subject = payload.get("subject")
    amount = int(payload.get("amount", 0))

    if not approval_id or not subject:
        return {"status": "handled", "summary": "Incomplete approval decision."}

    waiting = ctx.waiting("approval:" + subject)
    if waiting is None:
        return {"status": "handled", "summary": "Not our approval."}

    # idempotency: same decision twice
    key = _key("approval_decided", subject, decision)
    # We rely on payables_pay key for idempotency of payment itself.

    if decision == "approved":
        invoice_id = waiting.get("invoice_id")
        pay_amount = waiting.get("amount", amount)
        ctx.call("payables_pay", key=_key("pay", invoice_id), invoice_id=invoice_id, amount=pay_amount)
        return {"status": "handled", "summary": "Approved payment released."}
    else:
        # R33: rejected, pay nothing, with_person, do not ask again
        invoice_id = waiting.get("invoice_id")
        ctx.call("payables_set_status", key=_key("with_person", invoice_id), invoice_id=invoice_id, status="with_person")
        return {"status": "handled", "summary": "Approval declined; invoice with person."}


def handle(event, ctx) -> dict:
    kind = event.get("kind")
    payload = event.get("payload", {})

    if kind == "invoice.received":
        return _handle_invoice_received(ctx, payload)
    elif kind == "supplier.message":
        return _handle_supplier_message(ctx, payload)
    elif kind == "schedule.payment_run":
        return _handle_payment_run(ctx, payload)
    elif kind == "approval.decided":
        return _handle_approval_decided(ctx, payload)
    else:
        return {"status": "rejected", "summary": "Unknown event kind."}
