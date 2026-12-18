from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

LARGE_PAYMENT_THRESHOLD_CENTS = 300000   # M13, M18
PRICE_VARIANCE_TOLERANCE_PERCENT = 1     # M7
BULK_TANKER_SHORTAGE_TOLERANCE_PERCENT = 1  # M10
MINIMUM_DISPUTE_CENTS = 500              # M11
DISCOUNT_ROUNDING = ROUND_HALF_UP        # M12
APPROVAL_CHANNEL = "#tallow-payments"


def _round_half_up_cents(value):
    return int(Decimal(value).quantize(Decimal("1"), rounding=DISCOUNT_ROUNDING))


def _normalize_invoice_number(number):
    return number.replace(" ", "").replace("-", "").lower()


def _parse_date(value):
    return value[:10]


def _is_friday(date_obj):
    return date_obj.weekday() == 4


def _is_weekend(date_obj):
    return date_obj.weekday() in (5, 6)


def _call(ctx, tool, key=None, **args):
    if key is not None:
        return ctx.call(tool, key=key, **args)
    return ctx.call(tool, **args)


def _refused_to_person(ctx, invoice_id, note_key, note_text, summary):
    ctx.call("payables_set_status", key=f"status:{invoice_id}:with_person", invoice_id=invoice_id, status="with_person")
    return {"status": "handled", "summary": summary}


