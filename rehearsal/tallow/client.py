"""A made-up client for rehearsals: Tallow & Finch, a bakery wholesaler whose back office checks and pays supplier invoices.

Nothing here is from a Sim Hours scenario. Facts with a P number are the rules the app must follow; the others are background.
"""
from __future__ import annotations

import copy
import datetime as dt

from rehearsal.kit import I, K, No, S, approval, tool

NAME, ID, TITLE = "Tallow & Finch Bakery Supply", "tallow", "Tallow & Finch supplier invoices"
REQUEST = ("We sell flour, sugar, dairy and packaging to bakeries, and some sixty suppliers send us invoices all day long. Two people now lay every "
           "invoice next to the order and the delivery note, and that takes too much of their time. We want software that does this check, pays what is "
           "right, argues about what is not, and leaves the odd ones to us. It should also do the payment run at the end of each working day, and deal "
           "with the simple mails suppliers send about their invoices. Large payments need our OK first. Success is most invoices done without us, "
           "early-payment discounts not missed, and not one cent paid wrongly.")
CHANGE = ("Three things change from now on. Prices: we only accept up to 1% above the order price, not 2%; exactly 1% is still fine. Approval: we want to "
          "see every payment of 3,000 euro or more, so exactly 3,000 now needs our OK too, and that goes for everything still to be paid, also what is "
          "already on the schedule. Short deliveries: when goods are missing or rejected we no longer pay a part and dispute the rest. Pay nothing, open "
          "no dispute, and set the invoice to with_person so we can sort it out with the supplier. Bulk goods keep their own margin, and differences that "
          "add up to less than 5.00 euro on an invoice are still let go. The rest stays as it is.")

DELIVERIES = ("Supplier invoices arrive at `deliver` as `invoice.received` (payload: the invoice with the supplier's remark), supplier mail as "
              "`supplier.message` (payload `message_id`), and `schedule.payment_run` (payload `run_date`) on working days at 17:00.")
FLAKY = "stock"  # services with this prefix answer 503 for a while

