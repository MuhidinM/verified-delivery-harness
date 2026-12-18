# Mold: tallow-finch-supplier-invoices v1.1.0

Software matches supplier invoices against orders and delivery notes, accepts or disputes differences, pays accepted amounts (with early-payment discount when due), routes large payments and exceptions to people, and runs payments at 17:00 each working day.

Order: `tallow-change-1`. Questions: `conversations/tallow-change-1.jsonl`.

## Success
- Most invoices handled without people
- Early-payment discounts never missed
- No cent paid wrongly

## Rules

| Id | Rule | Source | Default? | Why |
|---|---|---|---|---|
| R1 | When an invoice arrives, check for duplicates before looking at the order and delivery note. | q38 | no | Client rule. |
| R2 | A duplicate is an invoice from the same supplier with the same invoice number, ignoring spaces, dashes and capitals. | q38 | no | Client rule. |
| R3 | Set a duplicate invoice to duplicate and pay nothing. | q38 | no | Client rule. |
| R4 | Before anything else, check the invoice IBAN against the supplier record; if they do not match, set the invoice to with_person and do nothing else with it. | q31 | no | Client rule. |
| R5 | If an email asks to change bank details, set the invoice to with_person and do nothing else with it. | q31 | no | Client rule. |
| R6 | If the supplier is a contract supplier (contract true on the supplier record), the invoice needs no order and no delivery note, and we accept the full amount. | q11 | no | Client rule. |
| R7 | For a non-contract supplier, if the invoice cannot be matched to an order or delivery note, write to the supplier asking for the order number, set the invoice to waiting_supplier, and do nothing else. | q36 | no | Client rule. |
| R8 | If the supplier is a contract supplier and the invoice cannot be matched to an order or delivery note, ask Marek Dudek about it. | q36 | no | Client rule. |
| R9 | If no delivery note has come in yet for the order, set the invoice to waiting_delivery and pay nothing. | q4 | no | Client rule. |
| R14 | If the invoiced unit price is up to and including 1% above the order unit price, accept the invoiced price. | change | no | Client change: price tolerance reduced from 2% to 1%. |
| R15 | If the invoiced unit price is more than 1% above the order unit price, accept only the order price for that line and dispute the whole difference down to the order price. | change | no | Client change: price tolerance reduced from 2% to 1%. |
| R16 | A unit price cheaper than ordered is always fine. | q3 | no | Client rule. |
| R17 | Add price differences on an invoice into one dispute with reason price; if total disputed is less than 5.00 euro accept full invoice; if exactly 5.00 euro dispute it. | change | no | Client change: quantity disputes for short deliveries no longer exist; only price differences are disputed, de-minimis rule preserved. |
| R18 | If the total disputed amount on an invoice is less than 5.00 euro, accept the full invoice. | q15 | no | Client rule (unchanged, applies to price disputes only). |
| R19 | If the total disputed amount on an invoice is exactly 5.00 euro, dispute it. | q15 | no | Client rule (unchanged, applies to price disputes only). |
| R20 | A new invoice that qualifies for an early-payment discount is paid right away, less the discount; otherwise it goes on the schedule with the accepted amount and the payment run pays it when it is due, without discount, one payment per invoice. | q1 | no | Client rule. |
| R21 | The invoice date is day 0 for the discount deadline; the last day still counts, and the day after does not. | q24 | no | Client rule. |
| R22 | The date in received_at decides the discount deadline. | q24 | no | Client rule. |
| R23 | The discount is worked out once on the whole amount we accept after any dispute, rounded to a whole cent with half a cent up, then taken off. | q23 | no | Client rule. |
| R24 | If nothing is accepted on an invoice, there is no discount to take off. | q48 | no | Client rule. |
| R25 | A new invoice that qualifies for a quick-payment discount is paid right away. | q9 | no | Client rule. |
| R26 | A scheduled invoice is paid during the payment run if its due date is on or before the run date. | q8 | no | Client rule. |
| R27 | On a Friday, the payment run also pays what is due the Saturday and Sunday right after. | q8 | no | Client rule. |
| R28 | A sent invoice is paid as one payment per invoice for the scheduled amount, without discount. | q8 | no | Client rule. |
| R29 | The payment run pays the scheduled amount as it is, without discount, one payment per invoice. | q13 | no | Client rule. |
| R30 | A single payment of 3,000.00 euro or more needs our OK in #tallow-payments before it goes out. | change | no | Client change: approval threshold lowered from >5,000 to >=3,000. |
| R31 | What counts for the OK threshold is the money that really leaves the bank for that one invoice, after dispute and discount. | q17 | no | Client rule (unchanged). |
| R32 | Nothing else needs our approval before it leaves the bank besides payments of 3,000.00 euro or more. | change | no | Client change: approval threshold updated to 3,000 euro. |
| R33 | If a payment approval is declined, nothing is paid, the invoice is set to with_person, and we do not ask again for it. | q34 | no | Client rule. |
| R34 | If a dispute is already open when a payment approval is declined, the dispute stays open. | q34 | no | Client rule. |
| R35 | If nobody answers an approval request, nothing moves and a person takes the case; it is not closed. | default | **DEFAULT** | The client did not say what happens when nobody answers; the safe default is no money moves and a person handles it. |
| R36 | Mail about anything other than a payment date or a withdrawal goes to a person. | q29 | no | Client rule. |
| R37 | Every mail from an address we do not know goes to a person. | q29 | no | Client rule. |
| R38 | If a supplier mail says they are withdrawing an invoice, is from the address we have on file, and the invoice is not paid, set the invoice to withdrawn and the mail to closed. | q49 | no | Client rule. |
| R39 | If a withdrawal mail is from an unknown address or the invoice is already paid, set the mail to with_person and leave the invoice alone. | q49 | no | Client rule. |
| R40 | If a mail only asks when the payment will come, answer from the invoice's record and set the mail to closed. | q50 | no | Client rule. |
| R41 | If a declined payment leaves nothing paid, nothing is paid. | q39 | no | Client rule. |
| R42 | A duplicate invoice pays nothing. | q40 | no | Client rule. |
| R43 | Nothing is done at all for an invoice we decline, and nothing is done at all for an invoice or mail with wrong bank details or a request to change them. | q41 | no | Client rule. |
| R44 | We do not take part invoices at all. | q42 | no | Client rule. |
| R45 | Payment runs arrive at 17:00 on working days, and all dates and times are UTC. | q5 | no | Client rule. |
| R46 | The discount deadline is set by the supplier's own discount_days, not a fixed 14 days, and the invoice date is day 0. | q25 | no | Client rule. |
| R47 | Waiting for our OK afterwards does not lose the discount. | q24 | no | Client rule. |
| R48 | If the payment run arrives twice on the same day, nothing moves and a person takes the case. | default | **DEFAULT** | The client did not say what happens if the payment run arrives twice; the safe default is no money moves and a person handles it. |
| R49 | If an invoice has already been partly paid, nothing moves and a person takes the case. | default | **DEFAULT** | The client did not say what happens when an invoice is already partly paid; the safe default is no money moves and a person handles it. |
| R50 | For a regular delivery line, if the invoiced quantity exceeds the accepted good quantity (quantity_received minus quantity_rejected across all delivery notes of that order), pay nothing, open no dispute, and set the invoice to with_person. | change | no | Client change: short deliveries no longer partially paid/disputed; invoice goes to with_person. |
| R51 | For a bulk tanker line, up to 1% less than invoiced is fine and we accept the full invoiced quantity; if more than 1% is missing, pay nothing, open no dispute, and set the invoice to with_person. | change | no | Client change: bulk tanker tolerance unchanged, but shortage beyond tolerance now routes to with_person with no payment and no dispute. |
| R52 | Contract suppliers still get full acceptance without order or delivery note; the short-delivery rules (R50, R51) do not apply to them. | change | no | Client change: contract supplier rule R6 unchanged, short-delivery rules only for non-contract suppliers. |

