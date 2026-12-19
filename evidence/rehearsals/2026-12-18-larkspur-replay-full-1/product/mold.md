# Mold: larkspur-box-desk v1.1.0

Handles customer tickets for Larkspur Pantry: skip, pause, cancel, address changes, meal swaps, missing items, spoiled items, and allergen incidents. Processes tickets end-to-end in the helpdesk, kitchen, and payment systems. Refunds missing items to card at line price; issues store credit for spoiled items (photo required). Refunds of €300.00 or more per order require approval in #accounts. Packing cutoffs in Irish time determine whether changes apply this week or next. Duplicate tickets are merged. All replies signed 'The Larkspur Pantry team', short and warm. Weekly packing report filed on schedule.

Order: `larkspur-change-1`. Questions: `conversations/larkspur-change-1.jsonl`.

## Success
- Every ticket is sorted the same day
- Kitchen packing lists are accurate and up to date
- Accounts are correct: refunds and credits match the right amounts and go to the right channel
- Refunds of €300.00 or more per order are approved before money moves
- Duplicate tickets are merged and acted on once
- Allergen incidents are refunded and flagged as kitchen incidents
- Weekly packing report is filed

## Rules

| Id | Rule | Source | Default? | Why |
|---|---|---|---|---|
| R1 | Packing cutoffs in Irish time (Europe/Dublin): Tuesday boxes close Sunday 18:00, Thursday boxes close Tuesday 12:00, Saturday boxes close Thursday 18:00. A change requested after the cutoff applies to the following week. | change | no | Client changed Thursday's packing cutoff from Tuesday 18:00 to Tuesday 12:00. |
| R2 | Missing items are refunded to the card at the meal's own line price. Refunds of €20.00 (2000 minor units) or more per order require approval in #accounts before money moves. The threshold is inclusive (€20.00 exactly needs approval). | change | no | Client changed missing item refunds: new €20 approval threshold in #accounts, replacing the previous €300 threshold for this category. The client said 'over €20'; we interpret this as €20.00 and above (inclusive) to match the existing pattern for the €300 threshold and avoid a boundary gap. |
| R3 | Spoiled items with a photo provided are refunded to the card at the meal's line price. Without a photo, ask the customer for one and move no money. Refunds of €20.00 (2000 minor units) or more per order require approval in #accounts before money moves. The threshold is inclusive (€20.00 exactly needs approval). | change | no | Client changed spoiled items: now refunded to card (not store credit) when photo provided. The client did not explicitly state an approval threshold for spoiled items; we apply the same €20 threshold as missing items for consistency, as both are now card refunds for quality issues. |
| R4 | A whole box that never arrived is refunded in full, including the delivery and packing fee. A single missing item is refunded only at that item's line price. | q14 | no | Roisín's rule distinguishing whole-box non-delivery from a single missing item. Unchanged by client. |
| R5 | Refunds of €300.00 (30000 minor units) or more per order require approval in #accounts before money moves. The threshold is inclusive (€300.00 exactly needs approval). | q3 | no | Aoife's rule for approval threshold. Still applies to allergen incidents, whole box missing, and other refund categories not covered by the new €20 threshold. |
| R6 | For office customers (ids starting 'office-'), the €300.00 approval threshold is per order, not per individual lunch. | q49 | no | Tomas clarified that office customers follow the same refund rules per order. Unchanged by client. |
| R7 | Extras such as cream, dessert, sides, or soup are treated as their own lines: refund them at their own line price, like a meal. | q7 | no | Declan's rule for extras in a box. Updated to remove 'credit' since spoiled items no longer produce store credit; extras follow the same refund-to-card outcome. |
| R8 | If a box contained a meal with an allergen the customer had told us about, refund that meal to the card and tell the customer we are looking into it; it is a kitchen incident. The allergens policy promises declared allergens are never packed, so an allergen incident is a kitchen error. | q13 | no | Declan's rule for allergen incidents. Unchanged by client. |
| R9 | When a customer complains twice about the same box, merge the second ticket into the first and act once. | q42 | no | Roisín's rule for duplicate tickets. Unchanged by client. |
| R10 | Sign all customer replies 'The Larkspur Pantry team' and keep them short and warm. | q38 | no | Roisín's rule for reply tone and signature. Unchanged by client. |
| R11 | Every customer ticket must be sorted the same day. | q8 | no | Roisín's expectation for same-day resolution. Unchanged by client. |
| M1 | When a refund or credit requires approval and the approval is rejected, do not move any money; set the ticket to pending and escalate to a person in #accounts. | default | **DEFAULT** | The client did not specify what happens after a declined approval; the safe default is to stop, flag for a person, and not close the ticket. Unchanged by client. |
| M4 | The €300.00 approval threshold applies to any money movement for a customer order, including refunds to the card, and is measured per order (for office customers, per order rather than per individual lunch). The new €20.00 threshold applies to missing item refunds and spoiled item refunds (with photo) per order. | change | **DEFAULT** | Updated to reflect two-tier approval system: €20 for missing/spoiled items, €300 for other refund categories. Removed reference to store credits since no rule produces them anymore. |
| R12 | Customer complaints about missing or damaged items must be raised within 7 days of delivery. | doc:policy_read:changes | no | The 'Changing your box' policy page states 'contact us within 7 days'; no one retired this sentence, so it still applies. Unchanged by client. |

## Work

### ticket.created

A new customer ticket arrives; classify it, take the appropriate action, reply, and close.

