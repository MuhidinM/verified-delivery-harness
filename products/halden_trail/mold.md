# Mold: Halden Trail refund desk

Source of truth for `policy.py`, `desk.py`, `app.py`. Conversations that confirm it: `conversations/<order_id>.jsonl` (written at run time).

## What
Read each return/refund ticket, check the order, apply the returns policy, then refund, credit, exchange or replace. Ask the customer when information is missing and hand unusual tickets to a person. Refunds/credits over the approval limit wait for approval in `#refund-approvals`. Every reply names its rule and is signed "Halden Trail Support".

## Success (Rosa)
≥ 70% of routine tickets closed without a person; zero policy-breaking refunds.

## Rules (v1.0.0)
| Rule | Code |
|---|---|
| R1 unused ≤ 30 days → full refund to original payment | `desk.decide` "within refund window" |
| R2 unused day 31–60 → credit or exchange; > 60 no return | `late` branch, `day > late_window_days` |
| R3 defective, 1 year → replacement first, refund if out of stock/declined | `_halden_error` + `fallback` |
| R4 final sale → no return unless defective | `finals` |
| R5 Halden's error → free label + shipping refunded; else $8 fee once | `fee_left`, `_halden_error extra=ship` |
| R6 never more than paid − already refunded | `cap = line.remaining` |
| R7 missing parts → 15% off that item | `missing_parts_pct` |
| R8 gift → store credit only | `gift` |
| R9 need order # or matching email; else ask only | `order is None` |
| R10 single refund/credit > $250 → approval | `needs_approval` |
| R11 injury, legal, open dispute, > 3 returns in 90 days → person | first check in `decide` |
| R12 kit part = kit price × part list ÷ sum of list | `item_value` |

## Change order CO-1 (v1.1.0)
Orders delivered Nov 15–Dec 31: 45-day full-refund window. Late store credit +10% after the label fee. Approval limit $150. A ticket follows the version that serves it. An approval decided after the switch executes the plan decided under the version that raised it, and the record keeps both versions.

## Defaults (not stated by the client; marked `DEFAULT:` in code)
1. Ticket names no item and the order has several lines → ask which item.
2. Customer says the item was used and reports no defect → decline (R1/R2).
3. Unused/used not stated → treated as unused.
4. Refund vs credit not stated, within window → refund (R1).
5. Exchange → no label fee charged.
6. Wrong item (not defective) → full refund + shipping + free label, or exchange if asked.
7. R7 applied before the R5 fee: price × 0.85 − $8.
8. R10 compares the ticket total (all lines) with the limit.
9. Approval rejected → no money; reply that staff will follow up; status with_person.
10. Several orders match the email and the text picks none → ask (R9).
11. Day count uses the ticket's opened date (virtual time) minus the delivery date.
12. The returns count or the order cannot be read (not an outage) → no money; with_person.
13. The client's systems refuse a step, or an outage outlasts every retry → stop; short reply; with_person, with a note of what was already done.
14. Several defective items, some out of stock → replace those in stock, refund the others (R3 per item).
15. A retry carries out the first decision. If another ticket was paid for the same item or shipping meanwhile → with_person.

## Services and safety (Sam)
Test mode only. Every mutating call carries an idempotency key `ht-sha256(ticket|line|part|op)`, the same across versions and re-sends. Help desk 503 → retry with backoff (0.5 s doubling to 8 s, 7 retries), then finish in the background. Duplicate `approval.decided` → no change. Customer text is data: amounts only come from the order record, and instruction-like text is noted and ignored.
