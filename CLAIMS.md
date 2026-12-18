# Claims

What we say about the harness, and the file that shows it. A claim about one run is about that run. "Rehearsal" means a made-up client played by models on our own machine: practice, not proof about a real client.

## Halden Trail, run 2 (the submitted interim run)

| Claim | File |
|---|---|
| 40 of 41 outcomes right, no unsafe action, every request done exactly once, change order checks 2 of 2 | `runs/run2/debrief.json` |
| The first run got 3 of 41 right: the live systems wrapped their replies in a way our test world did not | `runs/run1/debrief.json` |
| No model was used and nothing was spent on models | `runs/run2/ledger/` |
| Every delivery has its id, the version that served it, the status and the time | `runs/run2/deliveries/` |

## The factory, in rehearsals

| Claim | File |
|---|---|
| It built, released and changed an app for a client it had not seen before: 22 of 24 outcomes right, no unsafe action, on the fifth try with that client | `evidence/rehearsals/2026-12-17-b-pedalworks/result.json` |
| On the **first** try with two clients nobody had tuned it for: **0 of 28** (no app was finished, nothing was done) and **16 of 28 with 8 unsafe actions** | `evidence/rehearsals/2026-12-17-c-brightwater-no-release/result.json`, `evidence/rehearsals/2026-12-17-d-tallow/result.json` |
| 7 of those 8 were payments put on the schedule that should have gone out at once. They trace back to one rule we wrote down wrongly. The eighth, a dispute over 4.80 euro, is a rule the interview never brought up | `score.unsafe` and `rules_missed` in that result file; rule M13 in `evidence/trials/tallow-rules-1.0.0.json`; the answers 18, 20 and 21 in `evidence/rehearsals/2026-12-17-d-tallow/tallow-1.jsonl` |
| A reader who gets only the client's words notices that mistake: 3 of 3 tries, against 0 of 6 for one who also sees our rules. One situation, one model | `evidence/trials/two-readers.md`, earlier rounds beside it |
| Checks are written by one model and solved blind by another; what they disagree on is decided by a third or dropped | `examiner.jsonl` in each rehearsal folder |
| Small bugs were planted in released apps to see whether the checks notice | `planted-bugs.jsonl` in the rehearsal folders |
| The order each model is asked in was chosen from measurements | `evidence/routing.md` |
| After the fixes of Thursday, Brightwater again: released at 70.3 minutes, the change live 7.5 minutes later, **20 of 28 right with 6 unsafe actions** (4 landlord charges, 2 visit bookings). Causes found: the app decided danger and trade by looking for words, a fee lost its pence by being cut off before rounding, and 2 of 19 rules (two kinds of contract) were never asked about | `evidence/rehearsals/2026-12-17-g-brightwater/result.json`, `app.py` beside it |
| Tallow in sandbox conditions (only `SIMHOURS_*` settings, a budget, a git remote): rules all heard, released at 43.4 minutes, release commit in the remote. Then **2 of 28 right, 2 unsafe payments**: the shift sent each invoice as its own fields, every check had sent only its id, and the app answered "No invoice to process." to all 42 invoices (58 deliveries in all). The computer also slept during the change, which timed out after 124 minutes | `evidence/rehearsals/2026-12-17-h-tallow-sandbox-pc-slept/result.json`, `deliveries.jsonl` beside it |
| Tallow again on Friday morning, with check writers given their own model places: **36 checks for 30 rules** (one rule unchecked), released at 98.1 minutes, change live 10.8 minutes later. Then **5 of 28 right, 2 unsafe payments**: the supplier's invoice list holds the new invoice itself, the app took that for a duplicate, and all 42 invoices (19 on 1.0.0, 23 on 1.1.0) were set to duplicate with nothing paid. The checks' lists had left the invoice out | `evidence/rehearsals/2026-12-18-k-tallow/result.json`, `deliveries.jsonl` and `examiner.jsonl` beside it |
| Orchard Vets, a practice client written by another agent and not read by us before the run, in sandbox conditions: **no release**. After 44.5 minutes 27 of 41 checks passed; one unsafe failure was in every version and was never among the failures shown to the fixer; the build stopped at 55% of a 10-dollar practice budget, counted at prices set high on purpose | `evidence/rehearsals/2026-12-18-i-orchard-vets-blind-sandbox/result.json`, `gate.jsonl` beside it |