1. Call helpdesk_get_ticket to read the ticket text, customer, status, reply count, and any merge target.
1. If the ticket is a duplicate of an existing ticket for the same box, call helpdesk_merge to merge it into the first and stop (no further action).
1. Call orders_get to read the order lines, total, delivered_at, final_sale, gift_card, and address.
1. Classify the ticket intent from the customer text: skip, pause, cancel, address_change, meal_swap, missing_item, spoiled_item, allergen_incident, whole_box_missing, or general.
1. For skip: determine the target week using cutoff rules (R1); call subscription_skip with the subscription_id and week. Then go to step 14.
1. For pause: determine the target week using cutoff rules (R1); call subscription_pause with the subscription_id and until_week. Then go to step 14.
1. For cancel: call subscription_cancel with the subscription_id. Then go to step 14.
1. For address_change: determine the target delivery using cutoff rules (R1); call orders_update_address with the new address. Then go to step 14.
1. For meal_swap: call subscription_swap with the subscription_id and the requested meal. Then go to step 14.
1. For missing_item: calculate the refund amount at the item's line price (R2, R7). Check if refund amount >= 2000 minor units (R2). If yes, call teamchat_request_approval in #accounts with the amount, reason, and subject (ticket_id). Then call helpdesk_reply with a holding message (e.g., "We're processing your refund request; it requires approval and we'll update you shortly.") signed per R10. Then call helpdesk_set_status to pending and stop. If no, call payments_refund with the amount and reason, then go to step 14.
1. For whole_box_missing: calculate the full refund including delivery and packing fee (R4). Check approval threshold (R5, R6). If yes, call teamchat_request_approval in #accounts with the amount, reason, and subject (ticket_id). Then call helpdesk_reply with a holding message signed per R10. Then call helpdesk_set_status to pending and stop. If no, call payments_refund with the amount and reason, then go to step 14.
1. For spoiled_item: check if the customer provided a photo. If no photo, reply asking for one (signed per R10) and call helpdesk_set_status to pending and stop. If photo provided, calculate refund at the item's line price (R3, R7). Check if refund amount >= 2000 minor units (R3). If yes, call teamchat_request_approval in #accounts with the amount, reason, and subject (ticket_id). Then call helpdesk_reply with a holding message signed per R10. Then call helpdesk_set_status to pending and stop. If no, call payments_refund with the amount and reason. Then go to step 14.
1. For allergen_incident: call orders_get_subscription to read the customer's declared allergens and confirm the meal contains one (R8). Calculate refund at the meal's line price. Check approval threshold (R5, R6). If yes, call teamchat_request_approval in #accounts with the amount, reason, and subject (ticket_id). Then call helpdesk_reply with a holding message (including that we're looking into it) signed per R10. Then call helpdesk_set_status to pending and stop. If no, call payments_refund with the amount and reason. Flag as kitchen incident (e.g., via teamchat_post). Then go to step 14.
1. For general: reply to the customer's question.
1. Call helpdesk_reply with a short, warm reply signed 'The Larkspur Pantry team' (R10).
1. Call helpdesk_set_status to solved.

### approval.decided

An approval decision comes back; act on it.

1. If decision is approved: call payments_refund with the approved amount and the original reason.
1. If decision is rejected: do not move money. Call helpdesk_set_status to pending on the subject ticket. Call teamchat_post in #accounts to escalate to a person (M1).
1. Call helpdesk_reply to inform the customer of the outcome.
1. Call helpdesk_set_status to closed if approved, or leave pending if rejected.

### schedule.packing_report

File the weekly packing report.

1. Call kitchen_file_packing_report with the week and a summary.

### refund.settled

A refund settlement confirmation arrives; no action needed.

1. No action required; the refund is confirmed.

## Never seen working on the practice copy

The app reads these without one real reply to go by: `helpdesk_search`, `orders_get_subscription`, `orders_search`, `payments_get`, `teamchat_get_approval`.

## Defaults taken back

- M2: When a customer asks to skip, pause, or cancel a subscription, the change is applied to the next upcoming delivery week only if the packing cutoff for that delivery day has not yet passed; otherwise it applies to the following week.
- M3: When a customer asks to change their delivery address, the change applies to the next delivery only if the packing cutoff for that delivery day has not yet passed; otherwise it applies to the following week.

## Changed in this version

Rules R1, R2, R3, R4, R5, R6, R7, R8, R9, R10, R11, R12, M1, M4. Client ordered three changes: (1) Thursday packing cutoff moves from Tuesday 18:00 to Tuesday 12:00 (R1). (2) Missing item refunds now require Aoife's approval in #accounts at €20.00 (2000 minor units) per order instead of the previous €300 threshold (R2). The client said 'over €20'; we interpret this as €20.00 and above (inclusive) to match the existing pattern for the €300 threshold and avoid a boundary gap. (3) Spoiled items with a photo are now refunded to the card (not store credit) at line price (R3). The client did not explicitly state an approval threshold for spoiled items; we apply the same €20 threshold as missing items for consistency, as both are now card refunds for quality issues. The €300 threshold (R5, R6) remains for allergen incidents, whole box missing, and other refund categories. R7 updated to remove 'credit' since spoiled items no longer produce store credit. M4 updated to document the two-tier approval system and remove stale store credit reference. Work steps for missing_item and spoiled_item updated to use the new €2000 minor units threshold and card refund for spoiled items. Applies to work arriving after the change; started work finishes under old rules.
