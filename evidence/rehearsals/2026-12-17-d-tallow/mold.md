# Mold: tallow-finch-ap v1.1.0

Automates supplier invoice checking, dispute, scheduling, approval and daily payment run for Tallow & Finch, handling 60 suppliers across flour, sugar, dairy and packaging. Matches invoices to orders and delivery notes, applies price/quantity tolerances, early-payment discounts, and a 5,000 EUR approval threshold. Routes exceptions and unknown mails to people.

Order: `tallow-change-1`. Questions: `conversations/tallow-change-1.jsonl`.

## Success
- Most invoices processed without human intervention
- No early-payment discounts missed
- Not one cent paid wrongly

## Rules

| Id | Rule | Source | Default? | Why |
|---|---|---|---|---|
| M1 | When an invoice.received event arrives, if the invoice status is not new, do nothing (already handled). | q5 | no | Events can arrive more than once, possibly much later; check status before acting. |
| M2 | An invoice is a duplicate if we already have an invoice from the same supplier with the same invoice number, ignoring spaces, dashes and capitals. If duplicate and the earlier invoice was not withdrawn, set the new invoice status to duplicate and pay nothing. | q45 | no | Saoirse: set to duplicate and pay nothing when same supplier and same invoice number (normalised), unless earlier was withdrawn. |
| M3 | If the invoice IBAN does not match the supplier record IBAN, set invoice status to with_person and do not process further. | q27 | no | Ilse: invoice whose IBAN does not match supplier record always goes to a person; never pay to wrong account. |
| M4 | If the supplier record has contract = true, accept the full invoice amount, require no order number and no delivery note, and proceed to scheduling (subject to discount and approval rules). | q9 | no | Marek: contract suppliers need no order and no delivery note, accept full amount. |
| M5 | If the invoice has no order number (po_number is null or empty) or the order number is not found in the stock system, and the supplier is not a contract supplier, send a mail to the supplier's email on file asking for the order number, set invoice status to waiting_supplier, and do nothing else. | q8 | no | Saoirse: write to supplier, ask for order number, set waiting_supplier, do nothing else. Contract suppliers exception handled by M4. |
| M6 | For each invoice line that has a matching order line (by SKU), compare the invoiced unit price to the order unit price. If the invoiced price is less than or equal to the order price, accept the invoiced price. If the invoiced price is greater than the order price but not more than 1% above (invoiced ≤ order × 1.01), accept the invoiced price — exactly 1% above is still fine. If the invoiced price is more than 1% above (invoiced > order × 1.01), accept only the order price and dispute the whole difference (invoiced − order) × invoiced quantity at reason price. Applies to invoices received from the change onward; invoices received before the change are finished under the old tolerance. | change | no | Change sentence 1 (prices): we only accept up to 1% above the order price, exactly 1% still fine. Marek's earlier answer is superseded by the change order. |
| M7 | For each invoice line that has a matching order line with bulk = true (tanker bulk delivery), compute the total invoiced quantity for that SKU across all invoice lines. Sum quantity_received − quantity_rejected over all delivery notes for that order and SKU. If the summed good quantity is at least 99% of the invoiced quantity (good ≥ invoiced × 0.99), accept the full invoiced quantity. If the summed good quantity is less than 99% of invoiced (good < invoiced × 0.99), accept only the summed good quantity and dispute the whole shortage (invoiced − good) × invoiced unit price at reason price. Bulk keeps this own margin: the new short-delivery stop in M8 does not apply to bulk lines, a bulk shortage still pays the accepted part and disputes the rest, and the invoice is not sent to with_person for a bulk shortage. M33 is applied first: if the total difference on the whole invoice is under 5.00 EUR, the bulk shortage is let go and the full invoiced quantity is accepted. Applies to invoices received from the change onward. | change | no | Change sentence 3 (bulk goods keep their own margin): Tom's bulk rule is restated in full and kept, but it is now explicitly carved out of the new short-delivery stop and made subject to the 5.00 EUR de-minimis. |
| M8 | For each invoice line that has a matching order line with bulk = false (normal goods), sum quantity_received − quantity_rejected over all delivery notes for that order and SKU. If the summed good quantity is less than the invoiced quantity (goods missing or rejected), pay nothing at all for the invoice, open no dispute, and set the invoice status to with_person so it can be sorted out with the supplier; do not schedule and do not pay any part. If the invoiced quantity is less than or equal to the summed good quantity, accept the invoiced quantity. M33 is applied first: if the total difference on the whole invoice is under 5.00 EUR, the shortage is let go and the invoiced quantity is accepted. Applies to invoices received from the change onward. | change | no | Change sentence 2 (short deliveries): when goods are missing or rejected we no longer pay a part and dispute the rest — pay nothing, open no dispute, set to with_person. Tom's old accept-the-good-part rule is superseded for non-bulk goods. |
| M9 | If an invoice line has no matching order line (SKU not on the order), set the invoice status to with_person and do not schedule or pay any part of the invoice. | default | **DEFAULT** | Gap: neither Marek nor Ilse nor Saoirse specified handling for lines not on order. Default moves no money and asks a person. |
| M10 | If no delivery notes exist for the order (stock_list_deliveries returns empty), set invoice status to waiting_delivery and pay nothing. Do not schedule. | q4 | no | Tom: if no delivery note yet, set to waiting_delivery and pay nothing. |
| M11 | After applying price and quantity rules, compute the accepted amount per line (accepted quantity × accepted unit price). Sum across lines to get total accepted cents. If total accepted cents is zero, set invoice status to duplicate and pay nothing. | q52 | no | Saoirse: accept none → set to duplicate and pay nothing. |
| M12 | If any price disputes exist (accepted amount < invoiced amount because of M6), call payables_dispute for the disputed cents (invoiced total − accepted total) at reason price. If any bulk quantity disputes exist (M7), call payables_dispute for the disputed cents at reason quantity. Quantity shortages on normal goods no longer produce a dispute: under M8 such an invoice is set to with_person, nothing is paid and no dispute is opened. Dispute does not change invoice status. M33 is applied before any dispute is opened: if the total difference on the whole invoice is under 5.00 EUR, no dispute is opened at all. Applies to invoices received from the change onward. | change | no | Change sentence 2 removes quantity disputes for normal goods and sentence 3 adds the 5.00 EUR de-minimis gate; price disputes and bulk disputes stay as Ilse and Tom described. |
| M13 | If the supplier has discount_percent > 0 and discount_days > 0, and the invoice reached us (received_at date) within the discount window (invoice date = day 0, include last day, exclude day after), then the invoice qualifies for discount. The discount amount = round_half_up(accepted_total_cents × discount_percent / 100). The payable amount = accepted_total_cents − discount_amount. Schedule the invoice for immediate payment (due_date = today) with the payable amount. | q20 | no | Ilse: within discount_days pay at once less discount; discount worked out once on whole accepted amount after dispute, rounded to whole cent half cent up. |
| M14 | If the invoice does not qualify for discount (no discount terms or outside window), schedule the invoice with the accepted total cents. The due date is computed by the payables_schedule service based on supplier payment_days. | q23 | no | Saoirse: longer terms don't change: put accepted amount on schedule, pay when due, no discount, one payment per invoice. |
| M15 | Before scheduling any payment (discount or normal), if the payable amount (after dispute and after discount) is greater than or equal to 300,000 cents (3,000.00 EUR), request approval in channel #tallow-payments with the payable amount, subject = invoice_id, and a summary. Set invoice status to waiting_approval. Do not schedule until approval.decided with decision = approved. Exactly 3,000.00 EUR needs approval — the boundary is inclusive. Applies to payments from the change onward, and to everything still to be paid (see M34). | change | no | Change sentence 2 (approval): we want to see every payment of 3,000 euro or more, so exactly 3,000 now needs our OK too. Ilse's q4 answer predates the change and is superseded. |
| M16 | When approval.decided arrives with decision = approved, schedule the invoice with the approved amount (payable amount). When decision = rejected, set invoice status to with_person, do not schedule, do not pay, and do not ask again for approval. | q46 | no | Ilse: if decline payment, nothing paid, invoice set to with_person; we do not ask again. |
| M17 | The payment run (schedule.payment_run) runs on working days at 17:00 UTC. It pays every scheduled invoice whose due_date is on or before the run_date. On a Friday run, it also pays invoices due on the following Saturday and Sunday. Before paying any invoice, if its scheduled_cents is 300,000 or more (3,000.00 EUR or more, boundary included) and there is no approval.decided with decision = approved for it, do not pay it: set invoice status to waiting_approval and request approval in #tallow-payments with the scheduled amount, subject = invoice_id (M15). Each invoice is paid once, for its scheduled_cents amount, to the IBAN on the supplier record. No discount is applied at payment time (discount already applied at scheduling). | change | no | The 3,000.00 EUR approval must cover everything still to be paid, including what is already on the schedule, so the run holds back unapproved scheduled invoices of 3,000.00 EUR or more. Run timing, Friday weekend rule and one-payment-per-invoice are unchanged. |
| M18 | When paying an invoice via payables_pay, verify the invoice status is scheduled and the IBAN matches the supplier record. Pay the scheduled_cents amount. On success, the service sets status to paid. | q28 | no | Ilse: never pay to account differing from supplier record; rather pay a day late than wrong account. |
| M19 | If a supplier.message arrives, first get the message via mail_get_message. If the message status is not new, do nothing (already handled). | q5 | no | Events can arrive more than once; check status before acting. |
| M20 | If the message from address is not the supplier's email on file (payables_get_supplier.email), set message status to with_person and do not reply. | q26 | no | Saoirse: mail from address we do not know goes to a person. |
| M21 | If the message text asks to change bank details, set message status to with_person and do not reply. | q27 | no | Ilse: any mail asking us to change bank details always goes to a person. |
| M22 | If the message text indicates the supplier withdraws the invoice (explicit withdrawal), and the invoice is not yet paid, set invoice status to withdrawn and message status to closed. If the invoice is already paid, set message status to with_person and leave invoice alone. | q51 | no | Saoirse: set to withdrawn when supplier withdraws by mail from address on file and not paid yet. If already paid, set mail to with_person. |
| M23 | If the message text asks when the invoice will be paid (payment date query), answer from the invoice record (due_date or scheduled status), sign as 'Tallow & Finch Accounts', reference the supplier's invoice number (not ours), and set message status to closed. | q49 | no | Saoirse: answer from invoice record, set mail to closed, short polite, sign as Tallow & Finch Accounts, name their invoice number. |
| M24 | For any other message content (not withdrawal, not payment date query, not bank detail change), set message status to with_person and do not reply. | q26 | no | Saoirse: mail about anything other than payment date or withdrawal goes to a person. |
| M25 | If an invoice is already paid (status = paid) and a new invoice.received or supplier.message arrives for it, set the message status to with_person (if mail) and leave the invoice alone. Do not process further. | q33 | no | Saoirse: if invoice already paid, set mail to with_person and leave invoice alone. |
| M26 | If an invoice status is anything other than new when an event arrives (invoice.received, supplier.message, approval.decided), do nothing — it has already been dealt with. | q34 | no | Ada: if status is something else, it has been dealt with: do nothing. |
| M27 | An invoice is finished (no further work) when its status is paid, withdrawn, or with_person after a declined approval. A dispute that is open stays open even if the payment is declined. | q42 | no | Ilse: finished when paid or declined; if declined, nothing paid, set to with_person; open dispute stays open. |
| M28 | All amounts are in EUR cents. The discount is rounded to a whole cent with half a cent up (standard round half up). No other rounding rules apply. | q38 | no | Ilse: discount rounded to whole cent, half a cent up. |
| M29 | If an invoice currency is not EUR, set invoice status to with_person and do not process further. | default | **DEFAULT** | Gap: Ilse and Saoirse both said they don't know what happens for non-EUR invoices. Default moves no money and asks a person. |
| M30 | If a change order arrives (event not defined in services), set the related invoice status to with_person and do not process automatically. | default | **DEFAULT** | Gap: brief mentions change order arrives during shift but no rules given. Default moves no money and asks a person. |
| M31 | When scheduling an invoice via payables_schedule, the amount is the payable amount (accepted total − discount if applicable). The service sets status to scheduled and computes due_date. | q1 | no | Saoirse: fine invoice goes on schedule with accepted amount, payment run pays when due, one payment per invoice without discount. |
| M32 | Rejected goods (quantity_rejected on delivery notes) are subtracted from quantity_received before summing accepted quantity. They are not counted as accepted. | q25 | no | Tom: rejected goods not counted as accepted, subtract rejected from received before adding up. |
| M33 | After the price rule (M6) and the quantity rules (M7, M8) have been applied on paper, compute the total difference on the invoice as invoiced total_cents − accepted total_cents, summed over all lines. If that total is less than 500 cents (5.00 EUR), the difference is let go: accept the full invoiced amount (every line at its invoiced unit price and invoiced quantity), open no dispute, and do not set the invoice to with_person for shortage. If the total is 500 cents or more, the difference stands and M6, M7, M8 and M12 apply as written. The test is on the whole invoice, not per line, and covers price differences, non-bulk shortages and bulk shortages alike. Applies to invoices received from the change onward. | change | no | Change sentence 3: differences that add up to less than 5.00 euro on an invoice are still let go. Ilse (q1), Saoirse (q2) and Tom (q3) all say they do not know of any 5.00 tolerance, but the change order is newer than their answers, so the tolerance is in. The client's wording ('differences that add up ... on an invoice') is invoice-wide and not limited to quantity, so it is read as covering every difference on the invoice; if the client meant shortages only, drop the price term from this rule. |
| M34 | From the moment this change takes effect, every payment of 3,000.00 EUR or more must be approved before it leaves, including payments already on the schedule. For every invoice that is not yet paid and is on the schedule with scheduled_cents >= 300,000: set invoice status to waiting_approval (the payment run only pays status = scheduled, so this takes it off the schedule) and request approval in #tallow-payments with the scheduled amount, subject = invoice_id. Do not pay until approval.decided with decision = approved; on approval schedule it again for the approved amount (M16), on rejection set status to with_person and do not ask again (M16). Invoices already paid are left alone. This is the one part of the change that reaches back to work already started. | change | no | Client: the new approval limit 'goes for everything still to be paid, also what is already on the schedule'. Ilse's q4 answer that scheduled invoices stay as they is superseded by the change order. |

