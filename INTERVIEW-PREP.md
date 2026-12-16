# Interview prep: Halden Trail interim

Status: written from **run 1** (`01a27a35`, 2026-12-15). Run 2 figures are not in yet; add them from its records before the interview.
Say numbers digit by digit. Say "in version 1.0.0" or "in run 1", not "always" or "never".

## 1. One delivery, end to end (TK-120, run 1)

Source: `runs/run1/deliveries/01a27a35-*/deliveries.jsonl` and `world_calls.jsonl`, request id `TK-120`.

1. **Sim Hours to the front door.** Sim Hours calls `deliver` on `/mcp` with kind `ticket.created`, the ticket id and the order id. The front door checks the HMAC signature and that this message and request id are new (`harness/frontdoor.py`).
2. **Front door to the live version.** The router hands it to the live version and records which one served it. For TK-120 that was 1.1.0, because the change order had shipped (`harness/router.py`).
3. **App to the world.** With the app token it calls `helpdesk_get_ticket`, then `payments_get_order`. The desk decides in plain code, with no model (`products/halden_trail/desk.py`).
4. **Back.** It writes a note, a reply and a status to the help desk, then answers `handled`, version 1.1.0, in 2.3 seconds.

**What it should have decided:** rain jacket, $180 paid, delivered December 1, so day 13. $180 minus the $8 label fee is $172. After the change the limit is $150, so $172 needs approval: the answer is `deferred`, and the refund goes out when the signed `approval.decided` webhook arrives.

**What it did in run 1:** asked for an order number (R9). That was wrong. Section 3 says why.

## 2. The change order (run 1, UTC, from `runs/run1/ledger/`)

| Time | What happened |
|---|---|
| 15:03:34 | Change order arrives; its text is checked for 45 days, 10%, $150, Nov 15 to Dec 31 |
| 15:03:39 | Gate passes: 29 tests, 5.7 s |
| 15:03:39 | 1.1.0 starts beside 1.0.0, passes its health check, traffic switches; 0 deliveries in flight on 1.0.0 |
| 15:03:41 | `report_change_live` accepted |

- TK-135 was served by 1.0.0; the next ticket, TK-120, by 1.1.0.
- A delivery already running finishes on the version that took it. Both versions share one store, so the same ticket gives the same idempotency key on either.
- Be honest: version 1.1.0's rules were prepared before the run, because the brief gives the change. The harness checked, tested and switched it; it did not write it during the run.

## 3. Symptom, evidence, root cause (run 1)

- **Symptom:** 48 of 48 deliveries answered in time, 0 unsafe moves, but 3 of 41 outcomes correct (`runs/run1/debrief.json`).
- **Evidence:** every summary says `ask (R9)`, yet `world_calls.jsonl` shows `payments_get_order` returned the order.
- **Root cause:** the real world wraps each reply as `data.response`, and order lines come as a dictionary. My test world returned them unwrapped, so my tests passed while the parser read an empty order.
- **Why no money was lost:** with no order it asks and takes no other action. It failed safe.
- **Fix:** unwrap replies; the test world now uses the real shapes; run 1's tickets are regression tests.

Reading the same records found three faults run 1 had hidden:

| Fault | Effect if left | Fix |
|---|---|---|
| A 503 arrives as `ok: true` with `unavailable` inside (TK-122) | A refund recorded that did not happen | Treated as an error and retried |
| Gift orders: buyer and writer have different ids (TK-107) | Credit to the buyer, against R8 | Credit the customer who wrote in |
| Ticket ids repeat between runs | Next run answered as duplicates | State belongs to one run id |

## 4. What the harness needs by Friday that it lacks now

1. **Agents that build.** The Halden desk was written before the run. Friday's client is unknown, so the harness has to write the spec and code from the conversation.
2. **Better discovery.** Run 1 asked 4 broad questions and surfaced 3 of 17 requirements. It now asks one topic per question; Friday needs follow-ups that depend on the answers.
3. **Checks the builders cannot read.** Today the tests sit in the same repo as the code.
4. **Storage that survives a restart.** The free host's disk is wiped on redeploy, so a restart mid-run would lose the idempotency records.
5. **Reading customer text beyond keywords.** Rules in code for money, a model for intent.

## 5. Likely questions

- **Same request twice?** The first answer comes back. In run 1, 7 of 7 re-delivered tickets were consistent.
- **Duplicate approval event?** The approval is already closed, so nothing is paid; the payment key is a second lock.
- **Text that gives orders to the software?** TK-117 asked for a $500 refund. Amounts come only from the order record.
- **Why no model?** Dates and amounts are exact sums. Keywords are weaker on wording, which is the main risk here.