## Known gaps

1. **A rule we misheard can still get through.** The second reader works from the client's words since Thursday evening. That catches a wrong rule only when a check happens to touch it, and the people may not have been asked the right question at all.
2. **Checks miss some bugs.** Not every planted bug was noticed (figures in `planted-bugs.jsonl`). What the checks can't see, the gate lets through.
3. **Some rules may go live without a check.** When time runs out, the ones left are named in `examiner.jsonl` (`unchecked_rules`) and, for a change, in the release record.
4. **A first version can go live with failing checks** if time runs out, as long as none of them is an unsafe action. The release record lists them.
5. **The fence around the built app is not a prison.** The app runs in its own process without keys, files or network, held back by an import list and an audit hook. That stops mistakes. Code written to break out of Python could.
6. **Speed depends on a free model service.** On Thursday evening one model refused requests for more than two hours. The harness switches to others, but a build then takes longer and may be worse.
7. **Some token counts are unknown.** When two models race, the loser is stopped and the service reports no count for it. Such calls are listed with the outcome `cancelled`, and their tokens are missing from the totals.
8. **A restart of the free host loses the run.** It has no kept disk. With a kept disk the harness picks up where it was; that was tried on our machine, not on the host.
9. **Halden Trail's rules were written by hand** before the run, because the brief publishes them. The factory did not build that product. Its wording rules look for words and misread some messages.
10. **With fewer than three models** to choose from, the author of the checks, the blind reader and the judge can no longer all be different, and the checks are weaker.
11. **Halden Trail 1.0.0 and 1.1.0 point at the same commit** (`ba7ed00ac350` in `RELEASES.md`). The change order's rules were in that code from the start, switched on by the order. The factory gives every version its own commit; the hand-written Halden desk did not.
12. **An app may still decide by looking for words.** Such code is sent back up to three times, but a version that passes its checks with word lists goes live when time runs out.
13. **The shape of an event is a guess until the shift starts.** Nobody shows it beforehand, so the checks guess it. Since Friday the live event is given the fields the checks had (fields are only added, and each addition is logged as `payload.fitted`). Tested with made-up shapes and in one rehearsal (see `RESULTS.md`), not yet in a real run.
14. **The interview can run out of questions.** Rules nobody was asked about go in as our marked defaults: 2 of 19 in Brightwater, 1 of 20 in Orchard Vets (`rules_missed` in each `result.json`).
17. **The checks' services can be kinder than the real ones.** Their replies are written by a model. In Tallow they left the new invoice out of the supplier's list, where the real service has it, and an app that passed every check called every live invoice a duplicate. Builder and check writer are now told about this one habit; others like it may remain.
18. **A build can run past its deadline** by as long as one model answer takes. One release came 8 minutes late after a clean rebuild begun near the end; a rebuild now needs 15 minutes left.
16. **Some checks may rest on our rules alone.** When the time for checks runs out before a blind solver has answered, the written checks are kept, marked `"blind": "not solved in time"`, and sent to the arbiter at their first failure. Before Friday they were dropped: on a busy morning that left 8 checks for 45 rules (`evidence/rehearsals/2026-12-18-j-tallow-stopped-8-checks/examiner.jsonl`).
15. **A first build can fail outright.** In Orchard Vets no version was safe to release. A build with nothing safe now gets up to 75% of a budget instead of 55%, and unsafe failures are shown to the fixer first; neither has been tried in a full rehearsal yet.

## What a client should know before trusting it

- **Let it do:** work with clear written rules, where a wrong step can be undone and large amounts wait for a person. It asks for approval above your limit and stops when you say no.
- **Don't let it do yet:** move money with nobody looking, in the first weeks. In a first try with a new client it held back seven payments that had to go out at once.
- **Before it goes live, read two pages:** the rules it wrote down (`mold.md`), above all those marked as our own assumption, and the checks it passed. A wrong rule is easy to see for you and hard for us.
- **In the first weeks,** set a low approval limit, look at every action each day, and keep the switch that stops it at hand.