## Work

### invoice.received

A new supplier invoice arrives with supplier remark.

1. payables_get_invoice to read current status
1. if status != new: stop (M26)
1. payables_get_supplier to get contract, IBAN, discount terms
1. if invoice IBAN != supplier IBAN: payables_set_status with_person (M3), stop
1. payables_list_supplier_invoices to check duplicate (M2)
1. if duplicate and earlier not withdrawn: payables_set_status duplicate (M2), stop
1. if supplier.contract == true: compute accepted = total_cents, go to schedule (M4)
1. if no po_number or stock_get_order fails: mail_send ask for order number (M5), payables_set_status waiting_supplier, stop
1. stock_get_order for po_number
1. stock_list_deliveries for po_number
1. if no deliveries: payables_set_status waiting_delivery (M10), stop
1. for each invoice line: match to order line by SKU
1. apply price rule (M6: accept up to 1% above the order price, exactly 1% included; above 1% accept the order price and dispute the difference at reason price)
1. apply quantity rule: bulk lines M7 (up to 1% short accept the full invoiced quantity, more than 1% short accept the good quantity and dispute the shortage); normal lines M8 (if good quantity < invoiced quantity the invoice is short)
1. if line not on order: payables_set_status with_person (M9), stop
1. compute total difference = invoiced total_cents − accepted total_cents over all lines (M33)
1. if total difference < 500 cents: let it go, accepted = invoiced amount, no dispute, no with_person (M33)
1. else if any normal (non-bulk) line is short: payables_set_status with_person, open no dispute, pay nothing, do not schedule, stop (M8)
1. sum accepted cents, if zero: payables_set_status duplicate (M11), stop
1. if price disputes (M6) or bulk quantity disputes (M7) remain: payables_dispute (M12)
1. check discount eligibility (M13), compute payable amount
1. if payable >= 300000 cents (3,000.00 EUR or more, boundary included): chat_request_approval (M15), payables_set_status waiting_approval, stop
1. else: payables_schedule with payable amount (M31)

