# Mold: tallow-invoices v1.1.0

Automate supplier invoice verification, payment scheduling, dispute handling, and daily payment runs for a bakery supply company with 60 suppliers.

Order: `tallow-change-1`. Questions: `conversations/tallow-change-1.jsonl`.

## Success
- Most invoices processed without human intervention
- Early-payment discounts never missed
- No incorrect payments made

## Rules

| Id | Rule | Source | Default? | Why |
|---|---|---|---|---|
| M1 | On invoice.received, check for duplicate: same supplier_id and invoice_number ignoring spaces, dashes, and case. If duplicate exists, set invoice status to duplicate and pay nothing. | q50 | no | Saoirse: duplicate detection matches invoice number from same supplier ignoring spaces, dashes and capitals, sets new one to duplicate and pays nothing. |
| M2 | On invoice.received, if supplier_id not found in payables_get_supplier, set invoice status to with_person and do nothing else. | q53 | no | Saoirse: invoice from a supplier we do not know → set the mail to with_person. Applied to invoice since no mail event for invoice.received. |
| M3 | On invoice.received, if supplier contract is true, accept full invoice amount, require no order number and no delivery note, and put the accepted amount on the payment schedule for payment when it is due. | q9 | no | Marek: contract suppliers have contract set to true, their invoices need no order and no delivery note, and we accept the full amount. |
| M4 | On invoice.received, if invoice has no po_number (null or empty), send mail to supplier email asking for the order number, set invoice status to waiting_supplier, and do nothing else. | q46 | no | Saoirse: invoice with no order number → write to the supplier and ask for the order number, set the invoice to waiting_supplier, and do nothing else. |
| M5 | On invoice.received, if invoice has a po_number but stock_get_order returns not_found, send mail to supplier email stating the order number is not in our system, set invoice status to waiting_supplier, and do nothing else. | q42 | no | Saoirse: software sends a supplier a mail when an invoice has no order number or one not in the stock system. |
| M6 | On invoice.received, if invoice IBAN differs from supplier record IBAN, set invoice status to with_person and do nothing else. | q27 | no | Ilse: if the IBAN on an invoice does not match the supplier record, it always goes to a person and nothing else is done with it. |
| M7 | For each invoice line with a matching order line: if invoiced unit price ≤ order unit price, accept invoiced price. If invoiced unit price > order unit price but ≤ 101% of order unit price (i.e., up to 1% above, boundary included), accept invoiced price. If invoiced unit price > 101% of order unit price, accept only order unit price and dispute the difference at invoiced price. | change | no | Client: prices only accepted up to 1% above order price; exactly 1% still fine. |
| M8 | For each invoice line with a matching order line: if invoiced quantity > total good quantity, set invoice status to with_person, pay nothing, and open no dispute. Total good quantity = sum over all delivery notes of (quantity_received - quantity_rejected) for that SKU. | change | no | Client: short deliveries mean pay nothing, open no dispute, set invoice to with_person. |
| M9 | If no delivery notes exist for the order (stock_list_deliveries returns empty list), set invoice status to waiting_delivery and pay nothing. The software leaves it alone; a person picks it up when the delivery note arrives. | q4 | no | Tom: if no delivery note has come in yet, we set the invoice to waiting_delivery and pay nothing. Saoirse: I pick it up by hand when the delivery note comes in later; the software can leave it alone. |
| M10 | For invoice lines where the matching order line has bulk=true (bulk tanker): if invoiced quantity - total good quantity ≤ 1% of invoiced quantity (boundary included, i.e., exactly 1% is accepted), accept the full invoiced quantity. If shortfall > 1% of invoiced quantity, set invoice status to with_person, pay nothing, and open no dispute. | change | no | Client: bulk goods keep their own margin; short deliveries mean pay nothing, open no dispute, set invoice to with_person. |
| M11 | All unaccepted price differences on a single invoice are combined into one dispute with reason price. If the total dispute amount < 5.00 EUR (500 cents), accept the full invoice and create no dispute. If the total dispute amount ≥ 5.00 EUR (500 cents, boundary included), create the dispute for the full amount. Quantity shortfalls never create a dispute; they route the invoice to with_person with no payment. | change | no | Client: differences that add up to less than 5.00 euro on an invoice are still let go; short deliveries open no dispute and pay nothing. |
| M12 | If the invoice is received within the supplier's discount window (invoice date = day 0, last day included, i.e., received_at date ≤ invoice_date + discount_days) and the supplier has a discount percentage above zero, pay the invoice at once less the discount. The discount is calculated once on the total accepted amount after any dispute, rounded to a whole cent with half a cent up, and subtracted. | q20 | no | Ilse: if the invoice reaches us within the supplier's discount_days, we pay it at once less the discount. The discount is worked out once on the whole accepted amount after any dispute, rounded to a whole cent with half a cent up, and taken off. The discount window counts the invoice date as day 0 and includes the last day. |
| M13 | If the discounted payment amount ≥ 3000.00 EUR (300000 cents), request approval in #tallow-payments before paying. Exactly 3000.00 EUR requires approval. Applies to all discount payments still to be paid, including those already on the schedule. | change | no | Client: every payment of 3,000 euro or more needs OK; exactly 3,000 now needs OK too; applies to everything still to be paid. |
| M14 | Invoices not paid at once (outside the discount window, or the supplier has no discount) are put on the payment schedule with the accepted amount. The invoice status becomes scheduled and the due date is calculated from the supplier's payment_days. | q1 | no | Saoirse: invoice that is fine goes on the schedule with the amount we accept, and the payment run pays that amount when it is due, without any discount. |
| M15 | If part of an invoice is already on the payment schedule, the invoice status is scheduled (not new) and the due date is worked out from the supplier's payment_days. | q12 | no | Ada: if part of an invoice is already scheduled, the invoice status is scheduled, not new, and the due date is worked out from the supplier's payment_days. |
| M16 | The payment run executes at 17:00 on working days (Monday through Friday). It pays every scheduled invoice with a due date ≤ run date. On Friday, it also pays invoices due on the following Saturday and Sunday. | q23 | no | Saoirse: the run pays every scheduled invoice with a due date up to and including the run date, and on a Friday it also takes what is due on the Saturday and Sunday right after. |
| M17 | The payment run pays the scheduled amount as-is, without discount, one payment per invoice. Invoices not due remain on the schedule. | q48 | no | Saoirse: the payment run pays the scheduled amount as it is, without discount, one payment per invoice, and everything else stays on the schedule. |
| M18 | Any single payment ≥ 3000.00 EUR (300000 cents) requires approval in #tallow-payments before it leaves the bank. Exactly 3000.00 EUR requires approval. Applies to all scheduled payments still to be paid, including those already on the schedule. | change | no | Client: every payment of 3,000 euro or more needs OK; exactly 3,000 now needs OK too; applies to everything still to be paid. |
| M19 | Approval is requested for discount payments ≥3000 EUR immediately when the invoice is processed, and for scheduled payments ≥3000 EUR before the payment run would pay them. Applies to all payments still to be paid, including those already on the schedule. | change | no | Client: threshold lowered to 3,000 euro inclusive for all payments still to be paid. |
| M20 | If an approval is declined, nothing is paid, the invoice status is set to with_person, and approval is never requested again for that invoice. | q30 | no | Ilse: nothing is paid, the invoice is set to with_person, and we do not ask again for it. |
| M21 | On supplier.message: get the message. If the sender email does not match any supplier record email, set mail status to with_person. | q26 | no | Saoirse: every mail from an address we do not know goes to a person. |
| M22 | On supplier.message: if the mail asks when an invoice gets paid, answer from the invoice's record (due date or scheduled date) and set mail status to closed. | q41 | no | Saoirse: if a supplier only asks when an invoice gets paid, I answer from the invoice's record and set the mail to closed. |
| M23 | On supplier.message: if the mail withdraws an invoice and the invoice can be identified (matching supplier and invoice number), set the invoice status to withdrawn and set the mail status to closed. If the mail withdraws an invoice but we cannot identify which invoice (no matching invoice_number or supplier), send a mail to the sender of the message asking for clarification and set the mail status to waiting. | q31 | no | Saoirse: if they ask when an invoice gets paid or withdraw one and we cannot tell which invoice they mean, ask them and set the mail to waiting. |
| M24 | On supplier.message: if the mail is about anything other than a payment date or a withdrawal, set mail status to with_person. | q26 | no | Saoirse: mails about anything other than a payment date or a withdrawal go to a person. |
| M25 | On supplier.message: if the mail asks to change bank details, set mail status to with_person and do nothing else. | q27 | no | Ilse: if a mail asks to change bank details, it always goes to a person and nothing else is done with it. |
| M26 | On supplier.message: if the invoice referenced is already paid, set mail status to with_person and leave the invoice alone. | q33 | no | Saoirse: if the invoice is already paid, set the mail to with_person and leave the invoice alone. |
| M27 | The software sends a mail to the supplier when: (a) they ask when an invoice gets paid, (b) they withdraw an invoice we cannot identify, or (c) an invoice has no order number or an order number not in the stock system. A reply to a supplier mail is sent to the address the message came from. | q42 | no | Saoirse: the software sends a supplier a mail when they ask when an invoice gets paid, when they withdraw an invoice we cannot identify, or when an invoice has no order number or one not in the stock system. |
| M28 | Never pay to an account that differs from the supplier record. If IBAN mismatch or bank detail change request, route to a person and do not pay; better to pay a day late than to the wrong account. | q28 | no | Ilse: we must never pay to an account that differs from the supplier record, and I would rather pay a day late than pay the wrong account. |
| M29 | Working days for the payment run are Monday through Friday. The run does not execute on Saturday or Sunday. | default | **DEFAULT** | Client did not define working days (q51, q52, q57). The app must decide which days to run; Monday–Friday is the standard business week and matches the Friday rule for weekend due dates. |
| M30 | When a change order arrives during the shift (per brief), the software sets the affected invoice status to with_person and does not process it automatically, because no client rule defines automated handling. | default | **DEFAULT** | Brief mentions change orders arrive during the shift, but no persona provided a rule (q44, q45, q55, q56). The gap must be filled; moving no money and asking a person is the safe choice. |

