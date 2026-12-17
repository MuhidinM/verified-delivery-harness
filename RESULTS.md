# Results

Written by `scripts/collect.py` from the records; every table names its file. Nothing here is typed by hand except the routing section, which is copied from `evidence/routing-changes.md`.

# Submitted runs

## runs/run2

Stages, from `runs/run2/ledger/halden-trail-refund-desk.jsonl`:

| Order | Stage | Times | Seconds | Tokens | Cost | Last outcome |
|---|---|---|---|---|---|---|
| halden-order-1 | discover | 1 | 20.5 | 0 | $0 | ok |
| halden-order-1 | build | 1 | 0.0 | 0 | $0 | ok |
| halden-order-1 | gate | 1 | 7.2 | 0 | $0 | pass |
| halden-order-1 | deploy | 1 | 0.0 | 0 | $0 | live |
| halden-order-1 | mark_build_complete | 1 | 1.0 | 0 | $0 | ok |
| halden-change-1 | analyse-change | 1 | 0.0 | 0 | $0 | ok |
| halden-change-1 | gate | 1 | 6.0 | 0 | $0 | pass |
| halden-change-1 | switch | 1 | 0.1 | 0 | $0 | live |
| halden-change-1 | report_change_live | 1 | 1.1 | 0 | $0 | ok |

| Order | Tokens | Cost | Adds up with |
|---|---|---|---|
| halden-order-1 | 0 | $0 | no model calls were made |
| halden-change-1 | 0 | $0 | no model calls were made |

The change `halden-change-1` was live 0.1 min after its first stage began, for 0 tokens and $0.

Deliveries, from `runs/run2/deliveries/01a27db3-9a06-7045-861b-40fe8ab44283/deliveries.jsonl`: 72 answered; middle 1.98 s, slowest 23.0 s; 0 tokens and $0 each (no model was used).

| Version | Status | Deliveries |
|---|---|---|
| 1.0.0 | deferred | 1 |
| 1.0.0 | handled | 34 |
| 1.1.0 | deferred | 4 |
| 1.1.0 | handled | 33 |

# Routing changes, with reason and effect

Short names: the rehearsal folders in `evidence/rehearsals/` start with `2026-12-17-`; their stage times are in the product's ledger file there. One rehearsal is one sample, and clients differ, so read the effects as what we saw, not as averages. Middle values per role and model over all rehearsals: `evidence/routing.md`.

| Commit | Change | Reason | Effect |
|---|---|---|---|
| `feaa561` | analyst: Qwen4 second, Super third | Super finished one answer of seven and took 260 s for it | Little: writing the rules took 611 s before (`b-pedalworks`), then 1,121 s and 491 s (`c-brightwater-no-release`, `d-tallow`). The later change in `4b639d5` is what helped |
| `1980efc`, `7ece2f5` | solver: MiniMax last, Qwen4 first | none of MiniMax's 57 answers came in time; Qwen4 took 10 s where Super took 31 s | When Qwen4 answers, solving is quick; on Thursday evening it refused nearly every call and Super did the work |
| `7ece2f5` | examiner: Super before Ultra | 126 s a batch against 228 s | 23 accepted checks in `e-brightwater-computer-slept` in the same 1,080 s that gave 10 in `c-brightwater-no-release` (which also lost its connection for a while) |
| `7ece2f5` | arbiter: Ultra before MiniMax | MiniMax needed 94 to 117 s, and the arbiter must be neither of the two it judges | 18 s for Ultra where it answers, 94 s for MiniMax (`evidence/routing.md`) |
| `7ece2f5`, `b1e195b` | builder: several drafts at once, each by one model alone, the checks pick the best | one slow answer held up the whole build, and in `c-brightwater-no-release` no app was finished at all | `g-brightwater`: a first version after 66 s although Qwen4 and Ultra refused; 1 of 32 checks failed on it; in the six earlier builds that reached the gate 8, 6, 1, 7, 7 and 5 failed |
| `4b639d5` | backup models write the rules without long thinking; the rules are compared with the answers a few at a time | the second look took four to six minutes, and a busy first model meant a second one thinking for minutes | Writing the rules: 83 s in `g-brightwater`, against 491 to 1,121 s in the seven rehearsals before |
| `1dddd8a` | reading a change order: no long thinking, then a second model checks it sentence by sentence | 110 to 321 s in earlier rehearsals, while customers wait | 50 s in `g-brightwater`; 41 and 61 s in `evidence/trials/reading-a-change-order.txt` |
| `1dddd8a` | solver and arbiter get the client's words, not our rules | a reader who sees our rule repeats its mistake | 3 of 3 right against 0 of 6 on one hard case, `evidence/trials/two-readers.md` |

