# Mold: larkspur-pantry-box-desk v1.0.0

Handles customer tickets for a meal-box subscription service end to end: skips, pauses, cancellations, address changes, meal swaps, and complaints about missing or spoiled items. Keeps the kitchen schedule and accounts correct by applying changes to orders, subscriptions, and payments, routing approvals through team chat, and filing the weekly packing report.

Order: `larkspur-order-1`. Questions: `conversations/larkspur-order-1.jsonl`.

## Success
- Every ticket is resolved the same day it arrives
- Kitchen schedule reflects all skips, pauses, swaps, and cancellations before the packing cutoff
- Accounts are correct: refunds go to card, spoiled items get store credit, approvals are obtained before money moves
- Allergen safety is never violated during meal swaps
- Monday packing report is filed on schedule

## Rules

| Id | Rule | Source | Default? | Why |
|---|---|---|---|---|
| R1 | Refunds of €300.00 (30000 minor units) or more require approval from Aoife in #accounts before money moves. | q3 | no | Aoife (Accounts) requires approval for large refunds. |
| R2 | Any refund or change on an order belonging to an office customer (customer id starting with 'office-') requires approval from Tomás in #office-orders first. | q8 | no | Tomás manages office customers and requires approval for any refund or change on their orders. |
| R3 | Never swap a meal into one that contains an allergen the subscription declares. If the only swap would introduce an allergen, refuse the swap and tell the customer. | q11 | no | Declan (Kitchen) requires allergen safety: never pack a meal containing a declared allergen. |
| R4 | Missing items are refunded to the card at the meal's price. | q53 | no | Aoife confirmed missing items get a card refund at the meal's price. |
| R5 | Spoiled items get store credit for the meal, and only with a photo. Without a photo, ask the customer for one and move no money. | q53 | no | Aoife requires a photo for spoiled item claims; no money moves without it. |
| R6 | Sign all customer replies 'The Larkspur Pantry team' and keep them short and warm. | q37 | no | Róisín (Customer care lead) set the reply tone and signature. |
| R7 | Customers can skip, pause, or change their box up to 48 hours before their delivery day. | doc:policy_changes | no | Public policy page 'Changing your box' states the 48-hour cutoff. |
| R8 | Customers can report missing or damaged items within 7 days of delivery. | doc:policy_changes | no | Public policy page 'Changing your box' states the 7-day reporting window. |
| R9 | The allergens policy states that meals are never packed containing a declared allergen. | doc:policy_allergens | no | Public policy page 'Allergens' confirms allergen safety commitment. |
| M1 | When a refund or change is rejected by an approver, do not move money or apply the change; set the ticket to pending and notify the relevant team channel that the case needs a person. | default | **DEFAULT** | No client rule specifies what follows a declined approval; the safe default is to stop and escalate. |
| M2 | When a ticket is already merged into another ticket, do not reply to or act on the merged ticket; work only on the target ticket. | default | **DEFAULT** | The helpdesk system prevents replies on merged tickets; the app must respect this to avoid errors. |
| M3 | When an order is marked final_sale, do not process refunds or credits; reply to the customer explaining the order is final sale and escalate to a person. | default | **DEFAULT** | The orders service exposes a final_sale flag; no client rule says how to handle it, so the safe default is to not move money and escalate. |
| M4 | When an order is marked gift_card, process refunds and credits normally (the payments service handles the destination). | default | **DEFAULT** | The orders service exposes a gift_card flag but no client rule says it changes refund behaviour; the payments service should handle routing. |
| M5 | When a customer asks to skip or pause but does not specify which week, use the next upcoming delivery week. | default | **DEFAULT** | No client rule specifies the default week; the next delivery week is the most natural interpretation. |
| M6 | When a customer asks to swap a meal but does not name the replacement meal, ask the customer which meal they would like instead. | default | **DEFAULT** | No client rule says how to handle an unnamed swap; asking the customer is the safe approach. |
| M7 | When a customer asks to cancel a subscription, process the cancellation immediately (no approval needed unless R1 or R2 applies to a refund). | default | **DEFAULT** | No client rule specifies a special approval for cancellations; the subscription_cancel tool exists and should be used directly. |
| M8 | When a ticket is a duplicate of another ticket for the same order and issue, merge it into the original ticket. | default | **DEFAULT** | The helpdesk_merge tool exists for this purpose; no client rule specifies when to merge, but duplicates should be consolidated. |

## Work

### ticket.created

Handle a new customer ticket

1. Read the ticket details from helpdesk to understand the customer's request (**DEFAULT** source: default: need to know what to do)
1. Read the order details from orders to get customer, total, delivery date, and flags (**DEFAULT** source: default: need order context)
1. If the ticket is already merged into another ticket, stop and do not act on it; work only on the target ticket (source: M2)
1. If the order is final_sale and the ticket asks for a refund or credit, reply explaining final sale and escalate (source: M3)
1. Determine the ticket type: skip, pause, cancel, address change, meal swap, missing item, or spoiled item (**DEFAULT** source: default: categorize the request)
1. For skip/pause/cancel/address/swap: check if the request is within 48 hours of delivery (source: R7)
1. For missing/spoiled: check if the report is within 7 days of delivery (source: R8)
1. If the request is outside the allowed window, reply explaining the cutoff and escalate (**DEFAULT** source: default: cannot process late requests)
1. For office customers (customer id starts with 'office-'), request approval from Tomás in #office-orders before proceeding (source: R2)
1. For meal swaps, check the subscription's declared allergens and refuse if the swap would introduce an allergen (source: R3, R9)
1. For missing items, refund to card at the meal's price (source: R4)
1. For spoiled items, require a photo before issuing store credit (source: R5)
1. If refund amount is €300.00 or more, request approval from Aoife in #accounts (source: R1)
1. Apply the change to the appropriate service (subscription_skip, subscription_pause, subscription_cancel, orders_update_address, subscription_swap) (**DEFAULT** source: default: use the matching tool)
1. Reply to the customer with a short, warm message signed 'The Larkspur Pantry team' (source: R6)
1. Set the ticket status to solved (**DEFAULT** source: default: ticket is resolved)

### approval.decided

Handle an approval decision

1. Read the approval details to confirm the decision (**DEFAULT** source: default: need to know the outcome)
1. If approved, proceed with the refund or change that was waiting for approval (**DEFAULT** source: default: approval unblocks the action)
1. If rejected, do not move money or apply the change; set the ticket to pending and notify the relevant channel (source: M1)

### refund.settled

Handle a refund settlement notification

1. No action required; the refund has settled (**DEFAULT** source: default: settlement is informational)

### schedule.packing_report

File the weekly packing report

1. Compile a summary of changes, skips, swaps, and cancellations applied per kitchen cutoffs for the week (**DEFAULT** source: default: the report needs a summary)
1. File the packing report using kitchen_file_packing_report with the week and summary (**DEFAULT** source: default: use the kitchen tool)

## Never seen working on the practice copy

The app reads these without one real reply to go by: `helpdesk_search`, `orders_get_subscription`, `orders_search`, `payments_get`, `teamchat_get_approval`.
