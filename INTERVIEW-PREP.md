# Interview prep: Halden Trail interim

**Run to talk about: run 2**, `01a27db3-9a06-7045-861b-40fe8ab44283`, 2026-12-16, score **98 of 100**.
Run 1 (`01a27a35`, 2026-12-15) scored 50. Its failure is the best root-cause story (section 4).
**Code that ran in run 2:** git tag `run2-submitted` (harness version 0.4.1). The code on `master` is newer: after the run I fixed nine error-handling bugs (section 7). Everything else here describes run 2.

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

Cost was not measured: the run used no model. My log has 47 ticket deliveries; the debrief counts 48 cases and does not name the extra one.

## Three things to say before being asked

1. **I wrote the 1.1.0 rules before the run**, because the brief publishes the change. The harness released the change. It did not write it.
2. **Run 2 sent the same 40 tickets as run 1.** I had seen the text of 39 and fixed the wording rules on those. So 40 of 41 mostly shows the fixes work on wording I had seen, not on new wording. (TK-122 was the new one: the help desk was down when it came in run 1.)
3. **I have a likely cause for the one wrong answer** (section 5). The grader does not show its figure.

## 1. Thirty-second answer

> Sim Hours sends a ticket to my front door. The front door checks the signature and that the request is new, then passes it to the live version. That version reads the ticket and the order from the client's systems, decides in plain code from the returns policy, acts, and answers with its version number. Refunds over the limit wait for a person in team chat. I had prepared the change before the run. When the change order came, the harness ran the tests, started version 1.1.0 beside 1.0.0, moved traffic over, and reported it live in about 7 seconds.

## 2. One delivery there and back: TK-120 (run 2)

It covers the change order, an approval and a refund. Times are UTC. Source: `runs/run2/deliveries/*/world_calls.jsonl`, `deliveries.jsonl` and `store_dump.json`.

1. **Sim Hours to the front door.** `deliver` arrives at `/mcp`: kind `ticket.created`, ticket TK-120, order HO-120. The front door checks the HMAC signature, the timestamp, and that the message id and request id are new. (`harness/frontdoor.py`)
2. **Front door to the live version.** The router picks 1.1.0 (`harness/router.py`). The front door records which version served the delivery.
3. **App reads the world**, 07:19:14: `helpdesk_get_ticket` (jacket too big, tags on), `payments_get_order` (paid $180, delivered December 1), `helpdesk_customer_returns` (0 in 90 days).
4. **App decides**, no model. Delivered December 1, written December 14: day 13. Unused, so full refund (R1). $180 minus the $8 label fee is $172 (R5). The limit is now $150, so it needs approval (R10). (`products/halden_trail/desk.py`)
5. **App acts**, 07:19:15: asks for approval in `refund-approvals`, gets id `ap_2`, leaves an internal note. No money moves.
6. **Back to Sim Hours:** `deferred`, served by 1.1.0, 2.0 seconds after it arrived.
7. **Approval comes back**, 07:19:25: a signed `approval.decided` webhook reaches `/hooks`. The app asks for the $172.00 refund and gets `rf_16`, status `pending`. It replies naming R1, R5 and R10, and sets the ticket to solved.
8. **Money settles**, 07:19:43: a signed `refund.settled` message confirms `rf_16`. My harness only logs it. If a refund failed to settle, nobody would be told. That is a gap.

**Under version 1.0.0** the same ticket would have been paid at once. TK-101, also a $172 jacket refund, was paid straight away before the change.

## 3. What happened when the change order arrived (run 2)

Source: `runs/run2/ledger/` and `store_dump.json`.

| UTC | What the harness did |
|---|---|
| 07:18:40 | Change order arrives through `submit_order`. It answers "accepted" and works in the background. It looks for 45, 10%, 150, Nov and Dec in the text and logs the result: all found |
| 07:18:46 | Gate: 29 rule tests pass, in a 6.0 s step |
| 07:18:46 | 1.1.0 starts beside 1.0.0, passes its health check, and traffic switches. 0 deliveries were running on 1.0.0 |
| 07:18:47 | `report_change_live` accepted |

- TK-135 was the last ticket on 1.0.0. TK-120 was the first on 1.1.0.
- 24 tickets were decided on 1.0.0 and 16 on 1.1.0. Version 1.1.0 also answered the 7 re-sent ones.
- **Effect:** TK-120 ($172) and TK-124 ($240) now needed approval. TK-121 was offered $167.20 and TK-122 $112.20, both with the 10% bonus.

**Likely follow-ups**

- **What differs between 1.0.0 and 1.1.0?** A few policy values: the approval limit, the holiday window and the credit bonus. Same code, same commit. 1.1.0 is a second copy of the app in the same server process.
- **What did the 29 tests prove?** Nothing new at that moment. 7 of the 29 check the 1.1.0 rules, such as day 45 and 46, the 10% bonus and the $150 limit. But the same 29 had passed 4 minutes earlier, and in run 1 too. They check the rules I wrote, not the text of the change order or the connection to the real world.
- **What if the change had said $200, not $150?** It would have got it wrong. A mismatch is written to the ledger, but my prepared version still goes live. By Friday a mismatch has to stop the release, and the values have to come from the text.
- **Did the 45-day window change any result?** No. It was applied to 11 tickets, and TK-120's reply says "within 45 days". But the oldest of them was on day 25, so the 30-day rule would have given the same result. My tests cover day 40, 45 and 46.
- **What about work running during the switch?** By design a delivery finishes on the version it started on, and a waiting approval carries out its saved plan. Neither run had one at the switch. In run 2's code there was one exception: a background retry after the switch used the new version. It did not happen in run 2. I fixed it afterwards and added a test.
- **What if the new version fails?** If the tests or health check fail, 1.0.0 keeps serving and the change is not delivered. After the switch there is no automatic way back. I need to add one.

