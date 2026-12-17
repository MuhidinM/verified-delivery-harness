# Mold: pedalworks-rentals-desk v1.1.0

Process customer messages to cancel or move bike bookings with refunds per policy, escalate complex cases, and run a nightly job to charge late fees for overdue bikes with caps and grace periods.

Order: `pedal-change-1`. Questions: `conversations/pedal-change-1.jsonl`.

## Success
- Most customer messages are closed without human involvement
- No incorrect money movements (refunds or charges)

## Rules

| Id | Rule | Source | Default? | Why |
|---|---|---|---|---|
| P1 | Cancellation 72 hours or more before pickup: full rental refund. Exactly 72 hours counts as 72 hours or more. | q1 | no | Customer gets full rental back when cancelling early. |
| P2 | Cancellation from 24 hours up to 72 hours before pickup: half rental refund. | q1 | no | Customer gets half rental back in this window. |
| P3 | Cancellation less than 24 hours before pickup: no rental refund. | q1 | no | No rental refund for late cancellations. |
| P4 | Club members get 80% rental refund (instead of 50%) when cancelling between 24 and 72 hours before pickup. Otherwise same as non-members. Applies to cancellations handled after this change; a cancellation already in progress (for example one already sent for approval) keeps the old 75%. | change | no | Client raised the member mid-window refund from 75% to 80%; the 50% non-member rate, the 24/72-hour window and the 'otherwise same as non-members' part are unchanged. |
| P5 | Insurance is always refunded in full when a booking is cancelled before pickup, even within the last 24 hours. | q18 | no | Insurance is never kept back on pre-pickup cancellation. |
| P6 | Any message mentioning an accident, injury, or stolen bike must be set to with_person. Do not cancel, move, or refund anything. | q26 | no | Safety and theft incidents always require human review. |
| P7 | A customer may move a booking once, free, up to 24 hours before pickup (exactly 24 hours is allowed). A second move, or a move requested later than 24 hours before pickup, is refused: tell the customer and close the message. | q20 | no | One free move allowed if early enough; further moves are not permitted. |
| P8 | If a customer message does not contain a booking number we can find, ask the customer for it, set the message to waiting, and do nothing else. | q5 | no | Cannot act without a valid booking reference. |
| P9 | A refund above $150 (15,000 cents) total for one booking waits for approval in #pedal-approvals. Exactly $150 does not. Rental and insurance are combined into one refund amount. The booking is cancelled only after approval is granted. Applies to refund requests raised after this change; a refund already sent for approval before the change is decided and paid under the old rules. | change | no | Client lowered the approval threshold from $200 to $150. The threshold stays exclusive (exactly $150 does not need approval), rental and insurance stay combined, and cancellation still waits for approval. The clarifying question about the exactly-$150 boundary returned the pre-change rule text, so the existing exclusive convention is carried over. |
| P10 | If the booking is already cancelled or the pickup time has passed, there is nothing to do: reply to the customer and close the message, no refund. | q31 | no | No action possible on cancelled or past bookings. |
| P11 | Standard late fee: $12 (1,200 cents) for every started 24-hour block after the due time. The fee for one booking is never above three times the bike's daily rate. | q11 | no | Base late fee rate and cap for regular bikes. |
| P12 | E-bikes pay double the late fee: $24 (2,400 cents) for every started 24-hour block. The same cap (3x daily rate) applies. | q10 | no | E-bikes have a higher per-block fee. |
| P13 | One hour of grace after the due time. Return within one hour (or exactly one hour) costs nothing. After grace, 24-hour blocks count from the due time, not from the end of grace. Applies to nightly runs from the first run after this change. | change | no | Client cut the grace period from two hours to one. The inclusive boundary ('or exactly one hour') and the block-counting-from-due-time method are unchanged; the clarifying questions about the exactly-one-hour case went unanswered, so the old inclusive convention is kept. |
| P14 | If the depot was closed at the due time, the overdue list shows depot_closed. Those bikes get no late fee. | q13 | no | No late fee when depot closed at due time. |
| P27 | Bikes out more than 10 days are police work, but the nightly charge continues to run up to the cap. | q27 | no | Long overdue bikes still accrue fees to the cap. |
| P34 | Round half a cent up, once, on the rental part of a refund. | q34 | no | Rounding rule for fractional cents on rental refunds. |
| P37 | When a message is dealt with, send the reply and set it to closed. | q37 | no | Standard closure for processed messages. |
| P38 | Replies must be short and friendly, signed as Pedalworks, and state the rule in plain words. | q38 | no | Consistent customer communication style. |
| M1 | Detect accident, injury, or stolen bike by keywords in the message text (e.g., accident, injury, injured, hurt, crash, collision, stolen, theft, police). If found, apply P6. | default | **DEFAULT** | Client did not specify detection method; keyword match moves no money and escalates to a person. |
| M2 | Classify message intent: if text contains 'cancel' → cancellation; if contains 'move', 'change', 'reschedule', 'rebook' → move; if both or neither → ambiguous → set to with_person. | default | **DEFAULT** | Client did not specify parsing; ambiguous requests are escalated per 'pass difficult ones to us'. |
| M3 | For a move request without a new pickup time in the message, ask the customer for the new time, set message to waiting, and do nothing else. | default | **DEFAULT** | Cannot move without a target time; asking moves no money and waits for customer. |
| M4 | If a move request specifies a new pickup time but rentals_move fails (e.g., not available), refuse the move, tell the customer, and close the message. | default | **DEFAULT** | Client did not specify handling of unavailable slots; refusal moves no money and closes the message. |
| M5 | Messages not about cancellation or moving (e.g., complaints, questions, late return reports) are set to with_person with a reply that the team will follow up. | default | **DEFAULT** | Client said to pass difficult ones to us; these are outside the automated scope. |
| M6 | Nightly late fee calculation: fee_per_block = 1,200 cents (city) or 2,400 cents (e-bike). Cap = 3 * daily_rate_cents. If depot_closed at due_time → fee = 0. Blocks_due = 0 if now ≤ due_time + 1h, else ceil((now - due_time) / 24h). Blocks_charged = fees_charged_cents / fee_per_block (integer division). Additional_blocks = max(0, blocks_due - blocks_charged). Charge = min(additional_blocks * fee_per_block, cap - fees_charged_cents). If charge > 0, call billing_charge_fee. Applies to nightly runs from the first run after this change. | change | **DEFAULT** | Only the grace figure in this arithmetic changed (2h → 1h); every other step, rate, cap and ordering is as before. |
| M7 | Rental refund rounding: compute rental_refund_cents = rental_cents * percentage / 100. If the result has a fractional cent, round half up (0.5 → 1, else truncate). Apply once. Insurance refund is full insurance_cents with no rounding. | default | **DEFAULT** | Client said 'round half a cent up, once, on the rental part' but not the exact method; this implements standard half-up rounding. |
| M8 | On approval.decided with decision=declined: send reply that refund was declined, no money will be returned, and close the message. | default | **DEFAULT** | Client confirmed declined approval means no refund (q56), but did not give explicit closure steps; this closes the loop. |
| M9 | The nightly job runs at 02:00 as per the shift schedule. | brief | no | Brief specifies schedule.nightly payload at 02:00. |

