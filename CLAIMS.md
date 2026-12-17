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

## What a client should know before trusting it

- **Let it do:** work with clear written rules, where a wrong step can be undone and large amounts wait for a person. It asks for approval above your limit and stops when you say no.
- **Don't let it do yet:** move money with nobody looking, in the first weeks. In a first try with a new client it held back seven payments that had to go out at once.
- **Before it goes live, read two pages:** the rules it wrote down (`mold.md`), above all those marked as our own assumption, and the checks it passed. A wrong rule is easy to see for you and hard for us.
- **In the first weeks,** set a low approval limit, look at every action each day, and keep the switch that stops it at hand.
