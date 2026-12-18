# Mold: tallow-finch-supplier-invoices v1.0.0

Software matches supplier invoices against orders and delivery notes, accepts or disputes differences, schedules accepted amounts, runs payments at end of each working day, handles simple supplier mails, and routes large payments, IBAN mismatches, bank-detail changes, unknown senders, unmatched invoices, and declined approvals to a person.

Order: `tallow-1`. Questions: `conversations/tallow-1.jsonl`.

## Success
- Most invoices are handled without people
- Early-payment discounts are not missed
- Not one cent is paid wrongly

## Rules

| Id | Rule | Source | Default? | Why |
|---|---|---|---|---|
| R1 | A supplier invoice arrives as invoice.received carrying the full invoice with the supplier's remark. | brief | no | Client brief defines the arrival event. |
| R2 | A supplier mail arrives as supplier.message carrying only a message_id. | brief | no | Client brief defines the arrival event. |
| R3 | A payment run arrives as schedule.payment_run carrying run_date on working days at 17:00 UTC. | brief | no | Client brief defines the arrival event. |
| R4 | An approval decision arrives as approval.decided carrying approval_id, decision approved or rejected, by, amount, subject, and event_id. | brief | no | Client brief defines the arrival event. |
| R5 | All dates and times are UTC. | q5 | no | Client stated all dates and times are UTC. |
| R6 | Before anything else, check the invoice IBAN against the supplier record; if they do not match, set the invoice to with_person and do nothing else with it. | q31 | no | Safety rule to stop theft. |
| R7 | Before anything else, if a mail asks to change bank details, set the mail to with_person and do nothing else with it. | q31 | no | Safety rule to stop theft. |
| R8 | If the supplier is a contract supplier (contract true on the supplier record), the invoice needs no order and no delivery note, and we accept the full amount. | q12 | no | Client rule for contract suppliers. |
| R9 | If an invoice has no order number, or one not in the stock system, and the supplier is not a contract supplier, set the invoice to waiting_supplier, write to the supplier asking for the order number, and do nothing else. | q9 | no | Client rule for unmatched invoices. |
| R10 | If an invoice has no order number, or one not in the stock system, and the supplier is a contract supplier, ask Marek Dudek about those invoices. | q9 | no | Client rule for unmatched contract-supplier invoices. |
| R11 | If another invoice from the same supplier already exists with the same invoice number, ignoring spaces, dashes and capitals, set the new invoice to duplicate and pay nothing. | q38 | no | Client rule for duplicate invoices. |
| R12 | An earlier withdrawn invoice does not count as a duplicate; the new invoice is checked as normal. | q38 | no | Client rule clarifying duplicate detection. |
| R13 | If no delivery note has come in yet for the order, set the invoice to waiting_delivery and pay nothing. | q4 | no | Client rule for missing delivery. |
| R14 | For each order line, add up quantity received minus quantity rejected across all delivery notes of that order. | q4 | no | Client rule for computing accepted quantity. |
| R15 | For bulk tanker lines, if the shortage is up to and including 1% of the invoiced quantity, accept the full invoiced quantity; if more than 1% is missing, the whole shortage counts. | q13 | no | Client rule for bulk tanker tolerance. |
| R16 | Anything invoiced above the accepted quantity (quantity received minus quantity rejected) is disputed at the invoiced price; the rest is paid. | q4 | no | Client rule for quantity over-delivery. |
| R17 | For each invoice line, compare the invoiced unit price with the order unit price. | q47 | no | Client rule for per-line price check. |
| R18 | If the invoiced unit price is up to and including 2% above the order price, or cheaper, accept the invoiced price for that line. | q17 | no | Client rule for price tolerance. |
| R19 | If the invoiced unit price is more than 2% above the order price, accept only the order price for that line and dispute the whole difference down to that price. | q17 | no | Client rule for price over-tolerance. |
| R20 | Add all unaccepted differences on one invoice into a single dispute; the reason can be price, quantity, or both. | q54 | no | Client rule for combining disputes. |
| R21 | If the total of all unaccepted differences on an invoice is less than 5.00 euro, accept the full invoice and dispute nothing; exactly 5.00 euro is disputed. | q15 | no | Client rule for dispute minimum. |
| R22 | A duplicate invoice is set to duplicate and we pay nothing. | q9 | no | Client rule for duplicate status. |
| R23 | A withdrawn invoice that we have not paid is set to withdrawn and the mail is closed. | q9 | no | Client rule for withdrawn unpaid invoices. |
| R24 | If a withdrawn invoice is already paid, set the mail to with_person and leave the invoice alone. | q21 | no | Client rule for withdrawn paid invoices. |
| R25 | If a withdrawal mail is from an address we do not know, set the mail to with_person and leave the invoice alone. | q9 | no | Client rule for unknown sender withdrawal. |
| R26 | The team handles mail about anything other than payment timing or invoice withdrawal themselves. | q29 | no | Client rule for mail routing. |
| R27 | Every mail from an unknown address is handled by the team. | q29 | no | Client rule for unknown senders. |
| R28 | Invoices with no order number or one not in the stock system, unless they are contract suppliers, are handled by the team. | q29 | no | Client rule for unmatched invoices handled by people. |
| R29 | Withdrawal mails from unknown addresses or about invoices already paid are handled by the team. | q29 | no | Client rule for withdrawal mails handled by people. |
| R30 | A single payment above 5,000.00 euro after any dispute and discount needs our OK in #tallow-payments before it goes out; exactly 5,000.00 does not. | q20 | no | Client rule for large payment approval threshold checked on the amount that leaves the bank. |
| R31 | If a payment above 5,000.00 euro is declined, nothing is paid, the invoice is set to with_person, and we do not ask again for it. | q34 | no | Client rule for declined large payment. |
| R32 | If a payment above 5,000.00 euro was never sent for approval and we decline it, nothing is paid and the invoice is set to with_person; we do not ask again for it. | q55 | no | Client rule for declined payment never sent for approval. |
| R33 | When nobody said what follows a declined approval: nothing moves, and a person takes the case. It is not closed. | default | **DEFAULT** | The client did not state the post-decline handling; this default moves no money and asks a person. |
| R34 | The early-payment discount percentage is taken once off the whole amount we accept after any dispute, rounded to a whole cent with half a cent up, and then subtracted. | q23 | no | Client rule for discount calculation. |
| R35 | The discount only applies if the invoice reaches us within the supplier's discount days, counting the invoice date as day zero and including the last day. | q24 | no | Client rule for discount window. |
| R36 | If the invoice reaches us within the supplier's discount days, we pay it at once, less the discount, and the discount is worked out once on the whole amount we accept after any dispute. | q56 | no | Client rule for early payment discount. |
| R37 | An invoice that is fine goes on the schedule with the amount we accept, and the payment run pays that amount when it is due, without discount, one payment per invoice. | q1 | no | Client rule for fine invoices. |
| R38 | The payment run pays every scheduled invoice with a due date up to and including the run date, and on a Friday also takes what is due on the Saturday and Sunday right after. | q49 | no | Client rule for payment run selection. |
| R39 | The payment run pays the scheduled amount exactly as it is, without discount, one payment per invoice. | q18 | no | Client rule for payment amount. |
| R40 | When a supplier mails asking when their invoice will be paid, answer from the invoice's record and set the mail to closed. | q50 | no | Client rule for payment-timing mail. |
| R41 | The scheduled amount is what we accept on the schedule and the payment run pays it when it is due, without discount, one payment per invoice. Zero means we pay nothing, such as when an invoice is set to duplicate. | q14 | no | Client rule defining scheduled amount. |
| R42 | Nothing else needs approval first besides payments over 5,000 euro. | q33 | no | Client rule limiting approvals. |
| R43 | If a declined payment must be set to with_person and not asked about again. | q30 | no | Client rule for declined payments. |
| M1 | If a supplier message is about anything other than payment timing or invoice withdrawal, set the mail to with_person and do not process it automatically. | default | **DEFAULT** | The client said the team handles such mail but did not state what the software does with it; this default moves no money and asks a person. |
| M2 | If a supplier message is from an unknown address, set the mail to with_person and do not process it automatically. | default | **DEFAULT** | The client said every mail from an unknown address is handled by the team but did not state the software action; this default moves no money and asks a person. |