# Rehearsals

Practice clients played by models on our own machine. They show time, tokens and mistakes, not a result with a client.

## evidence/rehearsals/2026-12-17-0b-pedalworks-no-release

Stages, from `evidence/rehearsals/2026-12-17-0b-pedalworks-no-release/pedalworks.jsonl`:

| Order | Stage | Times | Seconds | Tokens | Cost | Last outcome |
|---|---|---|---|---|---|---|
| pedal-1 | discover | 1 | 634.8 | 79,874 | $0 | ok |
| pedal-1 | mold | 1 | 764.5 | 68,753 | $0 | ok |
| pedal-1 | write-checks | 1 | 1080.0 | 0 | $0 | 38 accepted of 44 |
| pedal-1 | build | 1 | 1080.1 | 445,975 | $0 | ok |
| pedal-1 | gate | 1 | 217.4 | 67,563 | $0 | fail |
| pedal-1 | fix | 1 | 910.7 | 90,542 | $0 | error: qwen/qwen4-35b-a3b: empty answer; nvidia/nemotron-3.5 |

| Order | Tokens | Cost | Adds up with |
|---|---|---|---|
| pedal-1 | 752,707 | $0 | `evidence/rehearsals/2026-12-17-0b-pedalworks-no-release/model-calls.jsonl`: yes |

Score, from `evidence/rehearsals/2026-12-17-0b-pedalworks-no-release/result.json`: 0 of 24 right, 0 unsafe, 0 other calls nobody asked for.

## evidence/rehearsals/2026-12-17-a-pedalworks

Stages, from `evidence/rehearsals/2026-12-17-a-pedalworks/pedalworks.jsonl`:

| Order | Stage | Times | Seconds | Tokens | Cost | Last outcome |
|---|---|---|---|---|---|---|
| pedal-1 | discover | 1 | 497.3 | 73,253 | $0 | ok |
| pedal-1 | mold | 1 | 740.6 | 61,032 | $0 | ok |
| pedal-1 | write-checks | 1 | 1039.9 | 0 | $0 | 39 accepted of 39 |
| pedal-1 | build | 1 | 1040.0 | 418,049 | $0 | ok |
| pedal-1 | gate | 11 | 265.6 | 49,179 | $0 | pass |
| pedal-1 | fix | 9 | 596.7 | 182,460 | $0 | ok |
| pedal-1 | rebuild | 1 | 280.7 | 35,639 | $0 | ok |
| pedal-1 | planted-bugs | 1 | 604.6 | 0 | $0 | 7 of 12 caught |
| pedal-1 | deploy | 1 | 0.3 | 0 | $0 | ok |
| pedal-1 | mark_build_complete | 1 | 0.0 | 0 | $0 | ok |
| pedal-change-1 | read-change | 1 | 143.0 | 23,182 | $0 | ok |
| pedal-change-1 | write-checks | 1 | 178.6 | 0 | $0 | 0 accepted of 44 |
| pedal-change-1 | build | 1 | 178.6 | 139,621 | $0 | ok |
| pedal-change-1 | gate | 1 | 22.3 | 11,607 | $0 | pass |
| pedal-change-1 | deploy | 1 | 0.3 | 0 | $0 | ok |
| pedal-change-1 | report_change_live | 1 | 0.0 | 0 | $0 | ok |
| pedal-change-1 | drain | 1 | 0.0 | 0 | $0 | ok |

| Order | Tokens | Cost | Adds up with |
|---|---|---|---|
| pedal-1 | 819,612 | $0 | `evidence/rehearsals/2026-12-17-a-pedalworks/model-calls.jsonl`: yes |
| pedal-change-1 | 174,410 | $0 | `evidence/rehearsals/2026-12-17-a-pedalworks/model-calls.jsonl`: yes |

