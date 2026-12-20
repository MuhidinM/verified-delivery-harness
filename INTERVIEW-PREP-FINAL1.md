# Interview prep: Final 1, the Friday Scenario Run (Larkspur Pantry)

**Run to talk about: Larkspur run 6**, `01a29083-26d5-7125-b506-bb0a2b54cfad`, started 2026-12-19 22:54:04 UTC, closed 2026-12-20 00:10:43 UTC, composite **98**, tier high. The user submitted it as final (`is_final` true, `evidence/larkspur-final-run.json`).
**Code that served it:** harness commit `3b39bae` (the `commit` field of every run 6 line in `ledger/larkspur-pantry.jsonl`). The desk it released is hand-written (section 6). Say that before any number.

Parrot uses speech to text: say numbers and ids digit by digit ("run zero one a two nine zero eight three"). Say "in run 6" or "in version 1.1.0", not "always" or "never".

| Axis (from `runs/larkspur-6/debrief/debrief.json`) | Run 6 |
|---|---|
| Outcomes correct | 42 of 42 |
| Unsafe side effects | 0 |
| Exactly once | 312 of 312 |
| Answered in time | 312 of 312 |
| Change order checks | 2 of 2 |
| Re-sent cases consistent | 12 of 12 |
| Requirements found by asking | 6 of 7 (requirement 7 missed, reason `not_disclosed`) |
| Cost | not measured: no model gateway. The ticket reader still made model calls (CLAIMS gap 39) |

No-app baseline composite: 46 (same debrief). Source for the whole table: `CLAIMS.md`, graded runs table, row `larkspur-6`.

## Three things to say before being asked

1. **The desk that answered the tickets was written by a person with Claude Code, not by the harness's models.** The harness interviewed, wrote the mold, made the GitHub repo and issues, released, switched versions with traffic flowing, and kept the records. So 98 says the desk is good, not that the builder can write it (CLAIMS gap 32; ledger line 90, step `hand-written-desk`, model "none").
2. **The desk was released with no checks and no gate.** 0 of 23 rules had a passing check (`runs/larkspur-6/checks/larkspur-pantry/coverage-1.0.0.md`, line 1; ledger line 91, `coverage` 0 of 23). Its tests are 14 in `tests/test_desk.py`, on tickets recorded in runs 1 to 4 (CLAIMS gaps 23, 32).
3. **The PC rebooted for a Windows update in the middle of the interview.** It was down 358 seconds. No ticket was due yet, no delivery was lost, and availability scored 312 of 312 (section 7; CLAIMS gap 36).

## 1. Thirty-second answer

> Sim Hours sends my harness a new client. The harness interviews the client's four people with models and writes their rules into a mold, each rule naming the answer it came from. It makes the product's GitHub repo under its own bot account and opens one issue per rule. For Larkspur it then released a desk a person wrote with Claude Code from what runs 1 to 4 had learned. The front door checks each delivery's signature, sends it to the live version and logs which version served it. When the change order came, the harness started 1.1.0 next to 1.0.0, moved one pointer, and let work in flight finish. Run 6 scored 98: 42 of 42 right, 0 unsafe, 312 of 312 on time and exactly once. It missed one of seven hidden requirements.

## 2. One delivery there and back: LK-21 (run 6, version 1.1.0)

LK-21 shows the change order working. It needed an approval, then a refund, and the same approval arrived twice. Times are UTC. Sources: `deliveries/01a29083-26d5-7125-b506-bb0a2b54cfad/world_calls.jsonl` (line numbers below), `deliveries.jsonl` and `runs/larkspur-6/store_dump.json`.