### supplier.message

A supplier mail arrives, identified by message_id.

1. mail_get_message to read message
1. if message status != new: stop (M19)
1. payables_get_supplier for supplier_id from message
1. if message.from != supplier.email: mail_set_status with_person (M20), stop
1. payables_get_invoice for invoice referenced in message (by supplier invoice number)
1. if invoice status == paid: mail_set_status with_person (M25), stop
1. if message asks to change bank details: mail_set_status with_person (M21), stop
1. if message withdraws invoice: payables_set_status withdrawn (M22), mail_set_status closed, stop
1. if message asks payment date: mail_send answer from invoice record (M23), mail_set_status closed, stop
1. else: mail_set_status with_person (M24)

### schedule.payment_run

Daily payment run trigger on working days at 17:00 UTC.

1. payables_list_scheduled to get all scheduled invoices
1. for each scheduled invoice: if due_date <= run_date, or (run_date is Friday and due_date is Saturday or Sunday):
1. if scheduled_cents >= 300000 (3,000.00 EUR or more, boundary included) and no approval.decided with decision = approved exists for this invoice: do not pay; payables_set_status waiting_approval and chat_request_approval with the scheduled amount, subject = invoice_id (M15, M17, M34)
1. else: payables_pay with scheduled_cents (M17, M18)

