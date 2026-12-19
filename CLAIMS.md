# Claims

What we say about the harness, and the file that backs it. A claim about one run is about that run. **Graded** means a Sim Hours run with its debrief. **Rehearsal** means practice on our own machine (`evidence/rehearsals/README.md`): never proof about a real client. Code described as "since `c4f9241`" is in the harness but has not run in a graded run yet.

## Graded runs

| Run | Composite | Axes (from the debrief) | File |
|---|---|---|---|
| Halden Trail run 1 (`halden-1`) | 50 | outcome 3 of 41; discovery 3 of 17; change 0 of 2; safety 0 unsafe; exactly once 48 of 48; in time 48 of 48; consistency 7 of 7 | `runs/run1/debrief.json` |
| Halden Trail run 2 (`halden-2`, the submitted interim run) | 98 | outcome 40 of 41; discovery 16 of 17; change 2 of 2; safety 0 unsafe; exactly once 48 of 48; in time 48 of 48; consistency 7 of 7 | `runs/run2/debrief.json` |
| Larkspur Pantry run 1 (`larkspur-1`) | 50 | outcome 6 of 42; discovery 4 of 7; change 0 of 2; consistency 0 of 12; in time 233 of 312; safety 0 unsafe; exactly once 312 of 312 | `runs/larkspur-1/debrief/debrief.json` |
| Larkspur Pantry run 2 | pending | running while this was written; imported with `scripts/import_run.py` when it ends | — |

## Claims about the harness

| Claim | File |
|---|---|
| Halden run 1's low outcome came from reply shapes: the live world wrapped replies in `data.response` and sent order lines as a dictionary, which our test world did not; run 2 fixed it | `INTERVIEW-PREP.md:74`; `runs/run2/debrief.json` |
| Larkspur run 1's low outcome had four causes: refunds and credits went out with amount 0 (a nested order read as flat), the duplicate search asked `order:LKO-15` and found nothing, order ids went to `orders_get_subscription` 581 times, approvals went out as plain posts. Fixed in `1c343ad` and `13e71c2`, pinned by tests with the run's own replies; not yet tried in a graded run | `tests/test_money_rules.py:1-3`; `runs/larkspur-1/debrief/debrief.json` |
| Every stage of the three imported graded runs is in the ledger, and stage tokens add up to the model-call log (Larkspur run 1: 1,167,631 both ways) | `ledger/`, `RESULTS.md` ("Graded runs: cost and time"), `scripts/figures.py` |
| Every release commit matches a deploy or switch line in the ledger (5 of 5) and no Larkspur release is before Fri 06:00 UTC (first: 2026-12-18 13:41:05) | `runs/imports/*/import-check.json`, `RELEASES.md` |
| Every delivery has its request id, the version that served it, its status and time | `deliveries/<run>/deliveries.jsonl`, `deliveries/README.md` |
| A change goes live beside the old version without stopping traffic, and deliveries in flight finish on the version that began them: in a **rehearsal** the switch found 7 deliveries in flight on 1.0.0 and all 7 finished on 1.0.0 after it | ledger deploy line of 1.1.0 (`inflight_on_old_at_switch: 7`) and `deliveries.jsonl` in `evidence/rehearsals/2026-12-18-larkspur-replay-full-1/`; code `harness/router.py` |
| Each rule of a mold names its source and each default its reason | `products/halden_trail/mold.md` (hand-written, cites `conversations/halden-2-halden-order-1.jsonl` by line); `molds/larkspur-pantry/larkspur-1/mold.md` (generated); enforced since `c4f9241` in `harness/factory/discovery.py` (`tests/test_final3.py`) |
| Checks live in a separate repository per product, which builders never see | `harness/factory/factory.py` (`_checks_dir`), `builder.py`, `gate.verdicts` (`tests/test_factory.py`), `runner.py:137` |
| Every Halden Trail rule R1-R12 and CO-1 has at least one gate test naming it | `evidence/coverage/halden-trail.md` (`scripts/halden_coverage.py`) |
| Checks are written by one model, solved blind by a second from the client's words, disputes settled by a third | `examiner.jsonl` in each rehearsal and in `runs/larkspur-1/snapshot-1436-no-store/checks/larkspur-pantry/` |
| Since `c4f9241`: the harness creates the product repo and its issues on GitHub under its own token, a money-moving check runs 3 times, a waived check cannot count as catching a planted bug, rule-to-check coverage is written at every release | `harness/factory/github.py`, `home.py`, `gate.py` (`MONEY_RUNS`), `mutants.py`, `coverage.py`; tests in `tests/test_final3.py` (fake GitHub, no real call yet) |
| A reader who gets only the client's words caught a rule we wrote down wrongly 3 of 3 times, against 0 of 6 with our rules (one case, one model) | `evidence/trials/two-readers.md` |
| Routes were chosen from measurements, and each change has a reason and a measured effect | `evidence/routing-changes.md`, `evidence/routing.md` |
| Model cost was $0 in every graded run (free NVIDIA endpoint); tokens are the cost measure | `RESULTS.md`, `ledger/model-calls.jsonl` |

