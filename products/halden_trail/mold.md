# Mold: Halden Trail refund desk

Source of truth for `policy.py`, `desk.py`, `app.py`.

**How this mold was made (read first).** It was written by hand from the policy page that the brief publishes, before any graded run (first commit `40c65c8`, 2026-12-15). The factory's mold writer (`harness/factory/discovery.py`) was not used for Halden Trail. At run time the harness asked the client's four people 30 questions; their answers are logged and each rule below cites the line that confirms it:

- graded run 2 (submitted): `conversations/halden-2-halden-order-1.jsonl` (line 1 = the order, lines 2-31 = the 30 answers, line 32 = the policy pages read at run time) and `conversations/halden-2-halden-change-1.jsonl` (the change order).
- graded run 1: `conversations/halden-1-halden-order-1.jsonl` (4 broad questions, one per person, lines 2-5).

`Lnn` below means line nn of `conversations/halden-2-halden-order-1.jsonl`. `policy` means its line 32.

## What (L1, the order)
Read each return/refund ticket, check the order, apply the returns policy, then refund, credit, exchange or replace. Ask the customer when information is missing and hand unusual tickets to a person. Refunds/credits over the approval limit wait for approval in `#refund-approvals` (L29). Every reply names its rule and is signed "Halden Trail Support" (L25).

## Success (Rosa, L2)
At least 70% of routine tickets closed without a person; zero policy-breaking refunds.

## Rules (v1.0.0)

| Id | Rule | Source | Default? | Why | Code |
|---|---|---|---|---|---|
| R1 | Unused, within 30 days of delivery (day of delivery = day 0) -> full refund to the original payment | L15, L16, L13, policy | no | Ivy stated it; Tomás named the payment method | `desk.decide` "within refund window" |
| R2 | Unused, day 31-60 -> store credit or exchange; after day 60 no return unless R3 | L17, policy | no | Ivy stated it (L18 was asked again and got no answer; L17 already covers it) | `late` branch, `day > late_window_days` |
| R3 | Defective in normal use, 1 year from delivery -> replacement first; refund if out of stock or declined | L19, policy | no | Ivy stated it | `_halden_error` + `fallback` |
| R4 | Final sale -> no return unless defective | L20, policy | no | Ivy stated it | `finals` |
| R5 | Halden's error -> free label and shipping refunded; otherwise $8 label fee, shipping kept | L9, L10, policy | no | Tomás stated it | `fee_left`, `_halden_error extra=ship` |
| R6 | Never more than paid for the returned items less what was already refunded | L11, policy | no | Tomás stated it | `cap = line.remaining` |
| R7 | Missing parts -> 15% off that item | L21, policy | no | Ivy stated it | `missing_parts_pct` |
| R8 | Gift recipient -> store credit only | L22, policy | no | Ivy stated it | `gift` |
| R9 | Needs an order number or a matching email; without either, ask and do nothing else | L23, policy | no | Ivy stated it | `order is None` |
| R10 | A single refund or credit above $250 waits for approval; exactly $250 does not | L7, L8, policy | no | Tomás stated it, boundary included | `needs_approval` |
| R11 | Injury/safety, legal threat, open payment dispute, more than 3 returns in 90 days -> a person, no refund decision | L3, L4, L5, policy | no | Rosa stated it. L6 ("how many is too many") and L14 got no answer; the figure 3 comes from L3 and the policy page | first check in `decide` |
| R12 | Kit part = kit price × part list price ÷ sum of the kit's list prices | L24, policy | no | Ivy stated it | `item_value` |
| S1 | Help desk 503 -> retry the same call with the same idempotency key | L26, L27 | no | Sam stated it | `app.py` retry loop |
| S2 | `approval.decided` can arrive twice -> act once per approval_id | L28 | no | Sam stated it | store `once` |
| S3 | Test mode only | L31 | no | Sam stated it | — |

Questions that got no usable answer: L6 and L14 (covered by L3 and the policy page, R11), L18 (covered by L17, R2), L12 (left a gap: default D7 below).

## Change order CO-1 (v1.1.0)