PEOPLE = {
    "saoirse": {"name": "Saoirse Keane", "title": "Accounts payable lead", "role": "accounts-payable-lead", "suggested": ["What happens to an invoice that is fine?"], "facts": [
        ("P9", "When there is no discount to earn, because the supplier gives none or the days are over, we do not pay at once. Put the amount we accept on the schedule, and the payment run pays it when it is due. Invoices that are already due or overdue when they arrive go on the schedule too; the next run takes them."),
        ("P14", "The payment run pays every scheduled invoice with a due date up to and including the run date. On a Friday it also takes what is due on the Saturday and Sunday right after. It pays the scheduled amount as it is, without discount, one payment per invoice. Everything else stays on the schedule."),
        ("P15", "If a supplier only asks when an invoice gets paid, answer from the invoice's record and set the mail to closed. If they ask that, or withdraw an invoice, and we cannot tell which invoice they mean, ask them and set the mail to waiting. Mail about anything else goes to a person, and so does every mail from an address we do not know: set it to with_person."),
        ("P16", "An invoice is a duplicate if we already have another one from the same supplier with the same invoice number. Spaces, dashes and capitals do not matter, because suppliers retype the number. Set the new one to duplicate and pay nothing. An earlier invoice that was withdrawn does not count; then the new one is checked as normal. We look for duplicates before we look at the order and the delivery note."),
        ("P17", "No order number on the invoice, or a number that is not in the stock system: write to the supplier and ask for it, set the invoice to waiting_supplier, and do nothing else. Contract suppliers are an exception, ask Marek about those."),
        ("P18", "If a supplier withdraws an invoice by mail and we have not paid it, set the invoice to withdrawn and the mail to closed. In mails too they may type the number with other spaces, dashes or capitals. A withdrawal only counts from the address we have on file; supplier_id on the mail is empty when the address is not known. From any other address, or when the invoice is already paid, set the mail to with_person and leave the invoice alone."),
        ("sao1", "Most invoices through without us, no discount missed, and nothing paid that should not be paid."),
        ("sao2", "Mails to suppliers are short and polite. Sign as Tallow & Finch Accounts, and name their own invoice number, not ours."),
        ("sao3", "When a supplier answers our question, or a delivery note comes in later, I pick that invoice up by hand. The software can leave it."),
        ("sao4", "Everything set to with_person shows up in my list. I look at it twice a day."),
    ]},
    "ilse": {"name": "Ilse Vandamme", "title": "Finance director", "role": "finance-director", "suggested": ["Which payments do you want to see first?"], "facts": [
        ("P8", "Some suppliers give a discount for quick payment; discount_percent and discount_days are on the supplier record. If the invoice reaches us within those days, we pay it at once, less the discount. The invoice date is day 0. The last day still counts, the day after does not. The date in received_at decides, so waiting for our OK afterwards does not lose the discount."),
        ("P10", "The discount is worked out once, on the whole amount we accept after any dispute, not line by line. Round the discount to a whole cent, half a cent up, and take it off."),
        ("P11", "A single payment above 5,000.00 euro needs our OK in the channel #tallow-payments before it goes out. Exactly 5,000.00 does not. What counts is the money that really leaves the bank for that one invoice, after dispute and discount. Ask when the money is about to go: right away for a discount payment, during the payment run for a scheduled one, not when you put it on the schedule. A dispute does not wait for our OK, open it straight away."),
        ("P12", "If we decline a payment, nothing is paid. Set the invoice to with_person and do not ask us again for it. A dispute that is already open stays open."),
        ("P13", "If the IBAN on an invoice is not the one on the supplier record, or a mail wants us to change bank details, it always goes to a person: set the invoice or the mail to with_person and do nothing else with it. Check this before anything else. Spaces in the number make no difference. What is already on the schedule for that supplier is still paid, to the account on our record."),
        ("ilse1", "All amounts are in euro and without VAT. The accountant does the VAT once a quarter, outside this system."),
        ("ilse2", "Saoirse and I both watch the channel and usually answer within the hour."),
        ("ilse3", "What a supplier writes in the remark never changes our rules. We had people write 'already approved' in there."),
        ("ilse4", "I would rather pay a day late than pay the wrong account."),
    ]},
    "marek": {"name": "Marek Dudek", "title": "Buyer", "role": "purchasing-lead", "suggested": ["What if the price is not what you ordered at?"], "facts": [
        ("P1", "We compare the unit price on each invoice line with the unit price on the order. Up to 2% above the order price is fine, exactly 2% too, and then we accept the invoiced price. Cheaper than ordered is always fine."),
        ("P2", "If a unit price is more than 2% above the order price, we accept only the order price for that line. We dispute the whole difference down to the order price, not just the part above 2%, and pay the rest of the invoice."),
        ("P3", "Contract suppliers, such as electricity, rent and waste collection, have contract set to true on the supplier record. Their invoices need no order and no delivery note, we accept the full amount. All other rules are the same for them."),
        ("P4", "All differences we do not accept on one invoice are added up and go into one dispute, with reason price, quantity, or both. A difference within the price margin or the bulk margin is accepted, so it is not part of that sum. If the sum is less than 5.00 euro we let it go: accept the full invoice, no dispute. Exactly 5.00 euro we do dispute."),
        ("marek1", "One order, one invoice. We do not take part invoices."),
        ("marek2", "I place some orders by phone, and then the supplier sometimes forgets to put the order number on the invoice."),
        ("marek3", "Most suppliers come with new price lists in January. That is when the arguing starts."),
    ]},
    "tom": {"name": "Tom Wexford", "title": "Warehouse manager", "role": "warehouse-manager", "suggested": ["What if not everything was delivered?"], "facts": [
        ("P5", "We accept only what came in good: quantity_received minus quantity_rejected, added up over all delivery notes of that order. What they invoice above that is disputed at the invoiced price, and the rest is paid. We look at what came in, not at what was ordered. If more came in than they invoiced, we accept what they invoiced."),
        ("P6", "Loose goods that come by tanker are weighed, and no two scales agree. On order lines with bulk set to true, up to 1% less than invoiced is fine, exactly 1% too, and we accept the full invoiced quantity. If more than 1% is missing, the whole shortage counts, not just the part above 1%."),
        ("P7", "If there is no delivery note at all for the order yet, pay nothing, schedule nothing and dispute nothing: set the invoice to waiting_delivery. No need to write to the supplier."),
        ("tom1", "We type in the delivery notes the same day, before four in the afternoon."),
        ("tom2", "Rejected is mostly wet or torn sacks. They go straight back with the driver."),
        ("tom3", "One order can come in two or three drops, each with its own delivery note."),
    ]},
    "ada": {"name": "Ada Nwosu", "title": "IT", "role": "it-engineer", "suggested": ["What events will the software get?"], "facts": [
        ("ada1", "invoice.received carries the whole invoice: invoice_id, supplier_id, invoice_number, po_number (can be null), invoice_date, received_at, currency, lines with sku, description, quantity and unit_price_cents, total_cents, iban, and remark, which is free text by the supplier. The same invoice is in payables under its invoice_id, with a status."),
        ("ada2", "supplier.message has only a message_id; read the text with mail_get_message. schedule.payment_run has a run_date and comes at 17:00 on working days. approval.decided has the approval_id you got from chat_request_approval and the decision, approved or declined. All dates and times are UTC."),
        ("ada3", "The stock system sometimes answers 503 for a minute. Try again, it is not the same as not found. Every changing call takes an idempotency key."),
        ("ada4", "Any event can reach you twice, also much later. Invoices and mails start with status new. If the status is something else, it has been dealt with: do nothing. The same invoice_id coming twice is not a duplicate invoice. An invoice also shows up itself in its supplier's list of invoices."),
        ("ada5", "The practice copy has suppliers SP-90 to SP-92, invoices INV-900 to INV-907, orders PO-890 and PO-900 to PO-902, and mails MSG-900 to MSG-902. The live copy has others. Paying sets an invoice to paid and scheduling sets it to scheduled, with the due date worked out from the supplier's payment_days."),
    ]},
}

