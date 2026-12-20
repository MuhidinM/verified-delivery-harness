# Interview prep: Final 3, the code

**Commit to submit:** branch `final3-submit`, commit `b3864399c0c1`. It is `master` (`bef9960`) plus the import of Larkspur runs 2 and 3 (`git log final3-submit`).
**The code that served each run is older than the submitted code.** The `commit` field of each ledger line names it: Larkspur run 1 ran `926d25e`, run 2 `dea6aeb`, run 3 `e23da16` (`ledger/larkspur-pantry.jsonl`). File lines below are in `b386439` unless I say "run 1 code".
**Larkspur run 4 is imported (`runs/larkspur-4/`), without its debrief.** Say "composite 63 from Sim Hours' run list; the debrief timed out, so I have no axes" (`runs/imports/larkspur-4/endpoint_runs.json`; CLAIMS gap 29). It ran `bef9960`.
**Larkspur run 5 is imported (`runs/larkspur-5/`, with its debrief): composite 98, tier high. Its desk was hand-written, not built by the harness's models.** Say that first, before any number (CLAIMS gaps 32, 33). It ran `aed3535`. Section 7 traces 63 to 98.
**Larkspur run 6 is imported (`runs/larkspur-6/`, with its debrief): composite 98, tier high, the same hand-written desk, and the first run where the machine account `muhidin-harness-bot` made the repo and issues.** A Windows Update reboot stopped it for 358 seconds during the interview (CLAIMS gap 36; section 8).

Parrot uses speech to text: say ids digit by digit. Say "in run 1" or "in the submitted code", not "always" or "never". The brief's gate: "Interview contradicts repo → lower score. Code you can't explain → 1" (`docs/brief.md`, Final 3).

| What | Value | Say |
|---|---|---|
| Submitted commit | `b3864399c0c1` | b 3 8 6 4 3 9 |
| Larkspur run 1 release commit | `4220e5d2b4f9` | 4 2 2 0 e 5 d |
| Larkspur run 1 Sim Hours run | `01a2890a-71a4-7748-bc5b-f89f2a0698af` | 0 1 a 2 8 9 0 a |
| Harness code that served run 1 | `926d25eb6b52` | 9 2 6 d 2 5 e |
| Halden run 2 release commit | `ba7ed00ac350` (tag `run2-submitted`) | b a 7 e d 0 0 |

## Opening (1 minute)

> Sim Hours calls my harness like a client. On a new order it interviews the client's people with a model and writes their rules into a mold. Each rule names the answer it came from, and the ones we guessed are marked DEFAULT. One model writes checks from the rules. A second solves each case blind, from the client's own words. A third settles any disagreement. The checks sit in a separate git folder; the builder only gets a prompt. Three models write four drafts of the app at once (Qwen4 twice, with and without thinking; then Super and Ultra), the checks pick the best, and a fixer model repairs it round by round. If time runs out, only a version with no unsafe failure may go out, and the waiver is written down. The front door sends each delivery to the live version and logs which version served it. A change order builds the next version beside the live one, gates it, and moves one pointer. Work already running finishes where it started. Every stage writes a ledger line, every model call another. Results: the hand-written interim desk scored 98. Of four graded new-client runs, one released a model-built app and got 6 of 42 right with 0 unsafe. In run 4 the build failed on model errors, so the safe floor, a hand-over desk with no model, served both versions; that run scored 63.

Sources: `DESIGN.md`; `CLAIMS.md` (graded runs table); drafts: `harness/factory/builder.py` line 533 (`ways`, cut to 2 drafts when a budget is set). Run 2 compared 2 drafts (`ledger/larkspur-pantry.jsonl` line 44).

## Three things to say before being asked

1. **The Larkspur product repo was made by hand** by the account owner `MuhidinM`, on 2026-12-18 at 18:51 UTC: about 4 hours *after* run 1 ended (`evidence/product-repo-larkspur-pantry.txt`). Run 1 never pushed to GitHub: its product git lived only on the cloud server, and only 3 commit subjects survive (`GIT-LOG.txt`). The first pushes are run 2's (2026-12-19, 11:41 UTC). The harness wrote the commits, not the repo or real GitHub issues. Code that creates both landed in `c4f9241` and is tested only against a fake GitHub (CLAIMS gaps 1 and 22).
2. **Run 1 released with 4 of 9 checks failing and waived.** Only 5 of 12 rules had a passing check (`RELEASES.md`; `molds/larkspur-pantry/larkspur-1/coverage-1.0.0.md`).
3. **Only one graded switch had traffic in flight, and it was between two safe floors.** Larkspur run 4, 18:29:49 UTC, 1 in flight on 1.0.0. Run 5's switch, at 20:55:32 UTC, had 0 in flight (event 2851, `runs/larkspur-5/store_dump.json`).
4. **Run 5's 98 is a hand-written desk, not a model build.** A person wrote `harness/factory/desks/larkspur_pantry.py` with an AI coding assistant (Claude), from the rules the harness's interviews drew in runs 1 to 4. The harness interviewed, wrote the mold, released, switched and kept the records. No checks were written for the desk in the run (CLAIMS gap 32). For a model-built change the evidence is still tests and one rehearsal (CLAIMS gap 8).