### approval.decided

Approval decision returns for a payment approval request.

1. payables_get_invoice for subject (invoice_id)
1. if invoice status != waiting_approval and status != new: stop (M26)
1. if decision == approved: payables_schedule with amount (M16)
1. if decision == rejected: payables_set_status with_person (M16)

## Changed in this version

Rules M6, M7, M8, M12, M15, M17, M33, M34. Sentence by sentence. (1) 'Prices: we only accept up to 1% above the order price ... exactly 1% is still fine' → M6 rewritten with the 1% boundary inclusive. (2) 'Approval: every payment of 3,000 euro or more, so exactly 3,000 now needs our OK too' → M15 rewritten with the inclusive 3,000.00 EUR boundary; 'and that goes for everything still to be paid, also what is already on the schedule' → new M34 plus the hold-back step in M17 and the payment run. (3) 'Short deliveries: when goods are missing or rejected we no longer pay a part and dispute the rest. Pay nothing, open no dispute, and set the invoice to with_person' → M8 rewritten as a full stop on the invoice, M12 rewritten so no quantity dispute is opened for normal goods. (4) 'Bulk goods keep their own margin' → M7 restated in full and kept, explicitly carved out of the M8 stop. (5) 'Differences that add up to less than 5.00 euro on an invoice are still let go' → new M33, applied before any dispute or with_person, and referenced from M7, M8 and M12. (6) 'The rest stays as it is' → every other rule and work entry is untouched. Ilse's q4 answer and the older tolerance answers predate the change and are superseded; only the approval change reaches back to work already started, the rest applies to invoices received from the change onward.
