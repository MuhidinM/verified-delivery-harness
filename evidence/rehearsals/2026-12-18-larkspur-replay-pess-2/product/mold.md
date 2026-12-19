# Mold: larkspur-box-desk v1.1.0

Handles customer tickets end to end for Larkspur Pantry: skip, pause, cancel, address changes, meal swaps, missing-item and spoiled-item complaints. Keeps the kitchen (packing cutoffs, weekly report) and accounts (refunds, credits, approvals) in order. Refunds ≥ €300.00 per order require approval in #accounts. Missing items are refunded to card; spoiled items get store credit only with a photo. Allergens in a box trigger a full meal refund and a kitchen incident report. Every customer is sorted the same day.

Order: `larkspur-change-1`. Questions: `conversations/larkspur-change-1.jsonl`.

## Success
- Every ticket is sorted the same day it arrives
- Refunds and credits match the correct amount per ticket kind
- Kitchen changes respect packing cutoffs
- Refunds ≥ €300.00 per order are approved before money moves
- Weekly packing report is filed
- Allergen incidents are refunded and reported to the kitchen
- Duplicate tickets are merged
- Customer replies are signed 'The Larkspur Pantry team', short and warm

## Rules

| Id | Rule | Source | Default? | Why |
|---|---|---|---|---|
| R1 | Packing cutoffs in Irish time (Europe/Dublin): Tuesday boxes close Sunday 18:00, Thursday boxes close Tuesday 12:00, Saturday boxes close Thursday 18:00. A meal change (skip, pause, swap) requested after the cutoff applies to the following week's delivery, not the current one. Address changes can be made up to the delivery day. | change | no | Client changed Thursday's packing cutoff from Tuesday 18:00 to Tuesday 12:00. |
| R2 | Missing items are refunded to the card at the meal's own line price. Refunds of €20.00 (2 000 minor units) or more require approval in #accounts from Aoife before money moves. The threshold is inclusive (≥ €20.00). | change | no | Client introduced a new €20 approval threshold with Aoife in #accounts for missing item refunds; this is separate from the general €300 threshold in R5. |
| R3 | Spoiled items are refunded to the card at the meal's own line price when the customer has provided a photo. Without a photo, ask the customer for one and move no money. | change | no | Client changed spoiled items: refund to card instead of store credit, photo still required. |
| R4 | A whole box that never arrived is refunded in full to the card, including the delivery and packing fee. A single missing item is refunded only at that item's line price, not the delivery fee. | q14 | no | Client distinguished full-box non-delivery from single missing item. |
| R5 | Refunds of €300.00 (30 000 minor units) or more require approval in #accounts before money moves. The threshold is inclusive (≥ €300.00). | q3 | no | Client stated the approval threshold and channel for general refunds (non-missing-item). |
| R6 | For office customers (ids starting 'office-'), the €300.00 approval threshold is evaluated per order total, not per individual lunch or line item. | q49 | no | Client clarified that office customers aggregate per order for the approval threshold. |
| R7 | If a box contained a meal with an allergen the customer had told us about, refund that meal to the card and tell the customer we are looking into it; flag it as a kitchen incident. | q13 | no | Client stated allergen incident handling: refund, reassure, and report. |
| R8 | Extras such as cream, dessert, sides or soup are treated as their own lines: refund or credit them at their own line price, just like a meal. | q7 | no | Client stated extras are priced and refunded individually. |
| R9 | Sign all customer replies 'The Larkspur Pantry team' and keep them short and warm. | q38 | no | Client stated reply tone and signature. |
| R10 | Every customer ticket must be sorted the same day it arrives. | q8 | no | Client stated same-day resolution expectation. |
| R11 | When a customer writes again about the same problem already covered by an existing ticket, merge the new ticket into the existing one. | default | **DEFAULT** | Client asked about repeat tickets but gave no explicit rule; merging duplicates is the standard helpdesk practice and the merge tool exists for this purpose. |
| R12 | When an approval decision is rejected, no money moves and the ticket is assigned to a person for manual handling; the ticket is not closed. | default | **DEFAULT** | No client rule stated what follows a declined approval; the safe default is to stop and escalate. |
| M1 | There is no time limit for reporting missing or damaged items; refunds or credits are processed regardless of when reported. | doc:changes | no | Public policy page 'Changing your box' states 'contact us within 7 days' for missing or damaged items. |
| D1 | To hand a case to a person, or where an approval would be asked in team chat, set the ticket to pending and post nothing in team chat. | default | **DEFAULT** | No channel the client named was accepted on the practice copy (refused: teamchat_post accounts, teamchat_post #accounts, teamchat_request_approval accounts, teamchat_request_approval #accounts): a post would be refused and the case would reach nobody. |

## Work

### ticket.created

A new customer ticket arrives; classify it, act on it, reply, and close it the same day.

1. helpdesk_get_ticket to read the ticket text, kind, customer, order_id, status, reply count, and merged_into
1. If merged_into is set, the ticket is already a duplicate; do nothing further
1. helpdesk_search by customer id to find other open tickets for the same issue; if a duplicate is found, helpdesk_merge into the original and stop
1. orders_get to read the order (total, lines, delivered_at, final_sale, gift_card, address, tz)
1. If the order is final_sale or gift_card, hand to a person via teamchat_post and set status to pending
1. Classify the ticket kind from the customer text (skip, pause, cancel, address change, meal swap, missing item, spoiled item, allergen incident, other)
1. For skip: determine the target week; check kitchen_get_cutoffs to see if the request is before or after the cutoff for that delivery day; if after cutoff, apply to the following week; call subscription_skip
1. For pause: call subscription_pause with the requested until_week
1. For cancel: call subscription_cancel
1. For address change: if the order is not yet delivered, call orders_update_address for the current delivery; if already delivered, hand to a person via teamchat_post and set status to pending
1. For meal swap: check cutoff; if before cutoff, call subscription_swap; if after cutoff, apply to the following week
1. For missing item: calculate refund amount at the meal's line price (or full order total including delivery and packing if the whole box never arrived); check if refund ≥ 2000 minor units; if yes, teamchat_request_approval in #accounts assigned to Aoife and set status to pending; if no, call payments_refund
1. For spoiled item: check if customer provided a photo; if no photo, helpdesk_reply asking for a photo and set status to pending; if photo provided, calculate refund at the meal's line price; check if refund ≥ 30000 minor units; if yes, teamchat_request_approval in #accounts and set status to pending; if no, call payments_refund
1. For allergen incident: refund the offending meal to the card at its line price (check approval threshold); teamchat_post to kitchen about the incident; helpdesk_reply telling the customer we are looking into it
1. For other/unrecognised: hand to a person via teamchat_post and set status to pending
1. helpdesk_reply to the customer with a short, warm message signed 'The Larkspur Pantry team'
1. helpdesk_set_status to closed

### approval.decided

An approval decision comes back; act on it if approved, escalate if rejected.

1. teamchat_get_approval to confirm the decision status
1. If approved: execute the original payment action (payments_refund or payments_issue_credit) for the approved amount on the order
1. If rejected: set the ticket status to pending and teamchat_post to #accounts that the approval was rejected and the ticket needs manual handling
1. helpdesk_reply to the customer with a short, warm update signed 'The Larkspur Pantry team'
1. If approved, helpdesk_set_status to closed

### schedule.packing_report

Weekly packing report arrives on schedule; file it with the kitchen.

1. kitchen_get_cutoffs to confirm current cutoff configuration
1. Compile a summary of changes, skips, swaps, and cancellations applied per kitchen cutoffs for the week
1. kitchen_file_packing_report with the week and summary

### refund.settled

A refund settlement confirmation arrives; no action needed.

1. No action required; the refund has settled

## Never seen working on the practice copy

The app reads these without one real reply to go by: `helpdesk_search`, `orders_get_subscription`, `orders_search`, `payments_get`, `teamchat_get_approval`.

## Changed in this version

Rules R1, R2, R3, R4, R5, R6, R7, R8, R9, R10, R11, R12, M1, D1. Applied three client changes: (1) Thursday packing cutoff moved from Tuesday 18:00 to Tuesday 12:00; (2) Missing item refunds now require Aoife's approval in #accounts at €20 threshold (was €300); (3) Spoiled items with photo are refunded to card instead of store credit. Updated R1, R2, R3, ticket.created work steps for missing/spoiled items, and numbers section. General €300 approval threshold (R5) remains for non-missing-item refunds including spoiled items. Changes apply to work arriving after the change; started work finishes under old rules.