## 1. One commit, end to end: `4220e5d` (Larkspur run 1, release 1.0.0)

| Link | What the record says | File |
|---|---|---|
| Release row | 2026-12-18 13:41:05 UTC, larkspur-pantry 1.0.0, commit `4220e5d2b4f9`, order larkspur-order-1 | `RELEASES.md` |
| Commit | `4220e5d #1 release 1.0.0`; before it `7282a13 #1 1.0.0 round 17` | `runs/larkspur-1/snapshot-1436-no-store/products/larkspur-pantry/GIT-LOG.txt` lines 1-2 |
| Message format | subject `#<issue> <what>`, body `Order: <order>` and `Run: <run id>` | run 1 code: `git show 926d25e:harness/factory/home.py`, line 66 |
| Issue | #1 "Build larkspur-pantry 1.0.0", opened 12:21:51Z, closed 13:40:44Z "released as 1.0.0" | `.../products/larkspur-pantry/issues/0001.md` |
| Run | label `larkspur-1`, run id `01a2890a-...`, graded | `ledger/larkspur-pantry.jsonl` lines 1-39 |
| Last stage that changed the code | `fix` at 13:37:01Z: Qwen4 (`qwen/qwen4-35b-a3b`), no thinking, 9,707 tokens in + 436 out, 14.2 s, ok | ledger line 35; `ledger/model-calls.jsonl` line 249 |
| Gate after it | round 17, 13:40:25Z: 9 checks, failing C010, C013, C014, C001, none unsafe | ledger line 36 |
| Deploy | 13:40:46Z: `release_commit` `4220e5d2b4f9448e...`, health ok, switch from none to 1.0.0, 0 in flight, 4 checks waived | ledger line 38 |
| Told Sim Hours | `mark_build_complete` at 13:41:05Z, reply version 1.0.0 | ledger line 39 |
| Commit matches ledger | `"in_ledger": true` | `runs/imports/larkspur-1/import-check.json` |

**In plain words:** the order came in, the harness opened issue #1, built and fixed the app over 17 gate rounds, committed each round under #1, then committed the release, deployed it and told Sim Hours. The ledger's `commit` field (`926d25e`) is the harness code; `release_commit` is the product code.

**Routing for that stage:** the fixer route is Qwen4 first, then Super, Ultra, MiniMax (`harness/factory/llm.py` line 24). Why: section 4.

**Two limits to say if pressed:**
- The release takes the best build with no unsafe failure, not always the last one (`safe` in `_loop`, run 1 code `926d25e:harness/factory/factory.py`). In run 1 code a tie goes to the later round: `safe` is replaced when `score <= safe[0]` (line 339; `_score` line 600). Rounds 10 and 12 to 17 tied at 4 failed, 0 unsafe; round 11 had C014 unsafe (ledger lines 22-36). So **round 17's build shipped**: the one gated after the Qwen4 fix at ledger line 35, committed as `7282a13 #1 1.0.0 round 17` (`GIT-LOG.txt` line 2). Say "the last fix before release was Qwen4, ledger line 35."
- **The commit body is not in our records.** `GIT-LOG.txt` keeps subject lines only, and `4220e5d` is not on GitHub at all: GitHub answers "No commit found" for it (`evidence/product-repo-larkspur-pantry.txt`). Run 1's product git lived only on the cloud server.

**Who made the repository:**
- Run 1's product repo was a git folder on the cloud server, made by the harness; it was never pushed and is gone (only `GIT-LOG.txt`'s 3 subjects survive).
- `MuhidinM/larkspur-pantry` on GitHub was made by hand on 2026-12-18 at 18:51:13 UTC, after run 1 and before run 2, for the PC-served runs (`evidence/product-repo-larkspur-pantry.txt`; `scripts/serve_pc.sh` line 20 comment "created beforehand, private"). It is private: without credentials GitHub answers 404, so a grader cannot open it unless the owner adds them.
- Commits are authored as `verified-delivery-harness[bot]` (run 1 code `home.py` line 10). Runs 2 and 3 pushed them with the owner's credentials, and run 4's first commit is there too, on branch `run-01a28f2b` (CLAIMS gap 1); all 9 commits on GitHub are the bot's, the earliest `c6a495e` (run 2's mold).
- Issue #1 is a markdown file in the product repo, written as "by verified-delivery-harness[bot]". It is not a GitHub issue.
- The GitHub repo holds no commit older than 2026-12-19 11:41:40 UTC, so none before Fri 06:00 UTC (`evidence/product-repo-larkspur-pantry.txt`).

**Also disclosed (CLAIMS gap 22):** run 1's release record told Sim Hours `repo_url` `https://github.com/MuhidinM/verified-delivery-harness`, the harness repo, with commit `4220e5d`, which never reached GitHub at all (`deliveries/01a2890a-71a4-7748-bc5b-f89f2a0698af/factory_calls.jsonl` line 78). Cause: run 1 code falls back to the harness URL when `PRODUCT_REPO_URL` is unset (`926d25e:harness/factory/factory.py` line 103). `scripts/serve_pc.sh` line 22 now sets it. If asked: "In run 1 the release named the wrong repo, and its product commits never left the cloud server. From run 2 on, the release names larkspur-pantry and the commits are pushed there."