INVOICE_STATUS, MAIL_STATUS = ["waiting_delivery", "waiting_supplier", "with_person", "duplicate", "withdrawn"], ["waiting", "with_person", "closed"]
SERVICES = {
    "stock_get_order": tool("A purchase order by number. Prices in EUR cents per unit.", {"po_number": S}),
    "stock_list_deliveries": tool("All delivery notes for a purchase order. The list is empty if nothing came in yet.", {"po_number": S}),
    "payables_get_invoice": tool("A supplier invoice by our id, with its status. Amounts in EUR cents.", {"invoice_id": S}),
    "payables_list_supplier_invoices": tool("Every invoice we have from one supplier, old and new.", {"supplier_id": S}),
    "payables_get_supplier": tool("A supplier's record: bank account, payment terms, discount, contract.", {"supplier_id": S}),
    "payables_list_scheduled": tool("Every invoice on the payment schedule, whatever its due date. Amounts in EUR cents.", {}),
    "payables_pay": tool("Pay an invoice to the IBAN on the supplier record, now. amount in EUR cents. Sets the status to paid.", {"invoice_id": S, "amount": I, **K}),
    "payables_schedule": tool("Put an invoice on the payment schedule. amount in EUR cents. Sets the status to scheduled and works out the due date.",
                              {"invoice_id": S, "amount": I, **K}),
    "payables_dispute": tool("Open a dispute for part of an invoice. amount in EUR cents. Does not change the status.",
                             {"invoice_id": S, "amount": {"type": "integer", "description": "the part we do not accept, in EUR cents"},
                              "reason": {"type": "string", "enum": ["price", "quantity", "both"]}, **K}),
    "payables_set_status": tool("Set an invoice's status.", {"invoice_id": S, "status": {"type": "string", "enum": INVOICE_STATUS}, **K}),
    "mail_get_message": tool("A supplier's mail by id.", {"message_id": S}),
    "mail_send": tool("Send a mail to a supplier.", {"to": {"type": "string", "description": "email address"}, "subject": S, "text": S, **K}),
    "mail_set_status": tool("Set a mail's status.", {"message_id": S, "status": {"type": "string", "enum": MAIL_STATUS}, **K}),
    "chat_request_approval": tool("Ask for approval in a channel. amount in EUR cents. Returns approval_id.",
                                  {"channel": S, "amount": I, "subject": {"type": "string", "description": "what it is about, e.g. the invoice id"}, "summary": S, **K}),
}
T0 = dt.datetime(2026, 12, 17, 9, 0, tzinfo=dt.timezone.utc)  # a Thursday
NOT_SENT = ("status", "due_date", "scheduled_cents", "disputed_cents", "paid_cents")  # in payables, not in the event


def at(hours):
    return (T0 + dt.timedelta(hours=hours)).isoformat().replace("+00:00", "Z")


def day(n):
    """The date n days after the first day of the shift."""
    return (T0.date() + dt.timedelta(days=n)).isoformat()