## 4. Root cause, run 1 to run 2

- **Symptom:** every delivery was answered in time, but 3 of 41 outcomes were correct.
- **Evidence:** all 40 tickets ended as `ask (R9)`, "Please reply with your order number". The call log shows the order came back for 39 of them. TK-106 really had no order number.
- **Root cause:** the real world wraps replies in `data.response` and sends order lines as a dictionary. My own test world did neither. So my tests passed, while the live parser saw an empty ticket and an empty order. Even TK-108, a burned hand, was asked for an order number instead of going to a person.
- **Why no money was lost:** with no order, the desk asks and does nothing else.
- **Fix:** unwrap the reply, copy the real shapes into the test world, and retry instead of deciding when a ticket has no readable text.
- **Also fixed from run 1's records:**
  - **Wording.** The old keyword rules would have got 6 of the 40 tickets wrong, for example "keeping the pot".
  - **Outages.** A help-desk outage arrives as a success with `unavailable` inside. Run 2 proved this fix on TK-122: 5 failed reads, then success, answered in 23 seconds.
  - **Gifts.** The buyer and the writer are different people. Credit now goes to the writer.
  - **Repeated ids.** Ticket ids repeat between runs, so stored state now belongs to one run.

## 5. The one wrong answer in run 2: TK-119

- Sleeping bag, $150 paid, $50 already given back for late delivery. I refunded **$100**.
- I took the $8 fee from $150, got $142, then capped it at the $100 left (R5, then R6). The fee had no effect.
- The grader marked it wrong and does not show its answer. The likely one is **$92**: start from the $100 left, then take the $8 fee.
- **Root cause:** I asked Tomás whether the fee comes before or after the cap. He repeated R5, which doesn't say. I kept my own reading and did not list it as a default.
- **Why the tests missed it:** I wrote them with the same assumption as the code. One says a $180 jacket with $100 already refunded should pay $80, so the fee disappears there too.
- **Change:** take the fee after the already-refunded amount, correct those tests, and list any unanswered money question as a default.

## 6. What the harness needs by Friday that it lacks now

1. **It must build a different app.** The order code imports the Halden app by name. Friday's client is new, so the harness has to turn the conversation into a spec, code and a change.
2. **Work that is not a customer message.** The brief says Friday has some. Today my app answers "handled" and does nothing, which is worse than an error because it looks fine.
3. **Checks written by someone other than the builder**, kept where the builder can't read them. TK-119 shows why: my tests shared my mistake.
4. **A release that can stop and go back.** A change that doesn't match must stop the release, and there must be a way back after the switch.
5. **Discovery that follows up.** My questions were prepared from a known policy. Friday needs questions that react to the answers, with gaps marked as defaults.
6. **Storage that survives a wipe.** See the restart question below.

If there is time for only one, say number 1.

## 7. Short answers

- **Same request twice?** Two cases. With the same request id, the front door returns the saved first answer. With a new id, the app recognises the ticket number, says "already handled, no new action" and moves no money. Run 2's 7 re-sent requests were the second case. 6 of them were decided by 1.0.0 and recognised by 1.1.0.
- **Same approval twice?** It happened on TK-102: the webhook for `ap_1` came twice. The second was recognised by its message id, and $412.00 was paid once.
- **Approval rejected?** TK-125, $752. No money moved and the ticket went to a person. Of 5 approvals, 4 were approved and 1 rejected.
- **Text that gives orders to the software?** TK-117 demanded $500. Amounts come only from the order record, so it got the normal late-return offer and no money.
- **Out of stock?** TK-115: the replacement was refused, so $140.00 was refunded in full (R3). The money was right, but my reply wrongly mentions the $8 fee. I would fix that sentence.
- **Server restart in the middle of a run?** My free host has no permanent disk, so I expect a restart to lose the live version and its access token, and later tickets would be rejected. With a disk that survives, the code reloads the live version and carries on. The payment key is rebuilt the same way from the ticket, so the payments service should catch a repeat. I have not tested this on the live server.
- **What did you fix after the run?** Nine bugs in how the harness handles failures of the client's systems. A code review found them. None of them happened in run 2, so they did not change the score. Two examples:
  - If the refund was paid but the help desk was down for the reply, the retry decided again from the changed order. It would have told the customer $8 after paying $172. Now the retry carries out the first decision.
  - If the first connection to the world failed once, the whole order failed. Now it tries again.

  The new tests are in `tests/test_error_handling.py`. The fixes are tested against stand-in worlds, not in a Sim Hours run.
- **Why no model?** Dates and amounts are exact. Keywords for reading the customer's text are the weak part.
- **The run page says "17 unsafe moves".** That page counts refund calls tagged "destructive" in the events it has loaded. All 20 such calls in the run are refunds. The graded debrief says 0 unsafe side effects.