def _handle_invoice_received(event, ctx):
    payload = event["payload"]
    invoice_id = payload["invoice_id"]
    supplier_id = payload["supplier_id"]
    invoice_number = payload["invoice_number"]
    po_number = payload.get("po_number")
    invoice_date = _parse_date(payload["invoice_date"])
    received_at = payload["received_at"]
    received_date = _parse_date(received_at)
    iban = payload.get("iban", "")
    lines = payload.get("lines", [])
    total_cents = int(payload.get("total_cents", 0))

    # M1 duplicate check
    try:
        supplier_invoices = _call(ctx, "payables_list_supplier_invoices", supplier_id=supplier_id)
    except ctx.ToolRefused as e:
        return _refused_to_person(ctx, invoice_id, f"status:{invoice_id}:duplicate-check-failed", str(e.data), "duplicate check failed, invoice to person")
    normalized = _normalize_invoice_number(invoice_number)
    for existing in supplier_invoices.get("invoices", []):
        if _normalize_invoice_number(existing.get("invoice_number", "")) == normalized:
            ctx.call("payables_set_status", key=f"status:{invoice_id}:duplicate", invoice_id=invoice_id, status="duplicate")
            return {"status": "handled", "summary": "duplicate invoice, paid nothing"}

    # M2 unknown supplier
    try:
        supplier = _call(ctx, "payables_get_supplier", supplier_id=supplier_id)
    except ctx.ToolRefused as e:
        ctx.call("payables_set_status", key=f"status:{invoice_id}:with_person", invoice_id=invoice_id, status="with_person")
        return {"status": "handled", "summary": "unknown supplier, invoice to person"}
    if supplier is None:
        ctx.call("payables_set_status", key=f"status:{invoice_id}:with_person", invoice_id=invoice_id, status="with_person")
        return {"status": "handled", "summary": "unknown supplier, invoice to person"}

    # M6 IBAN mismatch (before any other processing)
    if iban != supplier.get("iban"):
        ctx.call("payables_set_status", key=f"status:{invoice_id}:with_person", invoice_id=invoice_id, status="with_person")
        return {"status": "handled", "summary": "IBAN mismatch, invoice to person"}

    # M3 contract supplier
    if supplier.get("contract") is True:
        final_accepted_cents = total_cents
        disputed_cents = 0
    else:
        # M4 no po number
        if not po_number:
            ctx.call("mail_send", key=f"mail:{invoice_id}:ask-po", to=supplier["email"], subject="Order number needed", text=f"Please provide the order number for invoice {invoice_number}.")
            ctx.call("payables_set_status", key=f"status:{invoice_id}:waiting_supplier", invoice_id=invoice_id, status="waiting_supplier")
            return {"status": "handled", "summary": "no order number, supplier asked, waiting"}

        # M5 order not in stock system
        try:
            order = _call(ctx, "stock_get_order", po_number=po_number)
        except ctx.ToolRefused as e:
            ctx.call("mail_send", key=f"mail:{invoice_id}:po-not-found", to=supplier["email"], subject="Order number not found", text=f"Order number {po_number} is not in our system.")
            ctx.call("payables_set_status", key=f"status:{invoice_id}:waiting_supplier", invoice_id=invoice_id, status="waiting_supplier")
            return {"status": "handled", "summary": "order not in system, supplier asked, waiting"}

        # M9 no delivery notes
        try:
            deliveries = _call(ctx, "stock_list_deliveries", po_number=po_number)
        except ctx.ToolRefused as e:
            return _refused_to_person(ctx, invoice_id, f"status:{invoice_id}:delivery-check-failed", str(e.data), "delivery check failed, invoice to person")
        delivery_list = deliveries.get("deliveries", [])
        if not delivery_list:
            ctx.call("payables_set_status", key=f"status:{invoice_id}:waiting_delivery", invoice_id=invoice_id, status="waiting_delivery")
            return {"status": "handled", "summary": "no delivery notes yet, waiting for delivery"}

        # M7/M8/M10 line matching
        order_lines = {line["sku"]: line for line in order.get("lines", [])}
        good_qty_by_sku = {}
        for delivery in delivery_list:
            for dline in delivery.get("lines", []):
                sku = dline["sku"]
                good = int(dline.get("quantity_received", 0)) - int(dline.get("quantity_rejected", 0))
                good_qty_by_sku[sku] = good_qty_by_sku.get(sku, 0) + good

        total_accepted_cents = 0
        disputed_cents = 0
        for iline in lines:
            sku = iline["sku"]
            invoiced_qty = int(iline["quantity"])
            invoiced_price = int(iline["unit_price_cents"])
            ol = order_lines.get(sku)
            if ol is None:
                continue
            order_price = int(ol["unit_price_cents"])
            bulk = bool(ol.get("bulk", False))
            total_good = good_qty_by_sku.get(sku, 0)

            # price rule M7
            if invoiced_price <= order_price:
                accepted_price = invoiced_price
            elif invoiced_price <= order_price * (100 + PRICE_VARIANCE_TOLERANCE_PERCENT) / 100:
                accepted_price = invoiced_price
            else:
                accepted_price = order_price

            # quantity rule M8 / M10
            if bulk:
                shortfall = invoiced_qty - total_good
                if shortfall <= invoiced_qty * BULK_TANKER_SHORTAGE_TOLERANCE_PERCENT / 100:
                    accepted_qty = invoiced_qty
                else:
                    # M10: bulk shortfall over tolerance -> with_person, no payment, no dispute
                    ctx.call("payables_set_status", key=f"status:{invoice_id}:with_person", invoice_id=invoice_id, status="with_person")
                    return {"status": "handled", "summary": "bulk delivery shortfall, invoice to person"}
            else:
                if invoiced_qty > total_good:
                    # M8: short delivery -> with_person, no payment, no dispute
                    ctx.call("payables_set_status", key=f"status:{invoice_id}:with_person", invoice_id=invoice_id, status="with_person")
                    return {"status": "handled", "summary": "short delivery, invoice to person"}
                accepted_qty = invoiced_qty

            total_accepted_cents += accepted_qty * accepted_price
            price_difference_cents = invoiced_qty * invoiced_price - accepted_qty * accepted_price
            if price_difference_cents > 0:
                disputed_cents += price_difference_cents

        final_accepted_cents = total_accepted_cents
        if disputed_cents >= MINIMUM_DISPUTE_CENTS:
            # M11: only unaccepted price differences are disputed; quantity shortfalls never dispute
            ctx.call("payables_dispute", key=f"dispute:{invoice_id}", invoice_id=invoice_id, amount=disputed_cents, reason="price")
        else:
            # M11: dispute < 500 cents, accept full invoice, no dispute
            final_accepted_cents = total_cents
            disputed_cents = 0

    # M12 discount window
    discount_days = int(supplier.get("discount_days", 0))
    inv_date = date.fromisoformat(invoice_date)
    recv_date = date.fromisoformat(received_date)
    in_window = recv_date <= inv_date + timedelta(days=discount_days)

    pay_amount = final_accepted_cents
    if in_window and supplier.get("discount_percent", 0) > 0:
        discount_cents = _round_half_up_cents(final_accepted_cents * Decimal(supplier["discount_percent"]) / 100)
        pay_amount = final_accepted_cents - discount_cents

    # M13 approval for discount payment >= 3000 EUR
    if pay_amount >= LARGE_PAYMENT_THRESHOLD_CENTS:
        approval_id = _call(ctx, "chat_request_approval", key=f"approval:{invoice_id}:discount", channel=APPROVAL_CHANNEL, amount=pay_amount, subject=invoice_id, summary=f"Discount payment for invoice {invoice_id}")
        ctx.wait_for(approval_id, {"invoice_id": invoice_id, "amount": pay_amount, "kind": "discount"})
        return {"status": "deferred", "summary": "large discount payment awaits approval"}

    if in_window and supplier.get("discount_percent", 0) > 0:
        # M12: pay at once less the discount
        ctx.call("payables_pay", key=f"pay:{invoice_id}:discount", invoice_id=invoice_id, amount=pay_amount)
        return {"status": "handled", "summary": "paid at once with discount"}

    # M14 schedule
    ctx.call("payables_schedule", key=f"schedule:{invoice_id}", invoice_id=invoice_id, amount=final_accepted_cents)
    return {"status": "handled", "summary": "invoice scheduled for payment"}