## Work

### invoice.received

Match and check a supplier invoice against order and delivery notes, then schedule or pay it.

1. Check for duplicates against existing invoices from the same supplier (same invoice number ignoring spaces, dashes, capitals); if duplicate, set invoice status to duplicate and close.
1. Read the supplier record and check the invoice IBAN against it; if mismatch, set invoice to with_person and close.
1. If the supplier is contract, accept the full amount without order or delivery note.
1. If not contract and the invoice cannot be matched to an order or delivery note, write to the supplier asking for the order number, set invoice to waiting_supplier, and close.
1. If no delivery note has come in yet, set invoice to waiting_delivery and close.
1. If delivery notes exist, compute accepted good quantity per line as quantity_received minus quantity_rejected across all delivery notes of that order.
1. For a regular delivery line: if invoiced quantity exceeds accepted good quantity, pay nothing, open no dispute, set invoice to with_person and close.
1. For a bulk tanker line: if invoiced quantity exceeds accepted good quantity by up to 1%, accept the full invoiced quantity; if it exceeds by more than 1%, pay nothing, open no dispute, set invoice to with_person and close.
1. Compare invoiced unit price to order unit price; accept invoiced price if up to and including 1% above, otherwise accept order price and dispute the difference; cheaper is fine.
1. Combine price disputes into one dispute with reason price; if total disputed is less than 5.00 euro accept full invoice; if exactly 5.00 euro dispute it.
1. Compute accepted amount after dispute; if early-payment discount applies (received_at within supplier's discount_days, invoice date day 0), compute discount on accepted amount rounded to whole cent half up, subtract, and pay now via payables_pay.
1. If no immediate discount, put the accepted amount on the schedule via payables_schedule (status scheduled, due date computed).
1. If the amount that will leave the bank for this invoice is 3,000.00 euro or more, request approval in #tallow-payments before payment leaves; if declined set invoice to with_person and do not ask again; if approved proceed.

### supplier.message

Handle a simple supplier mail about an invoice.

1. Read the mail via mail_get_message.
1. If the mail is from an unknown address, set mail to with_person and close.
1. If the mail asks to change bank details, set the related invoice to with_person and set mail to with_person; close.
1. If the mail is about a payment date only, answer from the invoice record and set mail to closed.
1. If the mail is a withdrawal from the address on file and the invoice is not paid, set invoice to withdrawn and mail to closed.
1. If the mail is a withdrawal from an unknown address or the invoice is already paid, set mail to with_person and leave the invoice alone.
1. Any other mail goes to a person: set mail to with_person.

### schedule.payment_run

Pay scheduled invoices due on or before the run date.

1. List scheduled invoices via payables_list_scheduled.
1. Pay each invoice whose due_date is on or before run_date; on a Friday also pay those due the Saturday and Sunday right after.
1. Pay the scheduled amount as it is, without discount, one payment per invoice via payables_pay.
1. If the amount leaving the bank for one invoice is 3,000.00 euro or more, request approval in #tallow-payments before it goes out; if declined set invoice to with_person and do not ask again.

### approval.decided

Record an approval decision for a payment.

1. If decision is approved, release the payment for the subject invoice.
1. If decision is rejected, pay nothing, set the invoice to with_person, and do not ask again; if a dispute is open it stays open.

## Changed in this version

Rules R14, R15, R17, R18, R19, R30, R31, R32, R50, R51, R52, R10, R11, R12, R13. Three client changes applied: (1) price tolerance reduced from 2% to 1% (rules R14, R15); (2) approval threshold lowered from >5,000 to >=3,000 and applies to all pending payments including already-scheduled invoices (rules R30, R31, R32, work steps); (3) short deliveries for regular lines now route invoice to with_person with no payment and no dispute, bulk tanker tolerance unchanged but shortages beyond 1% also route to with_person, de-minimis <5 euro still let go for price differences that are disputed, contract suppliers unchanged (rules R50, R51, R52 replace R10-R13, R17 updated). Effective for work arriving after the change; started work finishes under old rules.
