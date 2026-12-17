# Mold: pedalworks-rentals-desk v1.1.0

Software that reads each customer message about cancelling or moving a bike or e-bike booking, checks the booking, applies the refund and move rules, asks when information is missing, routes safety cases and refunds above $200 to staff, and charges late fees every night.

Order: `pedalworks-change-1`. Questions: `conversations/pedalworks-change-1.jsonl`.

## Success
- Most messages closed without staff
- No wrong money

## Rules

| Id | Rule | Source | Default? | Why |
|---|---|---|---|---|
| M1 | If the booking is already cancelled, there is nothing to do: reply that the booking is already cancelled and set the message to closed. | q9 | no | Client said an already cancelled booking needs no action. |
| M2 | If the pickup time has passed, there is nothing to do: reply that the pickup time has passed and set the message to closed, with no refund. | q39 | no | Client said nothing to do once the pickup time has passed. |
| M3 | If the message does not contain a booking number the system can match, ask the customer for the booking number and set the message to waiting; take no other action until it is provided. | q37 | no | Client said to ask for the booking number and do nothing else until it is known. |
| M4 | If the message describes an accident, an injury, or a stolen bike, set the message to with_person and take no money action. | q32 | no | Client said safety cases always go to a person. |
| M5 | If the message does not request a cancellation or a move, set the message to with_person and take no money action. | default | **DEFAULT** | The app must decide what to do with an unrecognized message; it moves no money and asks a person. |
| M6 | Refund percentages are based on the time between the cancellation and the pickup time, not on when the message arrives. | q21 | no | Client said refunds are based on how long before pickup the customer cancels. |
| M7 | If a booking is cancelled 72 hours or more before pickup, refund 100 percent of the rental. The 72-hour limit is included. | q1 | no | Client cancellation rule. |
| M8 | If a booking is cancelled at least 24 hours and less than 72 hours before pickup, refund 50 percent of the rental. The 24-hour limit is included; the 72-hour limit is excluded because it belongs to the full refund band. | q1 | no | Client cancellation rule. |
| M9 | If a club member cancels at least 24 hours and less than 72 hours before pickup, refund 80 percent of the rental instead of 50 percent. The 24-hour limit is included; the 72-hour limit is excluded because it belongs to the full refund band. Applies to cancellation messages that arrive after the change; messages that arrived before it are handled under the old 75 percent rate. | change | no | Client raised the club-member rate in the 24-to-72-hour band from 75 percent to 80 percent; the band boundaries and the non-member 50 percent rate (confirmed in q5) are unchanged. |
| M10 | If a booking is cancelled less than 24 hours before pickup, refund 0 percent of the rental. | q1 | no | Client cancellation rule. |
| M11 | When a booking is cancelled before pickup, refund the insurance in full together with the rental refund. | q1 | no | Client said insurance is always paid back in full when a booking is cancelled before pickup. |
| M12 | Round half a cent up, once, on the rental part of any refund. | q16 | no | Client rounding rule for unusual rental amounts. |
| M13 | The total refund for one booking is the rental refund plus the full insurance refund. | q17 | no | Client said rental and insurance are one refund. |
| M14 | If the total refund for one booking is above $200.00 (20000 cents), request approval in #pedal-approvals before cancelling or refunding; exactly $200.00 (20000 cents) does not need approval. | q2 | no | Client approval threshold; the limit is strictly above 20000 cents. |
| M15 | When a refund needs approval, post the request to #pedal-approvals with the amount, the message id as subject, and a summary, then set the message to with_person and wait for approval.decided. | q26 | no | Client said larger refunds wait for approval in #pedal-approvals. |
| M16 | If approval.decided is approved, cancel the booking, refund the total amount, reply to the customer, and set the message to closed. | q26 | no | Client said an approved large refund proceeds before cancelling. |
| M17 | If approval.decided is declined, refund nothing, cancel nothing, and leave the message set to with_person; it is not closed. | q36 | no | Client said a declined refund moves nothing and a person takes the case. |
| M18 | If no approval is needed, cancel the booking, refund the total amount, reply to the customer, and set the message to closed. | q1 | no | Client cancellation and refund rules. |
| M19 | A customer may move a booking once, free, if the request is made at least 24 hours before pickup; exactly 24 hours is allowed. | q19 | no | Client move rule. |
| M20 | A second move, or a move requested less than 24 hours before pickup, is refused: reply to the customer and set the message to closed. | q19 | no | Client move rule. |
| M21 | If the customer asks to move a booking but does not give the new pickup time, ask the customer for the new pickup time and set the message to waiting; take no other action until it is provided. | default | **DEFAULT** | The app cannot move a booking without a new pickup time; it moves no money and asks the customer. |
| M22 | When a message is fully dealt with, send the reply and set the message to closed. | q45 | no | Client closing rule. |
| M23 | A bike is late only if it is back more than one hour after its due time; a bike back within one hour, including exactly one hour, is not late. Applies to bikes returned after the change; bikes returned before it are judged with the old two-hour grace. | change | no | Client lowered the late grace period from two hours to one hour; the one-hour limit stays included in the no-fee band. |
| M24 | If the depot was closed at the due time, the bike gets no late fee. | q15 | no | Client depot closure rule. |
| M25 | The nightly late-fee run processes the date from schedule.nightly and every bike still out after its due time returned by rentals_list_overdue. | brief | no | Client said every night it should charge for bikes that are late. |
| M26 | For a city bike, the late fee is $12.00 (1200 cents) for every started 24 hours after the due time. | q48 | no | Client late fee rate. |
| M27 | For an e-bike, the late fee is $24.00 (2400 cents) for every started 24 hours after the due time. | q11 | no | Client said e-bikes pay double the late fee. |
| M28 | Club membership does not change the late fee. | q51 | no | Client said club members pay the same late fee. |
| M29 | Started 24-hour blocks are counted from the due time, not from the end of the two-hour grace period. | q23 | no | Client said blocks count from due time. |
| M30 | The late fee for one booking is never above three times the bike's daily rate; the cap is included. | q41 | no | Client cap rule. |
| M31 | Each night, charge only the missing amount up to today's total allowed fee: total allowed minus fees already charged; if nothing is missing, charge nothing. | q13 | no | Client said to charge only what is missing up to today's total. |
| M32 | The nightly run skips any bike still inside the one-hour grace period. Applies to nightly runs from the change onward. | change | no | The nightly skip follows the grace period, which the client lowered to one hour. |