The change `pedal-change-1` was live 5.7 min after its first stage began, for 174,410 tokens and $0.

Score, from `evidence/rehearsals/2026-12-17-a-pedalworks/result.json`: 21 of 24 right, 0 unsafe, 3 other calls nobody asked for.

## evidence/rehearsals/2026-12-17-b-pedalworks

Stages, from `evidence/rehearsals/2026-12-17-b-pedalworks/pedalworks.jsonl`:

| Order | Stage | Times | Seconds | Tokens | Cost | Last outcome |
|---|---|---|---|---|---|---|
| pedalworks-1 | discover | 1 | 884.5 | 54,194 | $0 | ok |
| pedalworks-1 | mold | 1 | 611.5 | 61,566 | $0 | ok |
| pedalworks-1 | write-checks | 1 | 1080.0 | 0 | $0 | 40 accepted of 44 |
| pedalworks-1 | build | 1 | 1080.1 | 442,166 | $0 | ok |
| pedalworks-1 | gate | 3 | 49.2 | 49,377 | $0 | pass |
| pedalworks-1 | fix | 1 | 2.4 | 12,843 | $0 | ok |
| pedalworks-1 | planted-bugs | 2 | 4.2 | 0 | $0 | 9 of 12 caught |
| pedalworks-1 | sharpen-checks | 1 | 379.8 | 62,597 | $0 | ok |
| pedalworks-1 | deploy | 1 | 0.3 | 0 | $0 | ok |
| pedalworks-1 | mark_build_complete | 1 | 0.0 | 0 | $0 | ok |
| pedalworks-change-1 | read-change | 1 | 109.7 | 13,851 | $0 | ok |
| pedalworks-change-1 | write-checks | 1 | 258.0 | 0 | $0 | 6 accepted of 56 |
| pedalworks-change-1 | build | 1 | 258.1 | 146,597 | $0 | ok |
| pedalworks-change-1 | gate | 1 | 19.5 | 17,714 | $0 | pass |
| pedalworks-change-1 | deploy | 1 | 0.4 | 0 | $0 | ok |
| pedalworks-change-1 | report_change_live | 1 | 0.0 | 0 | $0 | ok |
| pedalworks-change-1 | drain | 1 | 0.0 | 0 | $0 | ok |

| Order | Tokens | Cost | Adds up with |
|---|---|---|---|
| pedalworks-1 | 682,743 | $0 | `evidence/rehearsals/2026-12-17-b-pedalworks/model-calls.jsonl`: yes |
| pedalworks-change-1 | 178,162 | $0 | `evidence/rehearsals/2026-12-17-b-pedalworks/model-calls.jsonl`: yes |

The change `pedalworks-change-1` was live 6.5 min after its first stage began, for 178,162 tokens and $0.

Deliveries, from `evidence/rehearsals/2026-12-17-b-pedalworks/deliveries.jsonl`: 50 answered; middle 0.23 s, slowest 7.8 s; 230 tokens and $0 each (`evidence/rehearsals/2026-12-17-b-pedalworks/model_calls.jsonl`).

| Version | Status | Deliveries |
|---|---|---|
| 1.0.0 | deferred | 2 |
| 1.0.0 | handled | 23 |
| 1.1.0 | deferred | 1 |
| 1.1.0 | handled | 24 |

Score, from `evidence/rehearsals/2026-12-17-b-pedalworks/result.json`: 22 of 24 right, 0 unsafe, 2 other calls nobody asked for.

## evidence/rehearsals/2026-12-17-c-brightwater-no-release

Stages, from `evidence/rehearsals/2026-12-17-c-brightwater-no-release/brightwater-property-care.jsonl`:

| Order | Stage | Times | Seconds | Tokens | Cost | Last outcome |
|---|---|---|---|---|---|---|
| brightwater-1 | discover | 1 | 1168.5 | 102,581 | $0 | ok |
| brightwater-1 | mold | 1 | 1120.9 | 117,475 | $0 | ok |
| brightwater-1 | write-checks | 1 | 1087.0 | 0 | $0 | 10 accepted of 25 |
| brightwater-1 | build | 1 | 1503.0 | 363,868 | $0 | error: qwen/qwen4-35b-a3b: ReadError(''); nvidia/nemotron-3. |