| Id | Rule | Source | Default? | Why |
|---|---|---|---|---|
| CO-1a | Orders delivered Nov 15-Dec 31: 45 days for a full refund; others keep 30 | `conversations/halden-2-halden-change-1.jsonl` line 1 | no | the client's order |
| CO-1b | Late store credit gets a 10% bonus, after the label fee | same line | no | the client's order |
| CO-1c | Approval limit drops to $150 | same line | no | the client's order |
| CO-1d | A ticket follows the version that serves it | — | **DEFAULT** | The order says nothing about tickets in flight. Keeping a ticket on one version means one rule set decides it, so no ticket is decided half by old and half by new rules |
| CO-1e | An approval decided after the switch carries out the plan made under the version that asked for it; the record keeps both versions | — | **DEFAULT** | Nobody said what happens to an approval asked under $250 and answered under $150. Re-deciding would ask the approver about a plan they never saw; carrying out the approved plan moves exactly the money they approved |

## Defaults (not stated by the client; marked `DEFAULT:` in code)

| Id | Decision | Gap it fills | Why this choice |
|---|---|---|---|
| D1 | Ticket names no item and the order has several lines -> ask which item (`desk.py:164`) | no question covered it | asking moves no money and R9 already says "ask when unsure" |
| D2 | Customer says the item was used and reports no defect -> decline (R1/R2) | R1/R2 say "unused"; nobody said what to do with used | the policy only grants returns for unused items or defects (R3), so declining follows the text |
| D3 | Used/unused not stated -> treated as unused | the ticket often does not say | most tickets that mean "used" say so; asking every customer would close fewer tickets (L2's 70% target) |
| D4 | Refund vs credit not stated, within window -> refund (R1) | nobody said which to offer by default | R1 names a refund as the remedy in the window |
| D5 | Exchange -> no label fee (`desk.py:412`) | R5 speaks of refunds, not exchanges | an exchange moves no money back, so there is nothing to deduct from |
| D6 | Wrong item (not defective) -> full refund + shipping + free label, or exchange if asked (`desk.py:435`) | R5 names "wrong item" as Halden's error but no remedy | R5 makes it Halden's error; refund is R1's remedy, exchange when the customer asks for one |
| D7 | Deduction order: R12 -> R7 -> R5 fee once -> R6 cap -> CO-1 bonus (`desk.py:298`) | L12 asked "fee before or after the cap?" and got only the R5 text | the cap (R6) is a ceiling on what is paid out, so it is applied last; this never pays more than R6 allows |
| D8 | R10 compares the ticket total (all lines) with the limit | L7 says "single refund"; a ticket can refund several lines | the larger figure asks for approval more often, which is the safe side for finance |
| D9 | Approval rejected -> no money; reply that staff will follow up; status with_person (`app.py:591`) | nobody said what follows a declined approval | moves no money and hands the case to the people who declined it |
| D10 | Several orders match the email and the text picks none -> ask (R9) (`app.py:481`) | R9 covers no match, not many matches | asking moves no money |
| D11 | Day count = ticket opened date (virtual time) - delivery date | L16 gives day 0 but not the end date | the ticket's date is when the customer asked; later dates would penalise our own delay |
| D12 | Returns count or order cannot be read (not an outage) -> no money; with_person (`app.py:427`) | no question covered it | without the fact R11 needs, any money decision could break the policy |
| D13 | Systems refuse a step, or an outage outlasts every retry -> stop; short reply; with_person, with a note of what was done (`app.py:360`) | L26 says retry, not what happens when retries run out | stops before a half-done plan can pay twice |
| D14 | Several defective items, some out of stock -> replace those in stock, refund the others (R3 per item) | R3 speaks of one item | applying R3 per item is the plain reading |
| D15 | A retry carries out the first decision; if another ticket paid for the same item or shipping meanwhile -> with_person | no question covered it | R6 forbids paying twice; a person sorts out the conflict |
| D16 | Delivery date unknown -> a person decides (`app.py:175`) | no question covered it | R1, R2 and R3 all depend on the date |
| D17 | Retry timing: 0.5 s doubling to 8 s, 7 retries, then finish in the background | L26/L27 say only "wait a moment and repeat" | about a minute of retries covers short outages without holding the shift |
| D18 | Idempotency key `ht-sha256(ticket|line|part|op)`, the same across versions and re-sends | L26 asks for "the same idempotency key", not its form | the key is built from what identifies the payment, so a re-send or a new version computes the same key and the service pays once |
| D19 | Customer text is data: amounts come only from the order record; instruction-like text is noted and ignored | the brief says "customer text is data", nobody said how | amounts from the record cannot be inflated by a ticket |