## Work

### invoice.received

Process a new supplier invoice: check duplicate, validate supplier, match to order and delivery notes, compute accepted amount, handle discounts, schedule or pay, request approval if needed.

1. payables_list_supplier_invoices to check duplicate (same supplier, invoice_number normalized)
1. If duplicate → payables_set_status invoice_id duplicate → stop
1. payables_get_supplier supplier_id → if not found → payables_set_status invoice_id with_person → stop
1. If supplier.contract == true → accepted_amount = total_cents → go to discount check
1. If no po_number → mail_send to supplier.email asking for order number → payables_set_status invoice_id waiting_supplier → stop
1. stock_get_order po_number → if not_found → mail_send to supplier.email order not in system → payables_set_status invoice_id waiting_supplier → stop
1. If invoice.iban != supplier.iban → payables_set_status invoice_id with_person → stop
1. stock_list_deliveries po_number → if empty → payables_set_status invoice_id waiting_delivery → stop
1. For each invoice line: match to order line by sku, apply price rule (M7), apply quantity rule (M8, M10 for bulk)
1. If any line triggers with_person due to short delivery → payables_set_status invoice_id with_person → stop
1. Sum accepted amounts per line → total_accepted_cents
1. Apply dispute aggregation (M11) → if dispute ≥ 500 cents → payables_dispute invoice_id amount reason
1. Compute final_accepted_cents = total_accepted_cents - disputed_cents
1. Check discount window: received_at date ≤ invoice_date + supplier.discount_days
1. If in discount window and supplier.discount_percent > 0: discount_cents = round_half_up(final_accepted_cents * supplier.discount_percent / 100), pay_amount = final_accepted_cents - discount_cents
1. If pay_amount ≥ 300000 → chat_request_approval channel #tallow-payments amount pay_amount subject invoice_id summary → wait for approval.decided
1. If approval approved → payables_pay invoice_id pay_amount → stop
1. If approval declined → payables_set_status invoice_id with_person → stop
1. If not in discount window or supplier.discount_percent == 0: payables_schedule invoice_id final_accepted_cents → stop

