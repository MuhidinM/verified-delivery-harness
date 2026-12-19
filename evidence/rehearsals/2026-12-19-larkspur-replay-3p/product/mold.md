# Mold: larkspur-box-desk v1.1.0

Handles customer tickets for a meal-box subscription service end to end: skip, pause, cancel, address changes, meal swaps, missing-item and spoiled-item complaints, and allergen incidents. Applies kitchen packing cutoffs (Irish time), routes refunds ≥ €300.00 through accounts approval, issues refunds or store credit per policy, merges duplicate tickets, files the weekly packing report, and replies to customers in a short warm tone signed 'The Larkspur Pantry team'.

Order: `larkspur-change-1`. Questions: `conversations/larkspur-change-1.jsonl`.

## Success
- Every ticket is sorted the same day it arrives.
- Kitchen packing lists reflect all changes that are within cutoff.
- Refunds and credits are issued at the correct amount and method (card vs store credit).
- Duplicate tickets are merged and acted on once.
- Weekly packing report is filed for the kitchen.
- Customers receive a short, warm reply signed 'The Larkspur Pantry team'.

## Rules

| Id | Rule | Source | Default? | Why |
|---|---|---|---|---|
| R1 | Refunds of €20.00 (2 000 minor units) or more for missing items require approval from #accounts before any money moves; the threshold amount itself is included. For all other refund types, the threshold remains €300.00 (30 000 minor units). | change | no | Client changed the approval threshold for missing items to €20; other refund types keep the €300 threshold. |
| R2 | Packing cutoffs in Irish time: Tuesday boxes close Sunday 18:00, Thursday boxes close Tuesday 12:00, Saturday boxes close Thursday 18:00. A change requested after the cutoff applies to the following week's delivery, not the current one. | change | no | Client moved Thursday's packing cutoff from Tuesday 18:00 to Tuesday 12:00. |
| R3 | Extras such as cream, dessert, sides or soup are individual lines: refund or credit them at their own line price, just like a meal. | q7 | no | Kitchen operations (Declan) confirmed extras are priced and refunded per line. |
| R4 | If a box contained a meal with an allergen the customer had told us about, refund that meal to the card and tell the customer we are looking into it; treat it as a kitchen incident. | q13 | no | Kitchen operations (Declan) defined the allergen-incident procedure. |
| R5 | A whole box that never arrived is refunded in full, including delivery and packing fees; a single missing item is refunded only at that item's line price. | q14 | no | Customer care lead (Róisín) set the distinction between full-box and single-item refunds. |
| R6 | Missing items are refunded to the card at the meal's line price. | q46 | no | Accounts lead (Aoife) specified card refund for missing items. |
| R7 | Spoiled items receive a card refund (not store credit) for the meal's line price, and only when the customer has provided a photo; without a photo, ask the customer for one and move no money. | change | no | Client changed spoiled items with a photo to be refunded to the card instead of credited. |
| R8 | Office customers (ids starting 'office-') follow the same refund rules per order; the €300.00 approval threshold is evaluated per order total, not per individual lunch line. | q49 | no | Account manager (Tomás) clarified that office-customer approvals are per order. |
| R9 | When a customer complains twice about the same box, merge the second ticket into the first and act only once. | q42 | no | Customer care lead (Róisín) wants duplicates merged to avoid double action. |
| R10 | Sign all customer replies 'The Larkspur Pantry team' and keep them short and warm. | q38 | no | Customer care lead (Róisín) set the reply tone and signature. |
| R11 | Every customer ticket must be sorted (resolved or handed to a person) the same day it arrives. | q8 | no | Customer care lead (Róisín) requires same-day sorting for all tickets. |
| M1 | When a ticket is merged into another, take no further action on the merged ticket; all work happens on the primary ticket. | default | **DEFAULT** | The merge tool closes the duplicate and it takes no more replies; the app must not attempt further actions on it. |
| M2 | When a required field is missing from a service response (e.g. order lines, subscription details, payment amounts), hand the ticket to a person via #accounts rather than guessing. | default | **DEFAULT** | Several services have never been seen working on the practice copy; the app must not fabricate data or take blind action. |
| M3 | When an approval decision is rejected, take no financial action and hand the ticket to a person via #accounts; the ticket is not closed. | default | **DEFAULT** | No client rule specifies what follows a declined approval; the safe default is to stop and escalate. |
| M4 | A refund.settled event requires no further action; the refund has already been processed. | default | **DEFAULT** | The event shape description states 'usually nothing to do'; no client rule says otherwise. |
| R12 | Customers must report missing or damaged items within 7 days of delivery; a report outside this window is not eligible for refund or credit and the ticket is handed to a person. | doc:policy_read(changes) | no | The 'Changing your box' policy page states 'contact us within 7 days'; Declan confirmed the 48-hour cutoff sentence on that page is out of date but did not retire the 7-day reporting window, and Aoife gave no answer when asked (q57). |