## Work

### message.received

Process a customer cancellation or move message

1. Call inbox_get_message with the message_id.
1. If the text reports an accident, an injury, or a stolen bike, call inbox_set_status to with_person and stop.
1. Read the booking number from the text; if none is present, call inbox_reply asking for the booking number, call inbox_set_status to waiting, and stop.
1. Call rentals_get_booking with the booking number.
1. If the booking status is cancelled, call inbox_reply saying so, call inbox_set_status to closed, and stop.
1. If the pickup time has passed, call inbox_reply saying so, call inbox_set_status to closed, and stop.
1. If the customer asks to cancel: compute hours before pickup; apply 100 percent if 72 hours or more, 50 percent if at least 24 and less than 72 hours, 80 percent for a club member in that band, and 0 percent if less than 24 hours; round the rental part half a cent up once; add the full insurance; if the total is above 20000 cents call chat_request_approval to #pedal-approvals and set the message to with_person, otherwise call rentals_cancel, call billing_refund with the total, call inbox_reply with the result, and call inbox_set_status to closed.
1. If the customer asks to move: if no new pickup time is given, call inbox_reply asking for it and set the message to waiting; if the booking has already been moved once or the move is requested less than 24 hours before pickup, call inbox_reply refusing and set the message to closed; otherwise call rentals_move with the new time, call inbox_reply confirming, and call inbox_set_status to closed.

### schedule.nightly

Charge late fees for overdue bikes

1. Call rentals_list_overdue.
1. For each booking in the list: if depot_closed is true, skip.
1. Compute hours late from due_at to the run time; if hours late is one hour or less, skip.
1. Compute started 24-hour blocks as the ceiling of hours late divided by 24, counted from the due time.
1. Set the per-block fee to 1200 cents for a city bike or 2400 cents for an e-bike.
1. Compute the raw fee as blocks times the per-block fee.
1. Compute the cap as three times the bike's daily rate.
1. Compute the total allowed as the smaller of the raw fee and the cap.
1. Compute the missing amount as total allowed minus fees_charged_cents.
1. If the missing amount is greater than zero, call billing_charge_fee with the booking_id and amount equal to the missing amount; otherwise charge nothing.

### approval.decided

Act on an approval decision for a large refund

1. Match the event to the pending approval request by subject (message id) and use the stored booking_id and amount.
1. If the decision is approved, call rentals_cancel with the booking_id, call billing_refund with the booking_id and amount, call inbox_reply to the customer, and call inbox_set_status to closed.
1. If the decision is declined, call inbox_set_status to with_person; refund nothing, cancel nothing, and leave the message open.

## Changed in this version

Rules M9, M23, M32. Three parts of the order were checked against the answers. (1) Club-member refund in the 24-to-72-hour band rises from 75 to 80 percent: M9 rewritten, and the cancellation step of message.received updated; the non-member 50 percent rate is confirmed unchanged (q5). (2) The approval threshold stays at $200.00 (20000 cents): the client said 'above $150', but both answers state that exactly $150 does not need approval and that only refunds above $200 in total for one booking wait for approval in #pedal-approvals, so M14, M15 and refund_approval_threshold_cents are left as they are. (3) The late grace period drops from two hours to one hour: M23 and M32 rewritten and the nightly skip step updated; q3 confirms the 24-hour blocks still count from the due time, not from the end of the grace period, so M29 is unchanged, and the cap stays at three times the daily rate (M30) because no answer changed it. All other rules, the approval.decided work, and the declined-refund behaviour (q6) are untouched. The change applies to work that arrives after it; work already started finishes under the old rules.