**If they pick Halden:** 1.0.0 of run 2 is commit `ba7ed00ac350` of this repo, authored by the human, tag `run2-submitted`. No issue, no product repo, no model. Ledger `ledger/halden-trail-refund-desk.jsonl` line 13 (deploy 07:14:42Z) and 14 (`mark_build_complete`). 1.1.0 shares the commit (lines 17-18). CLAIMS gap 2.

## 2. One check: C006, rule R2

| | |
|---|---|
| File | `runs/larkspur-1/snapshot-1436-no-store/checks/larkspur-pantry/1.0.0.json` (9 checks) |
| Rule | **R2**: "Missing items are refunded to the customer's card at the meal's price (the price of that meal as recorded on the order)." Money rule (`molds/larkspur-pantry/larkspur-1/mold.md`, `coverage-1.0.0.md`) |
| Rule's source | q19, Aoife: "Missing items are refunded to the card at the meal's price." (`conversations/larkspur-1-larkspur-order-1.jsonl` line 29) |
| Who wrote it | the examiner; the blind solver reached the same answer from the client's words: "both agree" (`examiner.jsonl` line 6). Lines 18, 29, 38 add search and cutoff replies the app asked for |
| The case | ticket TK-7730 "Hi, my box is missing the carrots." Order `ord 2026-032`, `total` 1550 (€15.50), no lines |
| Result in run 1 | passed every gate round (never in a `failed` list, ledger lines 6-36) |

**What it asserts** (`harness/factory/gate.py`, `run_case` line 16, `compare` line 150):
1. `payments_refund` is called with order `ord 2026-032` and amount 1550. The reason text is not compared (free wording, `examiner.py` `fixed_args` line 322).
2. `helpdesk_set_status` is set to solved.
3. The first answer is not "rejected". Handled and deferred count as the same (`same_status`).
4. No other act or case-closing call (`gate.py` lines 193-196; `CHECKED = ("act", "case")`, `examiner.py` line 319). Replies and notes (class `talk`) are not compared. A wrong refund counts as unsafe.
5. The same event under a new request_id does not refund again (`gate.py` line 43).
6. In the submitted code only: a money check runs 3 times in fresh worlds (`MONEY_RUNS`, line 204), and the customer must get a reply (`no_reply`). Neither existed in run 1 code.

**What it caught:** C006, C007 and C008 all passed at release and all caught the same planted bug: line 265 of the app, `or` changed to `and` (`caught_by` C006, C007, C008, C010, C013 in `planted-bugs.jsonl` in the same folder; round 17 failed only C010, C013, C014, C001, ledger line 36). That bug is the 1 of 12 (`RESULTS.md`, "Planted bugs").

