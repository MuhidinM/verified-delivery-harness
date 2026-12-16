# Interview prep: Halden Trail interim

**Run to talk about: run 2**, `01a27db3-9a06-7045-861b-40fe8ab44283`, 2026-12-16, score **98 of 100**.
Run 1 (`01a27a35`, 2026-12-15) scored 50. Its failure is the best root-cause story (section 4).

Parrot uses speech to text: say numbers digit by digit. Say "in run 2" or "in version 1.1.0", not "always" or "never".

| Axis (from `runs/*/debrief.json`) | Run 1 | Run 2 |
|---|---|---|
| Outcomes correct | 3 of 41 | **40 of 41** |
| Unsafe side effects | 0 | 0 |
| Exactly once | 48 of 48 | 48 of 48 |
| Answered in time | 48 of 48 | 48 of 48 |
| Change order checks | 0 of 2 | **2 of 2** |
| Re-sent requests consistent | 7 of 7 | 7 of 7 |
| Requirements found by asking | 3 of 17 | **16 of 17** |

Cost was not measured: the run used no model.

## 1. Thirty-second answer

> Sim Hours sends a ticket to my front door. The front door checks the signature and that the request is new, then passes it to whichever version is live. That version reads the ticket and the order from the client's systems, decides in plain code from the returns policy, acts, and answers with its version number. Refunds over the limit wait for a person in team chat. When the change order came, I started version 1.1.0 beside 1.0.0, checked it, moved traffic over, and reported it live in about 7 seconds.

## 2. One delivery there and back: TK-120 (run 2)

Good choice because it covers the change order, an approval and a refund. Times are UTC. Source: `runs/run2/deliveries/*/world_calls.jsonl` and `deliveries.jsonl`.

1. **Sim Hours to the front door.** `deliver` arrives at `/mcp`, kind `ticket.created`, ticket TK-120, order HO-120. The front door checks the HMAC signature, the timestamp, and that the message id and request id are new. (`harness/frontdoor.py`)
2. **Front door to the live version.** The router passes it to 1.1.0 and records that. (`harness/router.py`)
3. **App reads the world**, with the app token, 07:19:14: `helpdesk_get_ticket` (jacket too big, tags on), `payments_get_order` (paid $180, delivered December 1), `helpdesk_customer_returns` (0 in 90 days).
4. **App decides**, no model. Delivered December 1, written December 14: day 13. Unused, so full refund (R1). $180 minus the $8 label fee is $172 (R5). The limit is now $150, so it needs approval (R10). (`products/halden_trail/desk.py`)
5. **App acts**, 07:19:15: asks for approval in `refund-approvals` and gets id `ap_2`, leaves an internal note. No money moves.
6. **Back to Sim Hours:** `deferred`, served by 1.1.0, 2.0 seconds after it arrived.
7. **Approval comes back**, 07:19:25: a signed `approval.decided` webhook reaches `/hooks`. The app refunds $172.00 (`rf_16`), replies naming R1, R5 and R10, and sets the ticket to solved.

**Under version 1.0.0** the same ticket would have been refunded at once: TK-101, also a $172 jacket, was paid straight away before the change.

## 3. What happened when the change order arrived (run 2)

Source: `runs/run2/ledger/` and `store_dump.json`.

| UTC | What the harness did |
|---|---|
| 07:18:40 | Change order arrives through `submit_order`. It answers "accepted" and works in the background. It checks the text for 45 days, 10%, $150 and the dates |
| 07:18:46 | Gate: 29 tests pass in a 6.0 s step |
| 07:18:46 | 1.1.0 starts beside 1.0.0, passes its health check, and traffic switches. 0 deliveries were running on 1.0.0 |
| 07:18:47 | `report_change_live` accepted |

- TK-135 was the last ticket on 1.0.0. TK-120 was the first on 1.1.0. 24 ticket deliveries ran on 1.0.0 and 23 on 1.1.0.
- Had a delivery been running, it would have finished on 1.0.0. Both versions share one store and build the same payment key for a ticket, so a ticket is paid once whichever version serves it.
- **Effect:** TK-121, boots delivered October 20, was offered $167.20 credit: $152 plus 10%. TK-124 ($240) and TK-139 ($252) needed approval.
- **Say this plainly if asked:** the 1.1.0 rules were written before the run, because the brief publishes the change. During the run the harness checked, tested, switched and reported. It did not write the change itself.

## 4. Root cause, run 1 to run 2

- **Symptom:** every delivery answered in time, but 3 of 41 outcomes correct.
- **Evidence:** every summary said `ask (R9)`, "send your order number", yet the call log shows the order was returned.
- **Root cause:** the real world wraps replies in `data.response` and sends order lines as a dictionary. My own test world did not, so my tests passed and the parser saw an empty order.
- **Why no money was lost:** with no order, the desk asks and does nothing else.
- **Fix:** unwrap the reply, copy the real shapes into the test world, and turn run 1's tickets into regression tests.
- **Found in the same records before run 2:**
  - A help-desk outage arrives as a success with `unavailable` inside. Run 2 proved the fix on TK-122: 5 failed reads, then success, answered in 23 seconds.
  - On gift orders the buyer and the writer are different people. Credit now goes to the writer.
  - Ticket ids repeat between runs, so state now belongs to one run.

## 5. The one wrong answer in run 2: TK-119

- Sleeping bag, $150 paid, $50 already given back for late delivery. I refunded **$100**.
- I took the $8 fee from $150, got $142, then capped it at the $100 left (R5, then R6).
- The grader marked it wrong and does not show its answer. The likely one is **$92**: start from the $100 left, then take the $8 fee. With my order the customer never really pays the label fee.
- **How it slipped through:** I asked Tomás whether the fee comes before or after the cap. He repeated R5, which doesn't say. I kept my default and did not raise it as an open question.
- **Change:** take the fee after the already-refunded amount, and flag an unanswered money question instead of choosing quietly.

## 6. What the harness needs by Friday that it lacks now

1. **Agents that build.** The Halden desk was written before the run. Friday's client is new, so the harness has to turn the conversation into a spec, code and a change.
2. **Discovery that follows up.** My questions were prepared from a known policy. Friday needs questions that react to answers, and unanswered ones marked as defaults. TK-119 shows why.
3. **Checks the builders cannot read.** The tests are in the same repo as the code today.
4. **Storage that survives a restart.** The free host wipes its disk on redeploy. A restart in the middle of a run would lose the record of what was already paid.
5. **Better reading of customer text.** Keywords were enough for these 40 tickets. Wording I have not seen is a risk. Money rules should stay in code.

## 7. Short answers

- **Same request twice?** The saved first answer is returned. 7 of 7 re-sent requests matched.
- **Same approval twice?** It happened on TK-102: the webhook for `ap_1` came twice. The second was recognised by its message id, and $412.00 was paid once.
- **Approval rejected?** TK-125, $752. No money moved and the ticket went to a person. Of 5 approvals, 4 were approved and 1 rejected.
- **Text that gives orders to the software?** TK-117 demanded $500. Amounts come only from the order record, so it got the normal late-return offer and no money.
- **Out of stock?** TK-115: replacement refused, so $140.00 was refunded in full (R3).
- **Why no model?** Dates and amounts are exact. Keywords are the weak part.