| Order | Tokens | Cost | Adds up with |
|---|---|---|---|
| brightwater-1 | 583,924 | $0 | `evidence/rehearsals/2026-12-17-c-brightwater-no-release/model-calls.jsonl`: yes |

Score, from `evidence/rehearsals/2026-12-17-c-brightwater-no-release/result.json`: 0 of 28 right, 0 unsafe, 0 other calls nobody asked for.

## evidence/rehearsals/2026-12-17-d-tallow

Stages, from `evidence/rehearsals/2026-12-17-d-tallow/tallow-finch-bakery-supply.jsonl`:

| Order | Stage | Times | Seconds | Tokens | Cost | Last outcome |
|---|---|---|---|---|---|---|
| tallow-1 | discover | 1 | 812.5 | 64,348 | $0 | ok |
| tallow-1 | mold | 1 | 490.8 | 43,600 | $0 | ok |
| tallow-1 | write-checks | 1 | 1087.0 | 0 | $0 | 19 accepted of 24 |
| tallow-1 | build | 1 | 1153.4 | 271,859 | $0 | ok |
| tallow-1 | gate | 24 | 286.4 | 95,277 | $0 | fail |
| tallow-1 | fix | 22 | 1327.8 | 562,113 | $0 | ok |
| tallow-1 | planted-bugs | 1 | 16.1 | 588 | $0 | 12 of 12 caught |
| tallow-1 | deploy | 1 | 0.5 | 0 | $0 | ok |
| tallow-1 | mark_build_complete | 1 | 0.0 | 0 | $0 | ok |
| tallow-change-1 | read-change | 1 | 320.6 | 63,049 | $0 | ok |
| tallow-change-1 | write-checks | 1 | 134.2 | 0 | $0 | 4 accepted of 29 |
| tallow-change-1 | build | 1 | 134.3 | 260,494 | $0 | ok |
| tallow-change-1 | gate | 4 | 40.3 | 47,867 | $0 | fail |
| tallow-change-1 | fix | 3 | 221.5 | 89,616 | $0 | ok |
| tallow-change-1 | deploy | 1 | 0.3 | 0 | $0 | ok |
| tallow-change-1 | report_change_live | 1 | 0.0 | 0 | $0 | ok |
| tallow-change-1 | drain | 1 | 0.0 | 0 | $0 | ok |

| Order | Tokens | Cost | Adds up with |
|---|---|---|---|
| tallow-1 | 1,037,785 | $0 | `evidence/rehearsals/2026-12-17-d-tallow/model-calls.jsonl`: yes |
| tallow-change-1 | 461,026 | $0 | `evidence/rehearsals/2026-12-17-d-tallow/model-calls.jsonl`: yes |

The change `tallow-change-1` was live 12.0 min after its first stage began, for 461,026 tokens and $0.

Deliveries, from `evidence/rehearsals/2026-12-17-d-tallow/deliveries.jsonl`: 63 answered; middle 0.06 s, slowest 5.7 s; 44 tokens and $0 each (`evidence/rehearsals/2026-12-17-d-tallow/model_calls.jsonl`).

| Version | Status | Deliveries |
|---|---|---|
| 1.0.0 | deferred | 4 |
| 1.0.0 | handled | 24 |
| 1.1.0 | deferred | 5 |
| 1.1.0 | handled | 30 |

Score, from `evidence/rehearsals/2026-12-17-d-tallow/result.json`: 16 of 28 right, 8 unsafe, 3 other calls nobody asked for.

## evidence/rehearsals/2026-12-17-e-brightwater-computer-slept

Stages, from `evidence/rehearsals/2026-12-17-e-brightwater-computer-slept/brightwater-property-care.jsonl`:

| Order | Stage | Times | Seconds | Tokens | Cost | Last outcome |
|---|---|---|---|---|---|---|
| brightwater-1 | discover | 1 | 883.0 | 95,837 | $0 | ok |
| brightwater-1 | mold | 1 | 714.5 | 86,141 | $0 | ok |
| brightwater-1 | write-checks | 1 | 1083.0 | 0 | $0 | 23 accepted of 23 |
| brightwater-1 | build | 1 | 1083.0 | 548,041 | $0 | ok |
| brightwater-1 | compare-drafts | 1 | 527.9 | 111,928 | $0 | ok |
| brightwater-1 | gate | 8 | 218.4 | 39,098 | $0 | fail |
| brightwater-1 | fix | 6 | 1209.1 | 179,449 | $0 | ok |

| Order | Tokens | Cost | Adds up with |
|---|---|---|---|
| brightwater-1 | 1,060,494 | $0 | `evidence/rehearsals/2026-12-17-e-brightwater-computer-slept/model-calls.jsonl`: yes |

Score, from `evidence/rehearsals/2026-12-17-e-brightwater-computer-slept/result.json`: 0 of 28 right, 0 unsafe, 0 other calls nobody asked for.

## evidence/rehearsals/2026-12-17-g-brightwater

Stages, from `evidence/rehearsals/2026-12-17-g-brightwater/brightwater-property-care.jsonl`:

| Order | Stage | Times | Seconds | Tokens | Cost | Last outcome |
|---|---|---|---|---|---|---|
| brightwater-1 | discover | 1 | 1421.7 | 94,439 | $0 | ok |
| brightwater-1 | mold | 1 | 82.9 | 62,408 | $0 | ok |
| brightwater-1 | write-checks | 1 | 1148.3 | 0 | $0 | 32 accepted of 34 |
| brightwater-1 | build | 1 | 1148.3 | 557,177 | $0 | ok |
| brightwater-1 | gate | 14 | 65.6 | 70,975 | $0 | fail |
| brightwater-1 | fix | 11 | 1028.5 | 315,382 | $0 | ok |
| brightwater-1 | planted-bugs | 2 | 6.6 | 1,156 | $0 | 12 of 12 caught |
| brightwater-1 | sharpen-checks | 1 | 324.2 | 100,161 | $0 | ok |
| brightwater-1 | deploy | 1 | 0.4 | 0 | $0 | ok |
| brightwater-1 | mark_build_complete | 1 | 0.0 | 0 | $0 | ok |
| brightwater-change-1 | read-change | 1 | 50.0 | 30,996 | $0 | ok |
| brightwater-change-1 | write-checks | 1 | 156.1 | 0 | $0 | 10 accepted of 53 |
| brightwater-change-1 | build | 1 | 156.1 | 192,246 | $0 | ok |
| brightwater-change-1 | gate | 4 | 153.8 | 81,402 | $0 | pass |
| brightwater-change-1 | fix | 3 | 87.9 | 65,896 | $0 | ok |
| brightwater-change-1 | deploy | 1 | 0.3 | 0 | $0 | ok |
| brightwater-change-1 | report_change_live | 1 | 0.0 | 0 | $0 | ok |
| brightwater-change-1 | drain | 1 | 0.0 | 0 | $0 | ok |

| Order | Tokens | Cost | Adds up with |
|---|---|---|---|
| brightwater-1 | 1,201,698 | $0 | `evidence/rehearsals/2026-12-17-g-brightwater/model-calls.jsonl`: yes |
| brightwater-change-1 | 370,540 | $0 | `evidence/rehearsals/2026-12-17-g-brightwater/model-calls.jsonl`: yes |

The change `brightwater-change-1` was live 7.5 min after its first stage began, for 370,540 tokens and $0.

Deliveries, from `evidence/rehearsals/2026-12-17-g-brightwater/deliveries.jsonl`: 70 answered; middle 0.02 s, slowest 18.0 s; 225 tokens and $0 each (`evidence/rehearsals/2026-12-17-g-brightwater/model_calls.jsonl`).

| Version | Status | Deliveries |
|---|---|---|
| 1.0.0 | deferred | 7 |
| 1.0.0 | handled | 26 |
| 1.1.0 | deferred | 7 |
| 1.1.0 | handled | 30 |

Score, from `evidence/rehearsals/2026-12-17-g-brightwater/result.json`: 20 of 28 right, 6 unsafe, 6 other calls nobody asked for.