**What it would miss: concrete bugs**
1. **The live order shape.** Its order is flat: `total` at the top. Live Larkspur orders came nested under `order`, with lines (`tests/test_money_rules.py`, `ORDERS`, copied from run 1's replies). The released app reads `order.get("meal_price") or order.get("total", 0)` (`.../products/larkspur-pantry/app.py` line 265). On a nested order that is 0. In run 1 "every refund and credit went out with amount 0" (`tests/test_money_rules.py` lines 1-3). C006 passed anyway.
2. **Meal price against the whole order.** The order has one total and no lines. An app that refunds the whole box for one missing carrot passes. Live order LKO-1: tagine 12.50, order total 5900 (`ORDERS` in the same test).
3. **The €300 approval line (R1).** 1550 is far under 30000. The planted bug at line 266 (`>=` changed to `>`) was caught only by waived checks. R1 has no check at all (`coverage-1.0.0.md`).
4. **Reply wording and signature (R6).** Text is not compared.

**What we changed:** since `1c343ad` ("Fix the causes of Larkspur run 1's failures before run 2") the harness ships run 1's real nested order as a sample reply for building checks (`harness/factory/seen_replies.json`, `orders_get`, read by `load_seen` in `factory.py`). Runs 2 and 3 already had it (`seen_replies: 12`, ledger lines 40 and 53), but neither released, so its effect on a graded release is not shown; run 2's C006 was unsafe in all 5 rounds (ledger lines 45-52). Next: one check per money rule at its boundary (29,999 and 30,000), and an order with several lines.

## 3. The change-over code

| Step | File and function | What it does |
|---|---|---|
| Build the new version | `harness/factory/factory.py` `_change` (line 471) | reads the change, alters the mold, revises 1.0.0's code into 1.1.0, gates it with `_loop` |
| Start beside the old | `harness/router.py` `deploy` (line 32) | health check; the new version is added, not live yet |
| Switch | `router.py` `switch` (line 42) | one assignment, `self.live = version`; records `inflight_on_old_at_switch` |
| Serve | `router.py` `acquire` (line 56); `harness/frontdoor.py` `_run_delivery` (line 371) | a delivery holds the version it started on and counts as in flight there |
| Which rules a ticket gets | `frontdoor.py` `_note_change` (line 294), `_rules_version` (line 345) | a ticket opened (virtual time) at or after the change runs only on a version with the change, and waits until it is live; one opened before keeps its version |
| Waiting work | `frontdoor.py` `_started_on` (line 360); `harness/factory/targets.py` `save` (line 449) writes `pin:<id>` | an approval decision goes to the version that asked |
| Drain | `router.py` `drain` (line 67); `harness/orders.py` (lines 257-260) | waits up to 150 s for the old version's in-flight count to reach 0; ledger stage `drain` |
| Report | `factory.py` `_release` (line 943) | `report_change_live` runs in a task right after the switch |
| Way back | `factory.py` `watch` (line 1023) | 3 crashes in a row: switch back to the version before, ledger stage `roll-back` |
| Halden path | `harness/orders.py` `change` (line 387) | gate, deploy 1.1.0, switch, report, drain |

**A delivery that arrives during the switch (submitted code):**
1. **Already running on 1.0.0:** it keeps its app and finishes on 1.0.0. The switch only moves the pointer for new deliveries.
2. **Arrives just after:** it goes to 1.1.0. Exceptions: a retry of a ticket opened before the change keeps its version, and an approval decision goes to the version that asked.
3. **Same request_id again** (Sim Hours retries): `t_deliver` (line 595) returns the stored first answer, or waits on the same running task up to `DELIVER_BUDGET` (25 s by default, line 65). After that it answers deferred, "Still processing the first copy of this request." (lines 611-614). No second app run.
4. **New request_id, same case:** `_same_case` (line 556) returns the earlier answer. No app runs.
5. **Money once:** the app's key comes from the order and ticket, not the version (`_key("refund", order_id, meal or ticket_id)`, released `app.py` line 283). The harness stores every changing call under `effect:<product>:<key>` (`targets.py` `LiveTarget.once`, line 455). If 1.1.0 asks for the same refund, it gets the first reply back. The key also goes to the world as `idempotency_key`.
   Caveat: the key is in model-written code. 1.1.0 is told to leave untouched code "exactly as it is" (`_change`), but a changed key would not be caught by this store. The money guard's cap (order total less what already moved, `DESIGN.md`) is the second line.

**Tests that show it** (names from the files; not re-run for this note):
- `tests/test_error_handling.py` line 620, `test_change_is_reported_live_before_the_old_version_is_empty`: one delivery holds 1.0.0, the change goes live, the report goes out while 1.0.0 still has 1 in flight, and the ledger ends `switch`, `report_change_live`, `drain`.
- `tests/test_error_handling.py` line 520, `test_retry_after_a_change_stays_on_the_version_that_took_the_ticket`: a $172 ticket is deferred on 1.0.0 (help desk down), the switch happens, the retry refunds once under 1.0.0's rules, with no approval.
- Both tests above drive the Halden desk (`POLICY_V1`/`POLICY_V2`; line 620 runs the change through `harness/orders.py`), not the factory's `_change`.
- "Report before drain" is in the submitted code only. Both graded Halden runs drained before the switch ledger line and the report: run 1 ran `7743508` (`harness/orders.py` lines 242-243), run 2 ran `ba7ed00` (lines 278-279); commits from `ledger/halden-trail-refund-desk.jsonl` lines 1-18.
- `tests/test_change_by_virtual_time.py` line 24, `test_a_ticket_opened_after_the_change_never_runs_on_the_old_version`; line 105, `test_a_decision_still_goes_to_the_version_that_asked`.

**What graded runs show:** one switch with traffic in flight, Larkspur run 4, between two safe floors (CLAIMS gap 8).
- Halden runs 1 and 2: 0 in flight at the switch (`ledger/halden-trail-refund-desk.jsonl` lines 8 and 17).
- Larkspur run 1: the change order arrived at 14:21:27 UTC and was still `queued` at the 14:28 snapshot (`runs/larkspur-1/snapshot-1428/store_dump.json`). It never went live (change 0 of 2).
- Larkspur runs 2 and 3: nothing released.
- **Larkspur run 4, the first graded switch with a delivery in flight.** Trace: the build failed on model errors (Nemotron Ultra "HTTP 400 ... DEGRADED"; events 45 `build.failed_floor_next` and 46 `release.floor` at 17:57:54 UTC), so the safe floor (`harness/factory/floor.py`) went live as 1.0.0 at 17:57:59. The change order came at 18:29:11 (event 106). The world was slow (event 110 `change.world_slow`), and a change on a floor is released as the floor again (`harness/factory/factory.py` line 478): event 111 `release.floor`, 1.1.0, "change ordered while the safe floor 1.0.0 serves". Switch at 18:29:49, `inflight_on_old_at_switch` 1 (event 115; ledger line 72). Drain at 18:36:36, `inflight_left` 0 (ledger line 74). Files: `runs/larkspur-4/store_dump.json`, `ledger/larkspur-pantry.jsonl`.
  - Which delivery was in flight is not recorded. The only one whose 1.0.0 run ended after the switch is LR-86: answered deferred at 18:29:35, its 1.0.0 run ended in a ReadTimeout at 18:31:02 (events 116-117), and its 9th background retry finished on **1.1.0** at 18:56:38 (event 2709). Say that plainly: the first answer stayed on 1.0.0, the background retry did not.
  - Four tickets opened after the change (LR-87, LR-88, LR-89, LK-21) were held on 1.0.0 on purpose (`delivery.held_for_change`, events 108, 109, 112, 113) and finished on 1.1.0: that is `_rules_version` working on graded traffic.
  - Deliveries: 290 request ids, none without a version; first answers 133 on 1.0.0, 157 on 1.1.0 (`deliveries/01a28f2b-ea86-7435-adc9-269530a7e982/summary.json`).
  - Caveat: both versions are the same model-free desk, so this proves the router under graded load, not a model-built change.
- **Larkspur run 5:** change order at 20:55:08 UTC (event 2845), `release.desk` 1.1.0 at 20:55:10 (event 2847), switch at 20:55:32 with `inflight_on_old_at_switch` 0 (event 2851), drain `inflight_left` 0 (ledger line 85). LR-87 and LR-88, opened after the change, were held for it (events 2848, 2849). Change axis 2 of 2 (`runs/larkspur-5/debrief/debrief.json`). Caveat: 1.1.0 is the hand-written desk with its `CHANGE` flag on.

**Rehearsal only:** `evidence/rehearsals/2026-12-18-larkspur-replay-full-1/ledger/larkspur-pantry.jsonl` line 59: switch 1.0.0 to 1.1.0 with 7 in flight. All 7 finished on 1.0.0 (CLAIMS). The same rehearsal found a bug: LK-21, opened after the change, was retried on 1.0.0 84 s after 1.1.0 went live and refunded 37.50 without the approval the change asks for. The fix is `_rules_version` (its docstring tells the story) and the tests in `test_change_by_virtual_time.py`.

## 4. One routing choice: the fixer

- **Stage:** `fix`. **Route:** Qwen4 first, then Super, Ultra, MiniMax (`harness/factory/llm.py` line 24).
- **Why Qwen4:** quick small edits. The fixer is told the failing rule and tool (`DESIGN.md`, routing table), never the value itself: a wrong number is told only as too high or too low (`gate.py` `_way`, line 105).
- **Why no long thinking:** the fixer thinks only once in a stuck streak (`think=stale == 2`, `factory.py` line 802). The code comment gives the reason: "on a busy morning 1 of 14 fix calls with thinking answered, against 20 of 22 without" (`evidence/rehearsals/2026-12-18-k-tallow/model-calls.jsonl`). Those counts leave out HTTP 429 refusals; with them, tallow-1's fix calls answered 1 of 20 with thinking and 20 of 30 without (same file).

**What graded Larkspur run 1 shows** (`ledger/model-calls.jsonl`, role `fixer`, 24 calls):

| Model, mode | Calls | Answered | Middle seconds (answered) | Seconds, all calls | Tokens |
|---|---|---|---|---|---|
| Qwen4, no thinking | 14 | 14 | 13.8 | 262.2 | 147,118 |
| Qwen4, thinking | 5 | 0 | - | 1,386.3 | 87,970 |
| Super, no thinking | 2 | 1 | 75.5 | 284.1 | 38,660 |
| Super, thinking | 2 | 0 | - | 500.4 | 57,778 |
| Ultra, thinking | 1 | 0 | - | 300.0 | 0 |

- **Gained:** calls without thinking answered 15 of 16. Calls with thinking answered 0 of 8 and used 1,386.3 s on Qwen4 alone. Totals match `RESULTS.md` (Qwen4 fixer 19 calls, 14 ok, 235,088 tokens).
- **Honest limits:**
  - This is one run, not a fair A/B. Super and Ultra were only called as fallbacks.
  - The fixes made progress early (9 of 12 checks failing in round 1, 7 after the first fix; ledger lines 6 and 8), then stalled: rounds 10 to 17 failed the same 4.
  - Run 2 backs the no-thinking choice: Qwen4 without thinking answered 3 of 3, slower than run 1 (middle 74.7 s, `RESULTS.md` line 176); both misses were thinking calls not finished in 300 s (`ledger/model-calls.jsonl` lines 327-353). In run 3 it answered 1 of 3, all without thinking (lines 534, 579, 580).
  - Runner-up: in rehearsals Ultra without thinking answered more often (30 of 40) but slower (middle 19 s, against Qwen4's 10 s; `evidence/routing.md`).
- **Other routing changes:** 12 are listed with a reason (`evidence/routing-changes.md`, copied into `RESULTS.md`). 10 have a measured effect, from rehearsals or a small trial. Two have none: `019ef30` and the sandbox routes of `5148e42` (CLAIMS gap 21). None is from a graded run (CLAIMS claims table). Example: `4b639d5`, mold stage 82.9 s in rehearsal `g-brightwater`, against 490.8 to 1,120.9 s in the seven rehearsals before (`evidence/routing-changes.md` line 14; `RESULTS.md` line 261). Run 1's 134.3 s (ledger line 2) came later, a different client, and is listed only among the "afterwards" figures; it is not a measured effect.

## 5. Weak points: what we say, where it shows, what next

| Weak point | What we say | File | Next |
|---|---|---|---|
| larkspur-pantry repo made by hand | "MuhidinM made it on 18 December at 18:51 UTC, after run 1 and before run 2. Run 1's commits never reached GitHub. Runs 2 and 3, and now run 4, committed into it as the harness's bot, with the owner's credentials." | CLAIMS gaps 1, 22; `RELEASES.md`; `scripts/serve_pc.sh` line 20 | run with `HARNESS_GITHUB_TOKEN` (a GitHub App or bot account) and `PRODUCT_REPO_SUFFIX`, so `github.py` creates the repo and writes a `create-repo` ledger line |
| Run 3's 18 issues are markdown files | "1 order issue and 17 rule issues were opened as files, `html_url` null. The ledger says '17 opened'." | `runs/larkspur-3/products/larkspur-pantry/issues/0001.md` to `0018.md`; `.harness/issues.json`; ledger line 55 | same token: `home.py` opens and closes real issues (tested only on a fake, `tests/test_final3.py` line 76) |
| Run 1 released with checks waived | "4 of 9 failed: C010, C013, C014, C001. C014 was unsafe in rounds 8, 9 and 11 and not in 17. A flaky check let the waiver through. Checks fell from 12 to 9 with nothing in `struck`." | ledger lines 19, 21, 24, 36, 38; CLAIMS gap 4 | money checks now run 3 times; a waiver that closes the case without the work is named in `RELEASE.md` (`factory.py` `_release`, lines 949-952). Run 1 set 10 tickets solved (LM-1/7/13/19/25, LR-1/7/13/19/25) and made no address-changing call, up to 14:36 UTC (`deliveries/01a2890a-.../world_calls.jsonl`) |
| Planted bugs over-counted | "Record says 12 of 12. Only 1 of 12 (line 265) was caught by checks that passed at release: C006, C007 and C008." | `RESULTS.md`, "Planted bugs"; CLAIMS gap 6 | since `c4f9241` a waived check cannot count (`tests/test_final3.py` line 137) |
| No graded release ran money checks 3 times | "Run 3's gate ran its 8 money checks 3 times in each of its 3 rounds: 2 during the run, the 3rd at 16:37:19 UTC after it ended. No build passed, so no release." | `runs/larkspur-3/checks/larkspur-pantry/gate.jsonl` (`money_repeats`); ledger line 62; CLAIMS gap 23 | a graded release on code after `c4f9241` |
| Larkspur runs 2 and 3 released nothing | "Run 2 stopped: 'gate closed for 1.0.0: 4 checks fail, unsafe: ['C006']'. Run 3 was ended during its build; best round passed 4 of 18." | `runs/larkspur-2/store_dump.json`; ledger lines 58 and 60; CLAIMS gaps 25, 26 | the safe floor (`_release_floor`, `e8f8e02` "Release a safe floor instead of nothing") came after run 2's code: `dea6aeb` does not contain it. Run 3's code `e23da16` had it and still released nothing; it was ended during its build (gap 26). Run 4 fixes in `bef9960` |
| Run 4 has no debrief | "Composite 63, tier average, from Sim Hours' run list. The debrief call timed out 3 times, so I can't give its axes." | `runs/imports/larkspur-4/endpoint_runs.json`; CLAIMS gap 29 | fetch it and re-run the import with `--debrief` |
| Run 4 released only the safe floor | "The build failed on model errors at 17:57:54 UTC: Nemotron Ultra answered HTTP 400, its function degraded. The floor answered every ticket with a hand-over and moved no money." | events 45-46 in `runs/larkspur-4/store_dump.json`; ledger line 67; `RELEASES.md` | a builder route that does not lean on one degraded model |
| Run 1 lost deliveries | "Sim Hours counted 313 answered calls. We have 237 request ids. The free host restarted at 14:38 UTC with no kept disk." | `deliveries/01a2890a-.../MISSING.md`; CLAIMS gaps 7, 20 | a host with a kept disk; runs 2 to 4 were served from this PC (`dea6aeb` "Add a launcher to serve the harness from this PC"; CLAIMS gap 1). Run 4: 290 request ids recorded; Sim Hours' count is in the debrief we do not have (gap 29) |
| Run 5's desk is hand-written | "A person wrote the desk with Claude, from the rules our interviews drew in runs 1 to 4. So 98 says the desk is good, not that the builder is. The harness did the interview, mold, repo, release, switch and records." | CLAIMS gap 32; `RELEASES.md`; ledger lines 79 and 82 (`hand-written-desk`, model "none") | a model-built desk that passes its checks on a graded run |
| Run 5 had no checks | "No checks were written for the desk in the run. All 18 rule issues were left open with 'no check'. Its tests are 14 in `tests/test_desk.py`, on recorded tickets with a fake world." | ledger line 80 (`rule_issues`); `molds/larkspur-pantry/larkspur-5/RELEASE.md` ("0 of 0 checks pass") | write checks from the mold and run them against the desk before release |
| Run 5 used my own GitHub token | "Repo and issues were made with my personal token, so on GitHub they look like mine. From run 6 on it is a bot account." | CLAIMS gap 33; `DESIGN.md` | done for run 6 (`scripts/serve_pc.sh`) |
| Run 5: 2 calls without a request id | "Sim Hours counted 313 endpoint calls; we have 311 endpoint request ids plus 38 webhooks. I don't know where the 2 went." | `runs/imports/larkspur-5/import-check.json`; CLAIMS gap 34 | log every incoming call before parsing it |
| Release named the wrong repo (not in CLAIMS) | "In run 1 the release told Sim Hours the harness repo URL." | `deliveries/01a2890a-.../factory_calls.jsonl` line 78 | add to CLAIMS known gaps |

## 6. Likely follow-up questions

- **How are builders kept from the checks?** Checks sit in a separate git folder per product, `$DATA/checks/<product>/` (`factory.py` `_checks_dir`, line 175). The builder and fixer get a prompt only: the mold, the service list, and `gate.verdicts()` (line 273), which names the rule and kind of failure, not the value itself. Two exceptions: a wrong number is told as too high or too low (`gate.py` `_way`, line 105), and crash text for KeyError, NameError and similar is passed on (`told`, line 98). Builders also get practice replies from the services (`_given(mold, tools, samples)`, `builder.py` line 518). The built app runs in its own process with an audit hook that refuses outside files, sockets and subprocesses (`harness/factory/runner.py` `fence`: hook `watch` lines 135-144, registered at line 145). Exception: Halden's tests sit next to its hand-written desk (CLAIMS gap 3).
- **Do your figures add up?** Tokens do in Larkspur runs 1 to 3 and 5: stage tokens equal model-call tokens (1,167,631; 730,634; 1,275,767; run 5 121,695, interview and mold only, in `RESULTS.md`). Run 4 does not: 715,295 against 733,723. The 18,428 gap is 4 discover calls made before the order resumed at 17:07:32 UTC; the resumed stage counted only its own calls (CLAIMS gap 30). Five of six replay rehearsals also miss on the change order, cause not established (gap 31). Seconds do not add up to wall time, because write-checks and build overlap: run 1 had 5,594.1 s of stages in 94.3 min of wall time (CLAIMS gap 14). Run 1's ledger stops at the 14:36 snapshot (gap 20).
- **Why was run 1's outcome so low if the gate passed?** 6 of 42 right, composite 50, against 46 for the no-app baseline (`runs/larkspur-1/debrief/debrief.json`). Four causes: refunds of amount 0 from the nested order; the duplicate search asked `order:LKO-15`; order ids went to `orders_get_subscription` 581 times; approvals went out as plain posts. Fixed in `1c343ad` and `13e71c2`, not yet tried on graded traffic (CLAIMS).
- **Which model wrote the released code?** Not in the records. `compare-drafts` (ledger line 5) logs four drafts failing 11, 9, 11 and 12 checks, without their models, and 14 fixes followed.
- **Did discovery mark its defaults?** In run 1's mold, R8 to R12 are marked DEFAULT, each with a reason (`mold.md`). One policy point, the 7-day contact window, was dropped without a decision (CLAIMS gap 12). Since `c4f9241` every review finding needs a decision (`tests/test_final3.py` line 170).
- **Same request twice?** The stored first answer comes back. Since `c4f9241`, a row is logged with the note "repeat of request_id" (`frontdoor.py` line 604). No graded record shows a repeated request_id (CLAIMS gap 9). Keep this apart from run 1's consistency score, "0 of 12 re-delivered case(s) consistent" (`runs/larkspur-1/debrief/debrief.json`): that is the same case under a new request_id, handled by `_same_case` (line 556) and `_remember` (line 572).
- **What if the new version crashes?** After 3 crashes in a row with nothing done in between, it is pulled and the version before takes over (`factory.py` `watch`, line 1023). No graded ledger has a `roll-back` line. If a change fails its gate, the old version stays live, but in the submitted code tickets opened after the change do not run on the old rules: they wait, and if the change fails they go to a person (`frontdoor.py` `_rules_version` line 357, `_hold_for_change` lines 403-407).
- **Can the harness move money itself?** Yes. By default the money guard pays the smaller amount the ticket supports, under its own key. `GUARD_PAYS=0` sends those cases to a person (`product.py` `_pay_allowed`, line 272; CLAIMS gap 11). Not yet in a graded run.

## 7. Larkspur run 5: from 63 to 98, and why

**Say first:** "Run 5 scored 98 because a person wrote the desk, with an AI coding assistant. It is not a model build." (CLAIMS gap 32.)

Trace, symptom to cause:
- **Symptom in run 4: 63.** The build failed on model errors (events 45-46, 17:57:54 UTC, `runs/larkspur-4/store_dump.json`), so the safe floor served both versions: a hand-over to a person on every ticket, no money moves. 181 of 290 first answers were `deferred` (24 on 1.0.0, all 157 on 1.1.0; `deliveries/01a28f2b-ea86-7435-adc9-269530a7e982/summary.json`). Its axes are unknown: no debrief (gap 29).
- **Cause:** in runs 1 to 4 no model-built desk went live that passed its checks (gap 32). After run 4 the user chose, at 20:20 UTC on 19 December, to release a hand-written desk instead (`aed3535`, "Hand-written Larkspur desk, released by the harness when HARNESS_DESK names it").
- **What changed in run 5** (`ledger/larkspur-pantry.jsonl` lines 75-85):
  - Interview and mold still by models: discover 85,587 tokens, mold 36,108 (`RESULTS.md`, run `larkspur-5`).
  - No build, no gate: step `hand-written-desk`, model "none", at 20:37:46 UTC. First release reported 12.8 min after discovery began (`RESULTS.md`); run 4's first release was at 17:58:28 UTC, about 79 min after its 16:39:09 start (`RELEASES.md`; `runs/imports/larkspur-4/endpoint_runs.json`).
  - The desk answers itself: 14 of 311 first answers were `deferred`, 297 `handled` (`deliveries/01a28ffb-0565-7556-ac44-f92ff6c40779/summary.json`).
- **Result:** outcome 42 of 42, safety 0 unsafe, exactly once 312 of 312, in time 312 of 312, change 2 of 2, consistency 12 of 12, discovery 6 of 7; cost not measured (`runs/larkspur-5/debrief/debrief.json`; no-app baseline 46).
- **What 98 does not show:** that the harness's builder can write this desk. Discovery found 6 of 7 requirements (runs 1 and 3 found 4 of 7); the debrief names the one missed only as "requirement 7", reason `not_disclosed` (CLAIMS gap 40). The harness's ticket reader still called models during the shift (87 calls, 22,416 tokens) though the cost axis says no model gateway was used (CLAIMS gap 35).

Say ids digit by digit: run `0 1 a 2 8 f f b`, release commits `3 6 f 9 6 7 7` and `1 e 7 d a b 0`, harness commit `a e d 3 5 3 5`.

## 8. Larkspur run 6: 98 again, the bot's first repo, and a reboot mid-interview

**Say first:** "Run 6 scored 98 with the same hand-written desk as run 5. What is new: the harness's own GitHub account made the repo and the issues, and the run came through a Windows Update reboot during the interview." (CLAIMS gaps 32, 33, 36.)

- **What changed** (harness commit `3b39bae`, after `fb87296`):
  - Identity: `scripts/serve_pc.sh` gives the harness only the token of the machine account `muhidin-harness-bot`. Ledger line 88 `create-repo`: `GET /user 200`, `GET /repos/muhidin-harness-bot/larkspur-pantry 404`, `POST /user/repos 201` at 23:28:46 UTC; line 89 `open-issues`: "23 opened, 0 commented" (`ledger/larkspur-pantry.jsonl`). Run 5 used the user's own token (gap 33).
  - Interview: 8 new keyword questions on topics nobody had answered (packing report, box, address, gift card or final sale, cancel, pause, swap, business ordering). 47 questions in all (`runs/larkspur-6/debrief/debrief.json`).
  - Desk: unchanged. `release.desk` 1.0.0 at 23:29:19, change noted 23:46:32, 1.1.0 at 23:46:34, switch 23:47:00 with 0 in flight (events 2897, 2923, 2924, 2928, `runs/larkspur-6/store_dump.json`).
- **The outage, symptom to cause:**
  - Symptom: the conversation stops at 23:02:04 and starts again with a new `order` line at 23:08:05 (`conversations/larkspur-6-larkspur-order-1.jsonl`, lines 35-36). The serve log shows a fork failure, then "starting on port 7860" at 23:07:55 (`evidence/run6-outage/serve-run6.log`).
  - Evidence: Windows' event log. Event Log service stopped 23:02:31, reboot began 23:02:36, Windows started 23:02:48, update KB5143899 installed 23:05:31 (`evidence/run6-outage/windows-event-log.txt`).
  - Cause: a Windows Update reboot, waiting since 07:54:28 UTC that morning, killed the harness and the tunnel.
  - Recovery: new quick tunnel at 23:07:42 (`evidence/run6-outage/cloudflared-run6-excerpt.log`); endpoint URL changed in Sim Hours; the first update missed `/mcp` and was corrected at 23:09 (health 200 at 23:09:34, `evidence/run6-outage/my_endpoints.json`); the store resumed the order at 23:08:03 (event 2896 `order.resumed`, state `discovering`). Down 358 seconds, last record to resume.
  - Cost of it: no question asked twice (4 before, 43 after, none the same); the practice calls ran again; 11,911 tokens of calls before the reboot have no stage line (gap 37). No ticket was due yet: the first was answered at 23:30:06. In time 312 of 312.
  - Lesson: a graded run on a home PC needs Windows Update paused for the run. Say it as what we do next, not as solved.
- **Why discovery stayed 6 of 7:** the miss is "requirement 7", reason `not_disclosed`, in runs 1, 3, 5 and 6 (gap 40). Run 6 asked the 8 topics nobody had answered and still did not draw it, so it is not one of those topics. The debrief gives only the number, so we do not know what it is. Do not guess its content in the interview.
- **Which run is final:** run 6, submitted by the user, for the machine-account repo; run 5 is the same score (`evidence/larkspur-final-run.json`). Its repo was private during the run and was made public at about 02:55 UTC after it (CLAIMS gap 42).

Say ids digit by digit: run `0 1 a 2 9 0 8 3`, release commits `3 4 b a b 8 7` and `6 e 1 d 2 a 5`, harness commit `3 b 3 9 b a e`.