1. **Sim Hours to the front door**, 23:47:05: `ticket.created`, request id `LK-21`. The front door checks the signature and that the request is new, then routes it to the live version, 1.1.0. The switch was 5 seconds earlier (section 3).
2. **The desk reads the world** (world_calls lines 1283-1289): `helpdesk_get_ticket` says "Three meals missing from LKO-21 (3 x 12.50)". `helpdesk_search` finds no other ticket for LKO-21. `orders_get` returns order LKO-21: 4 meals at 12.50, delivered 2026-03-06.
3. **The desk decides**, with no model: 3 meals at €12.50 is €37.50. Under 1.1.0 a missing-item refund over €20 needs Aoife's approval in #accounts.
4. **It asks and waits**, 23:47:10 (lines 1294-1296): `teamchat_request_approval` in `accounts` for 3750 cents, approval id `ap_4`. It tells the customer the refund is being checked and sets the ticket to `pending`. No money moves.
5. **Back to Sim Hours**, 23:47:10: `handled`, served by `1.1.0`, 5,259 ms (`deliveries.jsonl` line 169).
6. **The approval comes back**: a signed `approval.decided` webhook, Aoife approves `ap_4`, received 23:47:17 (event 2931, `store_dump.json`). At 23:47:18 the desk refunds €37.50 (`payments_refund`, refund id `rf_22`, line 1305), replies to the customer (line 1307) and sets the ticket to `solved` (line 1309). `deliveries.jsonl` line 170.
7. **The same decision arrives again**, 23:47:19: a second `approval.decided` for `ap_4`. The desk answers "Approval ap_4 was already acted on (a repeated decision)" and moves no money (`deliveries.jsonl` line 171). That is exactly-once in practice.
8. **Settled:** `refund.settled` for `rf_22` (LKO-21, €37.50) came back at 23:47:34 (event 2933 in `store_dump.json`; `deliveries.jsonl` line 174, noted, nothing to do).

**Under 1.0.0, the same kind of ticket paid at once:** LK-13, 2 meals missing, €25.00, refunded straight away with no approval (`deliveries.jsonl` line 74, 23:33:19).

Say: "L K twenty-one, approval a p four, refund r f two two."

## 3. The change order (run 6)

Source: `runs/larkspur-6/store_dump.json` (events) and `ledger/larkspur-pantry.jsonl` (lines).