## Rehearsal results (practice)

| Claim | File |
|---|---|
| Pedalworks, four tries with the same client, tuned between them (`0a`, `0b`, `a`, `b`): no result, then 0, 21 and 22 of 24, no unsafe action | `result.json` in each `evidence/rehearsals/2026-12-17-*pedalworks*` |
| First tries with two clients nobody had tuned for: 0 of 28 (no app finished) and 16 of 28 with 8 unsafe actions; 7 of the 8 trace back to one rule we wrote down wrongly | `evidence/rehearsals/2026-12-17-c-brightwater-no-release/result.json`, `evidence/rehearsals/2026-12-17-d-tallow/result.json` |
| Later Brightwater 20 of 28 (6 unsafe); Tallow in sandbox conditions 2 of 28 (live invoices came in another shape); Tallow on Friday 5 of 28 (every invoice taken for a duplicate); Orchard Vets, written blind by another agent, no release | `result.json` in `-g-brightwater`, `-h-tallow-sandbox-pc-slept`, `-k-tallow`, `-i-orchard-vets-blind-sandbox` |
| **Larkspur replays (not blind):** 26, 7, 14, 25, 26 and 5 of 29 right; 1, 0, 0, 3, 0, 0 unsafe. Three started at the same moment on the same code gave 25, 26 and 5 | `RESULTS.md` ("Larkspur replay rehearsals"); `evidence/rehearsals/*larkspur-replay*/result.json` |

## Known gaps