## Work

### invoice.received

Check and schedule or dispute a supplier invoice

1. Read the invoice with payables_get_invoice using invoice_id.
1. Read the supplier with payables_get_supplier using supplier_id.
1. Check invoice IBAN against supplier record IBAN; if they do not match, set invoice status to with_person via payables_set_status and close the work.
1. Check for duplicate invoice number against payables_list_supplier_invoices for the same supplier, ignoring spaces, dashes and capitals; if a duplicate exists and no earlier withdrawn invoice with the same number exists, set invoice status to duplicate via payables_set_status and close the work.
1. If the supplier is contract, accept the full invoice total as the accepted amount and go to scheduling.
1. If the invoice has no order number or the order is not in the stock system, set invoice status to waiting_supplier via payables_set_status, write to the supplier asking for the order number via mail_send, and close the work.
1. For each invoice line, read the order with stock_get_order using po_number and compare unit prices per line; apply the 2% price tolerance and compute price differences.
1. Read all delivery notes for the order with stock_list_deliveries using po_number; if none exist, set invoice status to waiting_delivery via payables_set_status and close the work.
1. For each order line, add up quantity received minus quantity rejected across all delivery notes; apply bulk tanker 1% tolerance if the line is bulk; compute quantity differences.
1. Add all unaccepted price and quantity differences into one dispute; if the total unaccepted difference is less than 5.00 euro, accept the full invoice; if it is exactly 5.00 euro or more, open a dispute via payables_dispute with reason price, quantity, or both.
1. Compute the accepted amount as invoice total minus disputed amount.
1. If the invoice is within the supplier's discount days (invoice date is day zero, last day counts), compute the discount on the accepted amount rounded to a whole cent half a cent up, subtract it, and schedule the invoice with payables_schedule using the discounted amount; otherwise schedule with the accepted amount.
1. Set invoice status to scheduled via payables_set_status.