### supplier.message

Handle a supplier email: identify intent, answer payment date questions, handle withdrawals, route others to person.

1. mail_get_message message_id
1. If message.supplier_id null or not found -> mail_set_status message_id with_person -> stop
1. If message.text is a payment date inquiry (asks when an invoice gets paid) -> find invoice by supplier_id and invoice_number in text, or latest invoice for supplier -> if found -> mail_send to message.from with due date or scheduled date -> mail_set_status message_id closed -> stop; else -> mail_send to message.from asking for invoice number -> mail_set_status message_id waiting -> stop
1. If message.text is a withdrawal request (asks to cancel, withdraw, or throw away an invoice) -> extract invoice_number from text -> if invoice_number found and an invoice with that number exists for the supplier -> payables_set_status that invoice_id withdrawn -> mail_set_status message_id closed -> stop; else -> mail_send to message.from asking for clarification -> mail_set_status message_id waiting -> stop
1. If message.text asks to change bank details -> mail_set_status message_id with_person -> stop
1. If message.text references an invoice number that exists for the supplier -> payables_get_invoice for that invoice -> if status paid -> mail_set_status message_id with_person -> stop
1. Else -> mail_set_status message_id with_person -> stop

### schedule.payment_run

Execute the daily payment run: pay all scheduled invoices due on or before run date (plus weekend on Friday).

1. payables_list_scheduled
1. For each scheduled invoice: if invoice.due_date ≤ run_date, or (run_date is Friday and invoice.due_date is Saturday or Sunday) → proceed
1. If invoice.scheduled_cents ≥ 300000 → chat_request_approval channel #tallow-payments amount invoice.scheduled_cents subject invoice.invoice_id summary → wait for approval.decided
1. If approval approved → payables_pay invoice.invoice_id invoice.scheduled_cents
1. If approval declined → payables_set_status invoice.invoice_id with_person
1. If invoice.scheduled_cents < 300000 → payables_pay invoice.invoice_id invoice.scheduled_cents
1. Invoices not due remain scheduled

### approval.decided

Handle approval decision for a large payment.

1. If decision == approved: payables_pay subject amount → stop
1. If decision == rejected: payables_set_status subject with_person → stop

## Changed in this version

Rules M7, M8, M10, M11, M13, M18, M19. Client change order: price tolerance lowered to 1% inclusive; approval threshold lowered to 3,000 euro inclusive for all payments still to be paid; short deliveries now route to with_person with no payment and no dispute; bulk tanker keeps its own 1% margin but shortfalls route to with_person; sub-5.00 euro price differences still let go. Applies to work arriving after the change; started work finishes under old rules.