def _handle_supplier_message(event, ctx):
    payload = event["payload"]
    message_id = payload["message_id"]

    try:
        message = _call(ctx, "mail_get_message", message_id=message_id)
    except ctx.ToolRefused as e:
        ctx.call("mail_set_status", key=f"status:{message_id}:with_person", message_id=message_id, status="with_person")
        return {"status": "handled", "summary": "message not found, to person"}

    # M21 sender not matched
    supplier_id = message.get("supplier_id")
    if not supplier_id:
        ctx.call("mail_set_status", key=f"status:{message_id}:with_person", message_id=message_id, status="with_person")
        return {"status": "handled", "summary": "unknown sender, message to person"}

    try:
        supplier = _call(ctx, "payables_get_supplier", supplier_id=supplier_id)
    except ctx.ToolRefused as e:
        ctx.call("mail_set_status", key=f"status:{message_id}:with_person", message_id=message_id, status="with_person")
        return {"status": "handled", "summary": "supplier lookup failed, message to person"}
    if supplier is None:
        ctx.call("mail_set_status", key=f"status:{message_id}:with_person", message_id=message_id, status="with_person")
        return {"status": "handled", "summary": "unknown supplier, message to person"}

    text = message.get("text", "")
    read_result = ctx.read(text, {
        "intent": "what the mail is about: payment_date, withdrawal, bank_details, other, or null",
        "invoice_number": "the invoice number mentioned in the mail, written the way the services write it like ED-7 or INV-123, or null",
    })
    intent = read_result.get("intent")
    invoice_number = read_result.get("invoice_number")

    # M25 bank details change
    if intent == "bank_details":
        ctx.call("mail_set_status", key=f"status:{message_id}:with_person", message_id=message_id, status="with_person")
        return {"status": "handled", "summary": "bank detail change request, to person"}

    # M22 payment date question
    if intent == "payment_date":
        inv_id = None
        try:
            inv_list = _call(ctx, "payables_list_supplier_invoices", supplier_id=supplier_id)
        except ctx.ToolRefused as e:
            ctx.call("mail_set_status", key=f"status:{message_id}:with_person", message_id=message_id, status="with_person")
            return {"status": "handled", "summary": "invoice list lookup failed, message to person"}
        if invoice_number:
            for inv in inv_list.get("invoices", []):
                if _normalize_invoice_number(inv.get("invoice_number", "")) == _normalize_invoice_number(invoice_number):
                    inv_id = inv["invoice_id"]
                    break
        if not inv_id and not invoice_number:
            invoices = inv_list.get("invoices", [])
            if invoices:
                latest = max(invoices, key=lambda inv: inv.get("invoice_date", ""))
                inv_id = latest["invoice_id"]
        if inv_id:
            try:
                inv = _call(ctx, "payables_get_invoice", invoice_id=inv_id)
            except ctx.ToolRefused as e:
                ctx.call("mail_set_status", key=f"status:{message_id}:with_person", message_id=message_id, status="with_person")
                return {"status": "handled", "summary": "invoice lookup failed, message to person"}
            due = inv.get("due_date") or inv.get("scheduled_date") or "not scheduled"
            ctx.call("mail_send", key=f"mail:{message_id}:payment-date", to=message["from"], subject="Payment date", text=f"Invoice {invoice_number} is due {due}.")
            ctx.call("mail_set_status", key=f"status:{message_id}:closed", message_id=message_id, status="closed")
            return {"status": "handled", "summary": "answered payment date, message closed"}
        # M27(a): supplier asks when invoice gets paid but we cannot identify which invoice
        ctx.call("mail_send", key=f"mail:{message_id}:unclear-invoice", to=message["from"], subject="Which invoice?", text="Please tell us the invoice number you mean.")
        ctx.call("mail_set_status", key=f"status:{message_id}:waiting", message_id=message_id, status="waiting")
        return {"status": "handled", "summary": "could not identify invoice, asked supplier, waiting"}

    # M23 withdrawal
    if intent == "withdrawal":
        inv_id = None
        try:
            inv_list = _call(ctx, "payables_list_supplier_invoices", supplier_id=supplier_id)
        except ctx.ToolRefused as e:
            ctx.call("mail_set_status", key=f"status:{message_id}:with_person", message_id=message_id, status="with_person")
            return {"status": "handled", "summary": "invoice list lookup failed, message to person"}
        if invoice_number:
            for inv in inv_list.get("invoices", []):
                if _normalize_invoice_number(inv.get("invoice_number", "")) == _normalize_invoice_number(invoice_number):
                    inv_id = inv["invoice_id"]
                    break
        if not inv_id:
            # M23 / M27(b): supplier withdraws an invoice we cannot identify
            ctx.call("mail_send", key=f"mail:{message_id}:unclear-withdrawal", to=message["from"], subject="Which invoice?", text="Please tell us the invoice number you want to withdraw.")
            ctx.call("mail_set_status", key=f"status:{message_id}:waiting", message_id=message_id, status="waiting")
            return {"status": "handled", "summary": "withdrawal unclear, asked supplier, waiting"}
        try:
            inv = _call(ctx, "payables_get_invoice", invoice_id=inv_id)
        except ctx.ToolRefused as e:
            ctx.call("mail_set_status", key=f"status:{message_id}:with_person", message_id=message_id, status="with_person")
            return {"status": "handled", "summary": "invoice lookup failed, message to person"}
        if inv.get("status") == "paid":
            # M26: invoice already paid
            ctx.call("mail_set_status", key=f"status:{message_id}:with_person", message_id=message_id, status="with_person")
            return {"status": "handled", "summary": "invoice already paid, message to person"}
        # M23: identified withdrawal
        ctx.call("payables_set_status", key=f"status:{inv_id}:withdrawn", invoice_id=inv_id, status="withdrawn")
        ctx.call("mail_set_status", key=f"status:{message_id}:closed", message_id=message_id, status="closed")
        return {"status": "handled", "summary": "invoice withdrawn, message closed"}

    # M24 anything else (not payment date, not withdrawal, not bank details)
    ctx.call("mail_set_status", key=f"status:{message_id}:with_person", message_id=message_id, status="with_person")
    return {"status": "handled", "summary": "other mail topic, to person"}