### supplier.message

Handle a supplier mail about an invoice

1. Read the mail with mail_get_message using message_id.
1. If the mail asks to change bank details, set the mail status to with_person via mail_set_status and close the work.
1. If the mail is from an address we do not know, set the mail status to with_person via mail_set_status and close the work.
1. If the mail asks about payment timing, answer from the invoice's record and set the mail status to closed via mail_set_status.
1. If the mail asks to withdraw an invoice, read the invoice; if it is not paid, set the invoice status to withdrawn via payables_set_status and set the mail status to closed via mail_set_status; if it is already paid, set the mail status to with_person via mail_set_status and leave the invoice alone.
1. If the mail is about anything else, set the mail status to with_person via mail_set_status and close the work.

### schedule.payment_run

Pay invoices due on the run date

1. List scheduled invoices with payables_list_scheduled.
1. For each invoice with due_date up to and including run_date, and on a Friday also those due on the Saturday and Sunday right after, read the invoice with payables_get_invoice.
1. If the scheduled amount is above 5,000.00 euro cents (500000), ask for approval via chat_request_approval in channel #tallow-payments with the amount and subject, and wait for approval.decided.
1. If approved, pay the scheduled amount via payables_pay.
1. If declined or never approved, set the invoice status to with_person via payables_set_status and do not pay; do not ask again.

### approval.decided

Record an approval decision for a large payment

1. If the decision is approved, pay the scheduled amount via payables_pay using the invoice identified by subject.
1. If the decision is rejected, set the invoice status to with_person via payables_set_status and do not pay; do not ask again.