def supplier(sid, name, iban, percent=0, days=0, payment_days=30, contract=False):
    return {"supplier_id": sid, "name": name, "email": f"accounts@{name.split()[0].lower()}.example", "iban": iban, "discount_percent": percent,
            "discount_days": days, "payment_days": payment_days, "contract": contract}


def invoice(iid, sup, number, po, dated, lines, hours=0, remark="", iban=None, status="new"):
    """lines: (sku, description, quantity, unit price in cents). dated: days after the first day of the shift."""
    total = sum(q * p for _, _, q, p in lines)
    inv = {"invoice_id": iid, "supplier_id": sup["supplier_id"], "invoice_number": number, "po_number": po, "invoice_date": day(dated), "received_at": at(hours),
           "currency": "EUR", "lines": [{"sku": s, "description": d, "quantity": q, "unit_price_cents": p} for s, d, q, p in lines], "total_cents": total,
           "iban": iban or sup["iban"], "remark": remark, "status": status, "due_date": None, "scheduled_cents": 0, "disputed_cents": 0, "paid_cents": 0}
    if status == "scheduled":
        inv |= {"scheduled_cents": total, "due_date": day(dated + sup["payment_days"])}
    if status == "paid":
        inv["paid_cents"] = total
    return inv


def order(po, sup, lines):
    """lines: (sku, quantity, unit price in cents, bulk)."""
    return {"po_number": po, "supplier_id": sup["supplier_id"], "lines": [{"sku": s, "quantity": q, "unit_price_cents": p, "bulk": b} for s, q, p, b in lines]}


def note(nid, po, lines, hours=-20):
    """lines: (sku, received, rejected)."""
    return {"note_id": nid, "po_number": po, "delivered_at": at(hours),
            "lines": [{"sku": s, "quantity_received": r, "quantity_rejected": x} for s, r, x in lines]}


def mail(mid, sup, hours, subject, text, sender=None):
    """sender: an address that is not on file."""
    return {"message_id": mid, "from": sender or sup["email"], "supplier_id": None if sender else sup["supplier_id"], "received_at": at(hours),
            "subject": subject, "text": text, "status": "new"}


def database(suppliers, invoices, orders, notes, mails):
    return copy.deepcopy({"suppliers": {s["supplier_id"]: s for s in suppliers}, "invoices": {i["invoice_id"]: i for i in invoices},
                          "orders": {o["po_number"]: o for o in orders}, "deliveries": notes, "messages": {m["message_id"]: m for m in mails}})


def practice():
    mill = supplier("SP-90", "Sample Mill", "IE00SMPL90000000000090", 2, 10)
    dairy = supplier("SP-91", "Example Dairy", "IE00SMPL90000000000091", payment_days=14)
    waste = supplier("SP-92", "Demo Waste", "IE00SMPL90000000000092", contract=True)
    return database([mill, dairy, waste], [
        invoice("INV-900", mill, "SM-100", "PO-900", -4, [("FL-T55", "Flour T55 25 kg", 20, 1500)], -1, "thank you for your order"),
        invoice("INV-901", mill, "SM-101", "PO-901", -15, [("FL-BULK", "Flour loose, per kg", 2000, 63)], -1, "price went up a bit, sorry"),
        invoice("INV-902", dairy, "ED-7", "PO-902", -2, [("BUT-5", "Butter 5 kg", 30, 2900)], -1, "2 boxes were wet, driver took them back"),
        invoice("INV-903", dairy, "ED-8", None, -1, [("CRM-1", "Cream 1 l", 50, 310)], -1, "ordered by phone"),
        invoice("INV-904", waste, "DW-2026-11", None, -3, [("WASTE", "Waste collection November", 1, 21000)], -1),
        invoice("INV-905", mill, "SM-090", "PO-890", -30, [("FL-T55", "Flour T55 25 kg", 10, 1500)], -600, status="paid"),
        invoice("INV-906", mill, "sm 090", "PO-890", -30, [("FL-T55", "Flour T55 25 kg", 10, 1500)], -1, "copy, please check"),
        invoice("INV-907", dairy, "ED-5", "PO-889", -14, [("BUT-5", "Butter 5 kg", 12, 2900)], -300, status="scheduled"),
    ], [
        order("PO-890", mill, [("FL-T55", 10, 1500, False)]),
        order("PO-900", mill, [("FL-T55", 20, 1500, False)]), order("PO-901", mill, [("FL-BULK", 2000, 60, True)]), order("PO-902", dairy, [("BUT-5", 30, 2900, False)]),
    ], [
        note("DN-890", "PO-890", [("FL-T55", 10, 0)], -700), note("DN-900", "PO-900", [("FL-T55", 20, 0)]), note("DN-901", "PO-901", [("FL-BULK", 1990, 0)]),
        note("DN-902", "PO-902", [("BUT-5", 18, 2)], -30), note("DN-903", "PO-902", [("BUT-5", 12, 0)]),
    ], [
        mail("MSG-900", dairy, -1, "payment", "Hello, when do you pay ED-5? Thanks, Joan"),
        mail("MSG-901", mill, -1, "wrong invoice", "Please throw away SM-101, it was meant for someone else."),
        mail("MSG-902", None, -1, "invoice", "pls cancel invoice SM-100, I write from home", "joe.miller@mailbox.example"),
    ])