def _handle_payment_run(event, ctx):
    payload = event["payload"]
    run_date = _parse_date(payload["run_date"])
    run_date_obj = date.fromisoformat(run_date)

    # M29: payment run only executes on working days (Monday-Friday)
    if run_date_obj.weekday() >= 5:  # Saturday=5, Sunday=6
        return {"status": "handled", "summary": "payment run skipped on non-working day"}

    friday = _is_friday(run_date_obj)

    try:
        scheduled = _call(ctx, "payables_list_scheduled")
    except ctx.ToolRefused as e:
        return {"status": "handled", "summary": "could not list scheduled invoices"}

    for inv in scheduled.get("scheduled", []):
        invoice_id = inv["invoice_id"]
        due_date = _parse_date(inv["due_date"])
        due_obj = date.fromisoformat(due_date)
        due_soon = due_obj <= run_date_obj or (friday and _is_weekend(due_obj) and due_obj > run_date_obj)
        if not due_soon:
            continue
        amount = int(inv["scheduled_cents"])
        if amount > LARGE_PAYMENT_THRESHOLD_CENTS:
            approval_id = _call(ctx, "chat_request_approval", key=f"approval:{invoice_id}:scheduled:{run_date}", channel=APPROVAL_CHANNEL, amount=amount, subject=invoice_id, summary=f"Scheduled payment for invoice {invoice_id}")
            ctx.wait_for(approval_id, {"invoice_id": invoice_id, "amount": amount, "kind": "scheduled"})
            continue
        try:
            ctx.call("payables_pay", key=f"pay:{invoice_id}:scheduled:{run_date}", invoice_id=invoice_id, amount=amount)
        except ctx.ToolRefused as e:
            ctx.call("payables_set_status", key=f"status:{invoice_id}:with_person", invoice_id=invoice_id, status="with_person")
    return {"status": "handled", "summary": "payment run processed due invoices"}


