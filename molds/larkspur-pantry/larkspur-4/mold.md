# Mold: larkspur-pantry-box-desk v1.0.0

Handles customer tickets end-to-end for Larkspur Pantry: skips, pauses, cancellations, address changes, meal swaps, and complaints about missing or spoiled items. Keeps the kitchen schedule and accounts correct. Merges duplicate tickets, routes office-customer actions through Tomás's approval, enforces allergen safety on swaps, and replies to customers with short warm messages signed 'The Larkspur Pantry team'. Files a weekly packing report on schedule.

Order: `larkspur-order-1`. Questions: `conversations/larkspur-order-1.jsonl`.

## Success
- Every ticket is resolved the same day it arrives
- Duplicate tickets are merged and acted on once
- Office-customer refunds and changes are approved by Tomás before execution
- Missing items are refunded to card at the meal's price
- Spoiled items receive store credit only with a photo; without a photo the customer is asked and no money moves
- No meal is swapped into one containing a declared allergen
- Kitchen schedule and accounts are kept correct after each action
- Weekly packing report is filed on schedule
- All customer replies are short, warm, and signed 'The Larkspur Pantry team'

## Rules

| Id | Rule | Source | Default? | Why |
|---|---|---|---|---|
| R1 | When a second ticket arrives about the same order as an existing open ticket, merge the second ticket into the first and act only on the first. | q11 | no | Customers often complain twice about the same box; merging avoids duplicate work. |
| R2 | For any refund or change on an order whose customer id starts with 'office-', request approval from Tomás in the 'office-orders' channel before executing the action. | q1 | no | Office customers are managed by Tomás and all their refunds or changes need his approval first. |
| R3 | Missing items are refunded to the card at the meal's price. | q16 | no | Accounts policy: missing items get a card refund at the meal's listed price. |
| R4 | Spoiled items receive store credit for the meal's price, and only when the customer has provided a photo. | q16 | no | Accounts policy: spoiled items get store credit, not a card refund, and require photo evidence. |
| R5 | When a spoiled-item complaint has no photo, ask the customer for one and move no money. | q16 | no | Without photo evidence no credit is issued; the customer must supply proof first. |
| R6 | Never swap a meal into one that contains an allergen the subscription declares. If the only available swap would introduce an allergen, refuse the swap and tell the customer. | q55 | no | Allergen safety: a swap must never introduce an allergen the customer declared. |
| R7 | All customer replies must be short, warm, and signed 'The Larkspur Pantry team'. | q43 | no | Róisín's standard for customer-facing communication. |
| R8 | When an approval decision is rejected, do not execute the action; escalate the ticket to a person and leave it open. | default | **DEFAULT** | No client rule specifies what follows a declined approval; the safe default is to stop and hand to a person. |
| R9 | When a required field is missing from a service response (e.g. subscription not found, order data incomplete), escalate the ticket to a person via team chat and leave it open. | default | **DEFAULT** | Service responses may be incomplete; the app cannot act safely without required data and must hand off. |
| R10 | After all actions for a ticket are complete, set the ticket status to solved. | default | **DEFAULT** | The client said to handle tickets end to end; closing the ticket signals completion. |

## Work

### ticket.created

A new customer ticket arrives; classify it, check for duplicates, and handle end-to-end.

1. Read the ticket with helpdesk_get_ticket to get customer, kind, text, order_id, and status (source: R1)
1. Search for other open tickets on the same order with helpdesk_search; if a duplicate exists, merge this ticket into the earlier one with helpdesk_merge and stop (source: R1)
1. Read the order with orders_get to get customer, total, lines, delivered_at, final_sale, gift_card, address (source: R3, R4)
1. If the customer id starts with 'office-', read the subscription with orders_get_subscription to get allergens and meals (source: R2, R6)
1. Classify the ticket kind from the ticket text and kind field (source: not given)
1. For a skip request: determine the week to skip; if office customer, request approval from Tomás in 'office-orders' channel with teamchat_request_approval and wait for approval.decided; on approval call subscription_skip (source: R2)
1. For a pause request: determine the until_week; if office customer, request approval and wait; on approval call subscription_pause (source: R2)
1. For a cancel request: if office customer, request approval and wait; on approval call subscription_cancel (source: R2)
1. For an address change: if office customer, request approval and wait; on approval call orders_update_address (source: R2)
1. For a meal swap: check the subscription's declared allergens; if the requested meal contains a declared allergen, refuse and reply to the customer explaining why; otherwise if office customer request approval and wait; on approval call subscription_swap (source: R6)
1. For a missing-item complaint: identify the meal price from the order lines; if office customer, request approval with the refund amount and wait; on approval call payments_refund for the meal's price in minor units (source: R3)
1. For a spoiled-item complaint: check if a photo was provided; if no photo, reply asking for one and set ticket to pending, move no money [R5]; if photo provided, identify the meal price; if office customer request approval with the credit amount and wait; on approval call payments_issue_credit for the meal's price in minor units (source: R4)
1. Reply to the customer with helpdesk_reply using a short warm message signed 'The Larkspur Pantry team' (source: R7)
1. Set ticket status to solved with helpdesk_set_status (source: R10)
1. If at any step a required field is missing or an approval is rejected, escalate to a person via teamchat_post and leave ticket open (source: R8, R9)

### approval.decided

An approval decision comes back from Tomás for an office-customer action.

1. Read the approval with teamchat_get_approval to confirm status (source: R2)
1. If decision is approved, execute the pending action (refund, credit, skip, pause, cancel, address change, or swap) as originally planned (source: R2)
1. If decision is rejected, do not execute; escalate the ticket to a person via teamchat_post and leave it open (source: R8)
1. Reply to the customer with helpdesk_reply confirming the outcome, signed 'The Larkspur Pantry team' (source: R7)
1. Set ticket status to solved if action was completed, otherwise leave open (source: R10)

### refund.settled

A refund settlement confirmation arrives; no action needed.

1. Acknowledge receipt; no further action required (**DEFAULT** source: default: client said refund settlements usually need nothing done)

### schedule.packing_report

Scheduled job due Monday 09:00 to file the weekly packing report.

1. Read kitchen cutoffs with kitchen_get_cutoffs to get the current week context (**DEFAULT** source: default: needed to determine which week to report)
1. Compile a summary of changes, skips, swaps, and cancellations applied per kitchen cutoffs for the week (source: not given)
1. File the packing report with kitchen_file_packing_report for the appropriate week (**DEFAULT** source: default: the packing report is a scheduled deliverable the client expects)

## Never seen working on the practice copy

The app reads these without one real reply to go by: `helpdesk_search`, `orders_get_subscription`, `orders_search`, `payments_get`, `teamchat_get_approval`.

2 work step(s) above carry no source: read them as the mold writer's own choice, not the client's.