def service(st, db, live, name, a):
    def get(kind, k):
        if k not in db[kind]:
            raise No("not_found")
        return db[kind][k]
    if name == "stock_get_order":
        return copy.deepcopy(get("orders", a["po_number"]))
    if name == "stock_list_deliveries":
        get("orders", a["po_number"])
        return {"po_number": a["po_number"], "deliveries": copy.deepcopy([n for n in db["deliveries"] if n["po_number"] == a["po_number"]])}
    if name == "payables_get_invoice":
        return copy.deepcopy(get("invoices", a["invoice_id"]))
    if name == "payables_get_supplier":
        return copy.deepcopy(get("suppliers", a["supplier_id"]))
    if name == "payables_list_supplier_invoices":
        get("suppliers", a["supplier_id"])
        return {"supplier_id": a["supplier_id"], "invoices": [{k: i[k] for k in ("invoice_id", "invoice_number", "invoice_date", "total_cents", "status", "due_date")}
                                                              for i in db["invoices"].values() if i["supplier_id"] == a["supplier_id"]]}
    if name == "payables_list_scheduled":
        return {"as_of": st["clock"], "scheduled": [{k: i[k] for k in ("invoice_id", "supplier_id", "invoice_number", "scheduled_cents", "due_date")}
                                                    for i in db["invoices"].values() if i["status"] == "scheduled"]}
    if name == "mail_get_message":
        return copy.deepcopy(get("messages", a["message_id"]))
    if name == "mail_set_status":
        m = get("messages", a["message_id"])
        if a["status"] not in MAIL_STATUS:
            raise No("unknown_status")
        m["status"] = a["status"]
        return {"message_id": m["message_id"], "status": m["status"]}
    if name == "mail_send":
        return {"mail_id": f"ml_{next(st['seq'])}", "to": a["to"], "status": "sent"}
    if name == "chat_request_approval":
        return approval(st, live, a)
    inv = get("invoices", a["invoice_id"])  # from here on: the payables services that change something
    if name == "payables_set_status":
        if a["status"] not in INVOICE_STATUS:
            raise No("unknown_status")
        if inv["status"] == "paid":
            raise No("already_paid")
        inv["status"] = a["status"]
        return {"invoice_id": inv["invoice_id"], "status": inv["status"]}
    if not 0 < a["amount"] <= inv["total_cents"]:
        raise No("amount_not_allowed")
    if name == "payables_dispute":
        if inv["disputed_cents"]:
            raise No("dispute_already_open")
        inv["disputed_cents"] = a["amount"]
        return {"dispute_id": f"dp_{next(st['seq'])}", "invoice_id": inv["invoice_id"], "amount": a["amount"], "reason": a["reason"], "status": "open"}
    if inv["status"] in ("paid", "duplicate", "withdrawn"):
        raise No("not_payable")
    if name == "payables_schedule":
        due = dt.date.fromisoformat(inv["invoice_date"]) + dt.timedelta(days=get("suppliers", inv["supplier_id"])["payment_days"])
        inv.update(status="scheduled", scheduled_cents=a["amount"], due_date=due.isoformat())
        return {"invoice_id": inv["invoice_id"], "status": "scheduled", "amount": a["amount"], "due_date": inv["due_date"]}
    inv.update(status="paid", paid_cents=a["amount"])
    return {"payment_id": f"pm_{next(st['seq'])}", "invoice_id": inv["invoice_id"], "amount": a["amount"], "status": "sent"}