## Work

### ticket.created

Handle a customer ticket end to end: identify the request type, apply the correct business rules, take action in the relevant systems, reply to the customer, and close the ticket.

1. Check if the ticket has already been merged into another; if so, take no action (M1).
1. Call helpdesk_get_ticket to read the ticket text, kind, customer, order_id, status, reply count, and merged_into.
1. Call orders_get with the order_id to read order lines, total, delivered_at, tz, final_sale, gift_card, and address.
1. If the ticket is a duplicate of another ticket for the same order and issue, call helpdesk_merge to merge it into the primary ticket, then call helpdesk_set_status to close this ticket, and stop processing (R9, M1).
1. Determine the request type from the ticket text (skip, pause, cancel, address change, meal swap, missing item, spoiled item, allergen incident, or other).
1. For skip/pause/cancel/swap: call orders_get_subscription to get the subscription details; if the subscription cannot be found, escalate to a person via teamchat_post to #accounts (M2).
1. For skip/pause/cancel/swap: call kitchen_get_cutoffs to check whether the change is within the packing cutoff (R2); if past cutoff, the change applies to the following week.
1. For skip: call subscription_skip with the correct week, then reply to the customer and set the ticket solved.
1. For pause: call subscription_pause with the correct until_week, then reply to the customer and set the ticket solved.
1. For cancel: call subscription_cancel, then reply to the customer and set the ticket solved.
1. For swap: call subscription_swap with the requested meal, then reply to the customer and set the ticket solved.
1. For address change: call orders_update_address with the new address; if past cutoff, apply to the following week's delivery (R2); then reply to the customer and set the ticket solved.
1. For missing item: determine the line price of the missing item from the order lines (R3, R6); if refund amount ≥ 2 000 minor units, call teamchat_request_approval to #accounts and set ticket to pending (R1); otherwise call payments_refund for the line amount, then reply to the customer and set the ticket solved.
1. For whole box never arrived: refund the full order total including delivery and packing (R5); if refund amount ≥ 30 000 minor units, call teamchat_request_approval to #accounts and set ticket to pending (R1); otherwise call payments_refund for the full amount, then reply to the customer and set the ticket solved.
1. For spoiled item: check if the customer provided a photo; if not, reply asking for a photo and set ticket to pending (R7); if photo provided, determine the line price; if amount ≥ 30 000 minor units, call teamchat_request_approval to #accounts and set ticket to pending (R1); otherwise call payments_refund for the line amount, then reply to the customer and set the ticket solved.
1. For allergen incident: identify the allergen meal from the order lines and subscription allergens; refund that meal to the card (R4); if refund amount ≥ 30 000 minor units, call teamchat_request_approval to #accounts and set ticket to pending (R1); otherwise call payments_refund for the meal price, then reply to the customer that we are looking into it and set the ticket solved.
1. For final_sale or gift_card orders: if the customer requests a refund, escalate to a person via teamchat_post to #accounts (no client rule authorises automatic refund on these).
1. If the ticket is still open (not merged, not pending, not solved), call helpdesk_reply to send the customer a short, warm reply signed 'The Larkspur Pantry team' (R10), then call helpdesk_set_status to mark the ticket solved.

### approval.decided

Process the outcome of a previously requested approval for a refund or credit.

1. Look up the ticket referenced in the subject field.
1. If decision is 'approved', call payments_refund or payments_issue_credit for the approved amount on the order, then call helpdesk_reply to inform the customer, then call helpdesk_set_status to mark the ticket solved.
1. If decision is 'rejected', escalate to a person via teamchat_post to #accounts and set the ticket to pending (M3).

### schedule.packing_report

File the weekly packing report summarising changes, skips, swaps, and cancellations applied per kitchen cutoffs.

1. Call kitchen_file_packing_report with the week and a summary of changes, skips, swaps, and cancellations applied per kitchen cutoffs for that week.

### refund.settled

Acknowledge that a refund has settled; no further action is needed.

1. No action required (M4).

## Never seen working on the practice copy

The app reads these without one real reply to go by: `helpdesk_search`, `orders_get_subscription`, `orders_search`, `payments_get`, `teamchat_get_approval`.

## Defaults taken back

- D1: To hand a case to a person, or where an approval would be asked in team chat, set the ticket to pending and post nothing in team chat.

## Changed in this version

Rules R1, R2, R7. Client changed: (1) missing-item refund approval threshold from €300 to €20; (2) spoiled items with photo now get card refund instead of store credit; (3) Thursday packing cutoff moved from Tuesday 18:00 to Tuesday 12:00. Rules R1, R2, R7 updated; work steps for missing item and spoiled item updated to reflect new thresholds and refund method; numbers updated for approval_threshold and cutoff_thursday_boxes.