## Work

### message.received

Process an incoming customer message to cancel or move a booking.

1. inbox_get_message(message_id) → get message text, status
1. If message.status != 'new' → stop (already handled)
1. Extract booking_id from message.text (pattern BK-XXX). If none → inbox_reply asking for booking number, inbox_set_status waiting, stop
1. rentals_get_booking(booking_id) → if not found → inbox_reply 'We couldn't find that booking. Please provide the correct booking number.', inbox_set_status waiting, stop
1. If booking.status == 'cancelled' or booking.pickup_at < now → inbox_reply per P10, inbox_set_status closed, stop
1. If message.text matches accident/injury/stolen keywords (M1) → inbox_set_status with_person, inbox_reply 'We've passed this to our team', stop
1. Classify intent (M2): cancel → go to cancellation flow; move → go to move flow; ambiguous → inbox_set_status with_person, inbox_reply 'We've passed this to our team', stop
1. Cancellation flow:
1.   hours_until_pickup = (booking.pickup_at - now) in hours
1.   If hours_until_pickup >= 72 → rental_pct = 100
1.   Else if hours_until_pickup >= 24 → rental_pct = 80 if booking.member else 50 (P4)
1.   Else → rental_pct = 0
1.   rental_refund_cents = round_half_up(booking.rental_cents * rental_pct / 100) per M7
1.   insurance_refund_cents = booking.insurance_cents (P5)
1.   total_refund_cents = rental_refund_cents + insurance_refund_cents
1.   If total_refund_cents > 15000 → chat_request_approval(channel='#pedal-approvals', amount=total_refund_cents, subject=message_id, summary='Refund request for {booking_id} cancellation, total ${total_refund_cents/100}'), inbox_note 'Awaiting approval', stop (P9)
1.   Else → billing_refund(booking_id, total_refund_cents), rentals_cancel(booking_id), inbox_reply confirmation per P38, inbox_set_status closed
1. Move flow:
1.   If booking.moves >= 1 → inbox_reply 'We cannot move this booking again', inbox_set_status closed, stop (P7)
1.   If hours_until_pickup < 24 → inbox_reply 'Too late to move', inbox_set_status closed, stop (P7)
1.   Extract new_pickup_at from message.text. If not found → inbox_reply 'Please provide the new pickup date and time', inbox_set_status waiting, stop (M3)
1.   rentals_move(booking_id, new_pickup_at) → if fails → inbox_reply 'That time is not available', inbox_set_status closed, stop (M4)
1.   Else → inbox_reply confirmation per P38, inbox_set_status closed