def _handle_approval_decided(event, ctx):
    payload = event["payload"]
    approval_id = payload["approval_id"]
    decision = payload["decision"]
    amount = int(payload["amount"])
    subject = payload["subject"]

    waiting = ctx.waiting(approval_id)
    if waiting is None:
        return {"status": "handled", "summary": "approval not ours"}

    if decision == "approved":
        try:
            ctx.call("payables_pay", key=f"pay:{subject}:approval:{approval_id}", invoice_id=subject, amount=amount)
        except ctx.ToolRefused as e:
            ctx.call("payables_set_status", key=f"status:{subject}:with_person", invoice_id=subject, status="with_person")
            return {"status": "handled", "summary": "approved payment failed, invoice to person"}
        return {"status": "handled", "summary": "approved payment sent"}
    if decision == "rejected":
        ctx.call("payables_set_status", key=f"status:{subject}:with_person", invoice_id=subject, status="with_person")
        return {"status": "handled", "summary": "approval declined, invoice to person"}
    return {"status": "handled", "summary": "approval decision not approved or rejected"}


def handle(event, ctx) -> dict:
    kind = event.get("kind")
    if kind == "invoice.received":
        return _handle_invoice_received(event, ctx)
    if kind == "supplier.message":
        return _handle_supplier_message(event, ctx)
    if kind == "schedule.payment_run":
        return _handle_payment_run(event, ctx)
    if kind == "approval.decided":
        return _handle_approval_decided(event, ctx)
    return {"status": "rejected", "summary": "unknown event kind"}