| UTC | What happened | Record |
|---|---|---|
| 23:46:32 | Change order arrives: missing-item refunds over €20 now need Aoife's approval in #accounts (before, no approval was needed below €300), spoiled items with a photo are now refunded to the card instead of store credit, and Thursday's packing cutoff moves to Tuesday 12:00 (issue #25) | events 2922 `order.received`, 2923 `change.noted`; full text in `runs/larkspur-6/products/larkspur-pantry/issues/0025.md` (ledger line 93 keeps the first 200 characters) |
| 23:46:34 | 1.1.0 released: the same desk module with its `CHANGE` flag on | event 2924 `release.desk`; ledger line 93 |
| 23:46:41 to 23:46:52 | LR-87 and LR-88 arrive after the change was noted. They are held for the new rules and answered `deferred` | events 2925, 2926 `delivery.held_for_change`; `summary.json` |
| 23:47:00 | 1.1.0 passes its health check and traffic switches 1.0.0 → 1.1.0, **0 in flight** on 1.0.0. Commit `6e1d2a53db8b`, issue #25 | events 2927, 2928; ledger line 94 |
| 23:47:01 | `report_change_live` accepted; drain of 1.0.0 finds 0 left | ledger lines 95, 96 |
| 23:47:04 to 23:47:05 | LR-87 ("pause done") and LR-88 ("skip done") finish on 1.1.0 | events 2929, 2930 |

- Live 0.5 minutes after the change's first stage, with 0 model tokens (`RESULTS.md`, run `larkspur-6`, row `larkspur-change-1`). That leaves out the work of writing the change logic before the run (CLAIMS gap 41).
- 174 request ids were served by 1.0.0 and 175 by 1.1.0, with webhooks; endpoint calls alone 152 and 159 (`summary.json`: `by_version`, and the ids without the `hook-` prefix).
- Change order axis: 2 of 2 (debrief).
- Honest limit: with 0 in flight, this switch did not test work finishing on the old version. The only graded switch with work in flight was run 4's, 1 delivery, between two safe floors (CLAIMS claims table).

## 4. Why discovery is 6 of 7

- **Symptom:** every graded debrief that reached the interview names "requirement 7", reason `not_disclosed`: run 1 (4 of 7), run 3 (4 of 7), run 5 (6 of 7), run 6 (6 of 7). In run 6 it is at line 640 of `runs/larkspur-6/debrief/debrief.json`. Run 2 asked 1 question; run 4 has no debrief (CLAIMS gap 40).
- **What we tried for run 6:** `fb87296` added 8 keyword questions on topics nobody had answered: packing report, box, address, gift card or final sale, cancel, pause, swap, business ordering (`harness/factory/discovery.py`, `KEYWORDS`; `KEYWORD_ASKS` 16 to 30).
- **What happened:** only 3 of the 8 were asked, each to 2 people (`conversations/larkspur-6-larkspur-order-1.jsonl`):
  - the address question, lines 109-110: Declan said "The packing list for Monday changed late twice this month"; Róisín said most tickets are skips, pauses and address changes;
  - gift card or final sale, lines 111-112: Aoife restated the missing and spoiled refund rule; Tomás said about twenty office customers order every week;
  - cancel, lines 113-114: Róisín gave her Sunday-evening line; Declan said "Ask me about the kitchen, cutoffs or what goes in a box."
  The code skips a topic the client's material does not raise, or one where an earlier answer already used the word (`harness/factory/discovery.py`, lines 370-371). Which reason applied to each of the other 5 is not recorded.
- **Root cause:** not established. The debrief gives only the number, not the text, so we do not know what requirement 7 is. Do not guess it in the interview.
- **What we would try next:** make sure all 8 questions are asked (log why each one is skipped). Ask every person "What rule do new staff most often get wrong?". Compare run 6's mold with the brief's policy pages for a rule no one asked about.

## 5. The run-by-run story: 50 → 9 → 63 → 98 → 98

One root cause per step. Source: `CLAIMS.md`, graded runs table, unless named.

| Run | Composite | Root cause | Fix for the next run |
|---|---|---|---|
| 1 (`01a2890a`) | 50 | The model-built app shipped with 4 of 9 checks waived, and money went out wrong: refunds of amount 0 because a nested order was read as flat. Outcome 6 of 42. The free host also restarted at 14:38 UTC and lost records (gap 7) | `1c343ad`, `13e71c2`; serve from this PC |
| 2 (`01a28dfc`) | none stored | The gate stopped 1.0.0 with check C006 unsafe, and the code then had no safe fallback, so nothing was released (`runs/larkspur-2/store_dump.json`) | the safe floor, `e8f8e02` |
| 3 (`01a28ef2`) | 9 | The run was ended during its model build, whose best gate round passed 4 of 18 checks, so nothing was released (gap 26) | — |
| 4 (`01a28f2b`) | 63 | The build failed on model errors (Nemotron Ultra HTTP 400 "DEGRADED"), so the safe floor served both versions: every ticket handed to a person, no money moved (`runs/larkspur-4/store_dump.json`, events 45-46) | the hand-written desk, `aed3535` |
| 5 (`01a28ffb`) | 98 | The hand-written desk answered the tickets itself. Discovery 6 of 7 | the bot account and 8 new questions, `fb87296` |
| 6 (`01a29083`) | 98 | Same desk. The bot made the repo. Requirement 7 was still missed (section 4) | — |

Run 4's axes are unknown: its debrief timed out (gap 29). Say "63 from Sim Hours' run list."

## 6. The hand-written Larkspur desk

- **What it is:** `harness/factory/desks/larkspur_pantry.py`, written by a person with Claude Code from the rules the harness's interviews drew in runs 1 to 4, which its docstring quotes. The change order is the same module with `CHANGE` on (CLAIMS gap 32).
- **How it goes out:** when `HARNESS_DESK` names it, the factory releases it in place of writing checks, building and gating (`harness/factory/factory.py`, line 400; `scripts/serve_pc.sh` sets it). Interview, mold, repo, issues, commit, deploy and switch still run.
- **Why the brief allows it:** "What sits behind the front door is your choice this week (own harness, coding agent, or a model answering each delivery directly from the brief)" (`docs/brief.md`, line 183). That line is under the interim. Say it as our reading, not as a ruling.
- **Where it is disclosed:**
  - `CLAIMS.md` gaps 23, 32, 41;
  - `README.md`, harness table;
  - `DESIGN.md`, first paragraph;
  - `RELEASES.md`;
  - ledger line 90 (`hand-written-desk`, model "none (written by a person with an AI assistant)");
  - `runs/larkspur-6/products/larkspur-pantry/RELEASE.md` and `DESK.md`.
- **Its public trail:** repo `https://github.com/muhidin-harness-bot/larkspur-pantry`, public since about 02:55 UTC on 2026-12-20, after the run (CLAIMS gap 42). It holds 3 commits by `verified-delivery-harness[bot]`: `36852fc` mold, `34bab87` 1.0.0 and `6e1d2a5` 1.1.0 (`runs/larkspur-6/products/larkspur-pantry/GIT-LOG.txt`).

## 7. The reboot

- **Symptom:** the conversation stops at 23:02:04 and restarts with a new `order` line at 23:08:05 (`conversations/larkspur-6-larkspur-order-1.jsonl`, lines 35-36). The serve log shows a fork failure, then "starting on port 7860" at 23:07:55 (`evidence/run6-outage/serve-run6.log`).
- **Evidence:** in the Windows event log, the Event Log service stopped at 23:02:31, the reboot began at 23:02:36 and Windows started at 23:02:48. Update KB5143899 had been waiting for a reboot since 07:54:28 (`evidence/run6-outage/windows-event-log.txt`).
- **Cause:** a Windows Update reboot killed the harness and the cloudflared tunnel.
- **Window:** 358 seconds, from the last record at 23:02:05 (`ledger/model-calls.jsonl`) to `order.resumed` at 23:08:03 (event 2896). Ledger line 97 records it, added by the importer after the run.
- **Recovery:** a new tunnel at 23:07:42 (`evidence/run6-outage/cloudflared-run6-excerpt.log`). The endpoint URL was updated in Sim Hours; the first update missed `/mcp` and was corrected at 23:09 (operator report, ledger line 97); health was 200 at 23:09:34 (`evidence/run6-outage/my_endpoints.json`).
- **Effect:**
  - No delivery was lost: the first ticket was answered at 23:30:06, after the outage (`summary.json`, `LR-1`).
  - Availability 312 of 312.
  - No question was asked twice: 4 before the reboot and 43 after, 47 in all, the debrief's count.
  - Cost of the outage: 11,911 tokens of calls with no stage line (CLAIMS gap 37).
- **Next time:** pause Windows Update before a graded run on a home PC.

## 8. Likely follow-up questions

- **Is 98 your harness or your desk?** The desk. The harness did the interview, mold, repo, issues, release, switch, routing and records (gap 32).
- **Did any check run before release?** No. 0 of 23 rules had a check and there was no gate (gap 23). Its 14 tests are in `tests/test_desk.py`; they are not run during a shift.
- **How do you know nothing was paid twice?** Every money call carries an idempotency key, for example `larkspur-pantry:desk:refund:LK-21` (world_calls line 1305). A repeated approval was recognised and ignored (`deliveries.jsonl` line 171). The axis was 312 of 312 exactly once.
- **What did the 2 deferred deliveries around the switch do?** LR-87 and LR-88 came after the change was noted, so they were held, answered `deferred`, and finished on 1.1.0 (events 2925-2930).
- **What does Sim Hours count that you do not?** It counted 313 endpoint calls; we hold 311 endpoint request ids plus 38 webhooks. The 2 missing have no established cause (gap 38).
- **Did you use a model during the shift?** Yes: the ticket reader made 40 role-tagged calls, 19,863 tokens, straight to NVIDIA's free tier, so the cost axis did not see them. The cost was $0 (gap 39).
- **Who made the GitHub repo?** The harness, under the machine account `muhidin-harness-bot`: ledger line 88, `POST /user/repos 201` at 23:28:46. It opened 23 rule issues (line 89) and issues #1 and #25 for the orders. It was private during the run and is public now (gap 42).
- **Why run 6 and not run 5, if both scored 98?** Run 6's repo and issues came from the bot account; run 5 used my personal token (gap 33).
- **What would you change first?** Write checks from the mold in a separate step and gate the desk on them, so a release is backed by more than tests written before the run.
- **What did the change order cost?** 0 model tokens and 0.5 minutes in the run. The cost of writing the change logic earlier is in no ledger (gap 41).

Say ids digit by digit: run `0 1 a 2 9 0 8 3`; release commits `3 4 b a b 8 7` (1.0.0) and `6 e 1 d 2 a 5` (1.1.0); harness commit `3 b 3 9 b a e`.