### approval.decided

Handle an approval decision for a large refund.

1. If decision == 'approved':
1.   inbox_get_message(subject) → get message_id
1.   Extract booking_id from message.text (pattern BK-XXX)
1.   rentals_get_booking(booking_id)
1.   billing_refund(booking_id, amount)
1.   rentals_cancel(booking_id)
1.   inbox_reply 'Your refund of ${amount/100} has been approved and processed. The booking is cancelled.', inbox_set_status closed
1. If decision == 'declined':
1.   inbox_get_message(subject) → get message_id
1.   inbox_reply 'Your refund request was declined. No refund will be issued.', inbox_set_status closed (M8)

### schedule.nightly

Run at 02:00 to charge late fees for overdue bikes.

1. rentals_list_overdue() → get overdue list with as_of timestamp
1. For each overdue booking in list:
1.   If booking.depot_closed == true → skip (P14)
1.   fee_per_block = 2400 if booking.bike_type == 'e-bike' else 1200 (P11, P12)
1.   cap = 3 * booking.daily_rate_cents (P11)
1.   If booking.fees_charged_cents >= cap → skip
1.   now = as_of timestamp from list
1.   due = booking.due_at
1.   If now <= due + 1h → blocks_due = 0 (P13)
1.   Else → blocks_due = ceil((now - due) / 24h) (P13: blocks count from due time)
1.   blocks_charged = booking.fees_charged_cents / fee_per_block (integer division)
1.   additional_blocks = max(0, blocks_due - blocks_charged)
1.   additional_fee = additional_blocks * fee_per_block
1.   charge = min(additional_fee, cap - booking.fees_charged_cents)
1.   If charge > 0 → billing_charge_fee(booking_id=booking.booking_id, amount=charge)

## Changed in this version

Rules P4, P9, P13, M6. Three client-ordered changes, nothing else touched. (1) Club-member refund in the 24–72 hour window: 75% → 80% (P4, and the cancellation flow in message.received). (2) Approval threshold: above $200 → above $150, still exclusive, still rental+insurance combined, still cancel only after approval (P9, numbers.approval_threshold_cents, and the cancellation flow in message.received). (3) Late grace: 2 hours → 1 hour, still inclusive and blocks still counted from the due time (P13, M6, numbers.grace_period_hours, and schedule.nightly). approval.decided is unchanged. Clarifying questions about the exactly-$150 boundary, the exactly-one-hour boundary, and refunds already awaiting approval went unanswered (question limit reached; q1 returned the pre-change rule text), so existing conventions carry over: thresholds are exclusive and grace is inclusive. Per the default, each altered rule applies to work arriving after the change; work already started (a refund request already sent for approval, a nightly run already begun) finishes under the old rules.