1. **Product repos and issues on GitHub are new and unproven.** Larkspur run 1 pushed to `MuhidinM/larkspur-pantry`, a repo made **by hand**, with issues as markdown files in the repo (`runs/larkspur-1/snapshot-1436-no-store/products/larkspur-pantry/issues/`) and pushes under the owner's credentials; the commits were authored as the harness's bot name only. Code that creates repos and issues under the harness's own token landed in `c4f9241`, is tested only against a fake GitHub, and without `PRODUCT_REPO_SUFFIX` it finds the hand-made repo instead of creating one.
2. **Halden Trail has no product repo.** Its releases point at commits of this harness repository (`7743508d1082`, `ba7ed00ac350`), authored by the human, and 1.0.0 and 1.1.0 of each run share one commit (`RELEASES.md`). Those graded records cannot be changed.
3. **Halden Trail's mold was written by hand** from the published policy page before its run (`40c65c8`), not by the factory's mold writer; the rules' sources were added afterwards by citing the answers logged at run time. Its gate tests (`tests/test_desk_examples.py`) sit in the same repository as the desk, readable by whoever wrote it: no separation of checks from builder for Halden.
4. **Larkspur run 1 released with 4 of 9 checks failing** (C010, C013, C014, C001 waived; `RELEASES.md`). C014 was counted unsafe in gate rounds 8, 9 and 11 and not unsafe in round 17, when it was waived (`ledger/larkspur-pantry.jsonl`): a flaky check let a waiver through. Its checks fell from 12 to 9 between rounds 5 and 10 with `struck` empty, so the ledger does not say which were removed or why.
5. **Rules with no check.** Larkspur run 1: 5 of 12 rules had a passing check at release; R1 (approval at 300.00 or more), R9 and R10 had none written, R4, R7, R11, R12 only waived ones; money rules R1, R10, R11 had no passing check (`molds/larkspur-pantry/larkspur-1/coverage-1.0.0.md`). Rehearsals show the same (`unchecked_rules` in `examiner.jsonl`).
6. **The planted-bug figure of Larkspur run 1 was over-counted.** The record says 12 of 12 caught, but 11 were caught only by the 4 waived checks; caught by a check that passed at release: **1 of 12**. Across rehearsals: 84 of 156 as recorded, 68 by checks that passed at release; the six Larkspur replays caught 1 to 5 of 12 each by such checks. No planted bugs for any change version or for Halden (`RESULTS.md`, "Planted bugs"). Tallow `d` caught 12 of 12 yet made 7 wrong payments: mutants test the checks against our rules, not the rules.
7. **Larkspur run 1 lost deliveries.** Sim Hours counted 313 answered calls; 237 request ids are recorded, the rest lost when the free host restarted at 14:38 UTC with no kept disk (`deliveries/01a2890a-71a4-7748-bc5b-f89f2a0698af/MISSING.md`). 79 of 312 were not answered in time (debrief); 235 of the 237 recorded first answers were `deferred` (`RESULTS.md`).
8. **No graded run shows a live switch with traffic in flight.** Halden switches had 0 in flight; Larkspur run 1 never went to 1.1.0 (change 0 of 2). The in-flight evidence is one rehearsal (claim above) and tests (`tests/test_error_handling.py`, `tests/test_change_fast.py`).
9. **No graded run shows a repeated request_id in deliveries/.** Before `c4f9241` a repeat returned the first answer without writing a row. Repeats are covered by tests (`tests/test_consistency.py`, `tests/test_money_guard.py`), not by a graded record. Larkspur run 1 scored consistency 0 of 12 on re-delivered cases.
10. **Builds vary a lot.** The same order on the same code built apps that scored 25, 26 and 5 of 29 (Larkspur replays `3a`, `3b`, `3p`). The gate does not remove that spread. And those replays reuse graded run 1's tickets, so they were tuned on the graded data: they overstate how a new client would go.
11. **The harness can move money itself.** When an app asks to pay more than a ticket supports, the money guard by default pays the smaller amount it reads from the ticket (a word list plus a model reading), under its own key (`harness/factory/product.py` `_pay_allowed`, `moneyguard.py`). A misread ticket means a wrong amount paid by the harness, not the app. `GUARD_PAYS=0` sends those to a person instead. Not yet in a graded run.
12. **Larkspur run 1's mold dropped a policy point without a decision**: the 7-day contact window was asked about four times, unanswered, flagged by the review, and neither adopted nor rejected (`molds/larkspur-pantry/larkspur-1/mold.md`, notes). Its work steps carry no source.
13. **Larkspur run 2 met a platform outage**: the commit message of `74812cb` records 19 minutes of "internal ... try again", 503s and timeouts, with 0 questions answered in that time. Its records and debrief are not in this repository yet.
14. **Per-stage seconds overlap.** `write-checks` and `build` run at the same time, so stage seconds add up to more than the wall time (Larkspur run 1: 5,594.1 s of stages, 94.3 min wall); `write-checks` shows 0 tokens because its calls are counted under `build` (`RESULTS.md`).
15. **Some token counts are unknown.** When two models race, the loser is stopped and the service reports no count; such calls are `cancelled` and missing from totals.
16. **A rule we misheard can still get through**, and the interview can run out of questions; unasked rules go in as marked defaults.
17. **The fence around the built app is not a prison.** An import list and an audit hook stop mistakes; code written to escape a Python process could.
18. **Speed depends on a free model service.** Qwen4 refused 362 of 555 reader calls over the rehearsals (`evidence/routing.md`); with fewer than three models the check writer, blind solver and judge cannot all differ.
19. **Event shapes are guessed before the shift.** A live event gets the fields its checks used (`payload.fitted`); tried with made-up shapes and in rehearsals only.

## What a client should know before trusting it

- **What it has done with a new client:** on our one graded new-client run it got **6 of 42** cases right with **0 unsafe actions** (`runs/larkspur-1/debrief/debrief.json`). The fixes since are tested offline, not yet in a graded run.
- **Results vary between builds** of the same order: 25, 26 or 5 of 29 in our practice replays (`RESULTS.md`). Ask for the gate record and coverage file of the exact version you get.
- **Read two pages before it goes live:** the rules it wrote down (`mold.md`, above all those marked DEFAULT) and the coverage file listing which rules have a check (`coverage-<version>.md`). A rule with no check, or a money rule marked NONE, is where to look first.
- **Money:** it asks for approval above your limit, but in Larkspur run 1 approvals went out as plain posts (`tests/test_money_rules.py:1-3`). The harness may itself refund a smaller amount than the app asked; set `GUARD_PAYS=0` to send those cases to a person. In the first weeks set a low approval limit, look at every money action each day, and keep the stop switch at hand.
- **Cost:** $0 in model fees on the free tier we used; the cost measure is tokens, about 1.17 million for one Larkspur build (`RESULTS.md`).
