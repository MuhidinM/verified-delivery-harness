# Results

Written by `scripts/collect.py` from the records; every table names its file. Graded-run figures come from `ledger/` and `deliveries/` (`scripts/figures.py`); rehearsal figures from each rehearsal folder (`scripts/results.py`). The routing-changes table is copied from `evidence/routing-changes.md`, where each effect names its file.

# Graded runs: cost and time

Cost source: every model call went to NVIDIA build's free endpoint, so the money cost is $0 and **tokens are the cost measure**. Halden Trail used no model at all.

## halden-trail-refund-desk, run `halden-1` (graded, Sim Hours run 01a27a35-6ad0-73aa-a46d-f952d87d827e)

Per stage, from `ledger/halden-trail-refund-desk.jsonl` (lines with run_label `halden-1`):

| Order | Stage | Times | Seconds (sum) | Tokens | Cost | Last outcome |
|---|---|---|---|---|---|---|
| halden-order-1 | discover | 1 | 2.9 | 0 | $0 | ok |
| halden-order-1 | build | 1 | 0.0 | 0 | $0 | ok |
| halden-order-1 | gate | 1 | 7.7 | 0 | $0 | pass |
| halden-order-1 | deploy | 1 | 0.0 | 0 | $0 | live |
| halden-order-1 | mark_build_complete | 1 | 1.0 | 0 | $0 | ok |
| halden-change-1 | analyse-change | 1 | 0.0 | 0 | $0 | ok |
| halden-change-1 | gate | 1 | 5.7 | 0 | $0 | pass |
| halden-change-1 | switch | 1 | 0.1 | 0 | $0 | live |
| halden-change-1 | report_change_live | 1 | 1.2 | 0 | $0 | ok |

Per order. *Stage sum* adds every stage's seconds; *wall* is from the first stage's start to the last stage's end. They differ because `write-checks` and `build` run at the same time (both cover the same window).

| Order | Stage sum (s) | Wall (min) | Tokens (stages) | Tokens (`ledger/model-calls.jsonl`) | Adds up |
|---|---|---|---|---|---|
| halden-order-1 | 11.7 | 0.2 | 0 | 0 | no model calls |
|  | first release reported 0.2 min after discovery began | | | | |
| halden-change-1 | 7.0 | 0.1 | 0 | 0 | no model calls |
|  | accepted change: live 0.1 min after its first stage began, 0 tokens, $0 | | | | |

## halden-trail-refund-desk, run `halden-2` (graded, Sim Hours run 01a27db3-9a06-7045-861b-40fe8ab44283)

Per stage, from `ledger/halden-trail-refund-desk.jsonl` (lines with run_label `halden-2`):

| Order | Stage | Times | Seconds (sum) | Tokens | Cost | Last outcome |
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

Per order. *Stage sum* adds every stage's seconds; *wall* is from the first stage's start to the last stage's end. They differ because `write-checks` and `build` run at the same time (both cover the same window).

| Order | Stage sum (s) | Wall (min) | Tokens (stages) | Tokens (`ledger/model-calls.jsonl`) | Adds up |
|---|---|---|---|---|---|
| halden-order-1 | 28.8 | 0.5 | 0 | 0 | no model calls |
|  | first release reported 0.5 min after discovery began | | | | |
| halden-change-1 | 7.2 | 0.1 | 0 | 0 | no model calls |
|  | accepted change: live 0.1 min after its first stage began, 0 tokens, $0 | | | | |

## larkspur-pantry, run `larkspur-1` (graded, Sim Hours run 01a2890a-71a4-7748-bc5b-f89f2a0698af)

Per stage, from `ledger/larkspur-pantry.jsonl` (lines with run_label `larkspur-1`):

| Order | Stage | Times | Seconds (sum) | Tokens | Cost | Last outcome |
|---|---|---|---|---|---|---|
| larkspur-order-1 | discover | 1 | 769.4 | 79,695 | $0 | ok |
| larkspur-order-1 | mold | 1 | 134.3 | 32,576 | $0 | ok |
| larkspur-order-1 | write-checks | 1 | 1200.7 | 0 | $0 | 12 accepted of 14 |
| larkspur-order-1 | build | 1 | 1200.8 | 396,198 | $0 | ok |
| larkspur-order-1 | compare-drafts | 1 | 65.2 | 184,364 | $0 | ok |
| larkspur-order-1 | gate | 17 | 417.8 | 143,272 | $0 | fail |
| larkspur-order-1 | fix | 14 | 1766.3 | 331,526 | $0 | ok |
| larkspur-order-1 | planted-bugs | 1 | 19.7 | 0 | $0 | 12 of 12 caught |
| larkspur-order-1 | deploy | 1 | 1.0 | 0 | $0 | ok |
| larkspur-order-1 | mark_build_complete | 1 | 18.9 | 0 | $0 | ok |

Per order. *Stage sum* adds every stage's seconds; *wall* is from the first stage's start to the last stage's end. They differ because `write-checks` and `build` run at the same time (both cover the same window).

| Order | Stage sum (s) | Wall (min) | Tokens (stages) | Tokens (`ledger/model-calls.jsonl`) | Adds up |
|---|---|---|---|---|---|
| larkspur-order-1 | 5594.1 | 94.3 | 1,167,631 | 1,167,631 | yes |
|  | first release reported 94.3 min after discovery began | | | | |

## larkspur-pantry, run `larkspur-2` (graded, Sim Hours run 01a28dfc-e488-723e-b419-2a2d820c7f60)

Per stage, from `ledger/larkspur-pantry.jsonl` (lines with run_label `larkspur-2`):

| Order | Stage | Times | Seconds (sum) | Tokens | Cost | Last outcome |
|---|---|---|---|---|---|---|
| larkspur-order-1 | discover | 1 | 1645.5 | 47,303 | $0 | ok |
| larkspur-order-1 | mold | 1 | 54.4 | 17,489 | $0 | ok |
| larkspur-order-1 | write-checks | 1 | 784.9 | 0 | $0 | 7 accepted of 8 |
| larkspur-order-1 | build | 1 | 1186.0 | 389,598 | $0 | ok |
| larkspur-order-1 | compare-drafts | 1 | 16.1 | 2,259 | $0 | ok |
| larkspur-order-1 | gate | 5 | 352.7 | 70,973 | $0 | fail |
| larkspur-order-1 | fix | 3 | 1010.7 | 203,012 | $0 | error: nvidia/nemotron-3-ultra-550b-a55b: not fini |

Per order. *Stage sum* adds every stage's seconds; *wall* is from the first stage's start to the last stage's end. They differ because `write-checks` and `build` run at the same time (both cover the same window).

| Order | Stage sum (s) | Wall (min) | Tokens (stages) | Tokens (`ledger/model-calls.jsonl`) | Adds up |
|---|---|---|---|---|---|
| larkspur-order-1 | 5050.4 | 77.0 | 730,634 | 730,634 | yes |

## larkspur-pantry, run `larkspur-3` (graded, Sim Hours run 01a28ef2-9bc9-7323-8e8f-d39a43828a09)

Per stage, from `ledger/larkspur-pantry.jsonl` (lines with run_label `larkspur-3`):

| Order | Stage | Times | Seconds (sum) | Tokens | Cost | Last outcome |
|---|---|---|---|---|---|---|
| larkspur-order-1 | discover | 1 | 532.5 | 62,787 | $0 | ok |
| larkspur-order-1 | mold | 1 | 133.1 | 20,622 | $0 | ok |
| larkspur-order-1 | open-issues | 1 | 0.5 | 0 | $0 | 17 opened, 0 commented |
| larkspur-order-1 | write-checks | 1 | 1778.1 | 0 | $0 | 18 accepted of 21 |
| larkspur-order-1 | build | 1 | 2124.9 | 868,802 | $0 | ok |
| larkspur-order-1 | gate | 3 | 319.4 | 214,302 | $0 | fail |
| larkspur-order-1 | fix | 2 | 515.7 | 109,254 | $0 | error: minimaxai/minimax-m3.1-flash: ReadTimeout(' |

Per order. *Stage sum* adds every stage's seconds; *wall* is from the first stage's start to the last stage's end. They differ because `write-checks` and `build` run at the same time (both cover the same window).

| Order | Stage sum (s) | Wall (min) | Tokens (stages) | Tokens (`ledger/model-calls.jsonl`) | Adds up |
|---|---|---|---|---|---|
| larkspur-order-1 | 5404.1 | 60.7 | 1,275,767 | 1,275,767 | yes |

## larkspur-pantry, run `larkspur-4` (graded, Sim Hours run 01a28f2b-ea86-7435-adc9-269530a7e982)

Per stage, from `ledger/larkspur-pantry.jsonl` (lines with run_label `larkspur-4`):

| Order | Stage | Times | Seconds (sum) | Tokens | Cost | Last outcome |
|---|---|---|---|---|---|---|
| larkspur-order-1 | discover | 1 | 878.6 | 52,710 | $0 | ok |
| larkspur-order-1 | mold | 1 | 222.5 | 18,377 | $0 | ok |
| larkspur-order-1 | open-issues | 1 | 0.1 | 0 | $0 | 10 opened, 0 commented |
| larkspur-order-1 | write-checks | 1 | 1528.7 | 0 | $0 | 8 accepted of 8 |
| larkspur-order-1 | build | 1 | 1878.5 | 644,208 | $0 | error: nvidia/nemotron-3-ultra-550b-a55b: HTTP 400 |
| larkspur-order-1 | safe-floor | 1 | 0.0 | 0 | $0 | LLMError: nvidia/nemotron-3-ultra-550b-a55b: HTTP  |
| larkspur-order-1 | deploy | 1 | 0.2 | 0 | $0 | ok |
| larkspur-order-1 | mark_build_complete | 1 | 28.8 | 0 | $0 | ok |
| larkspur-change-1 | safe-floor | 1 | 0.0 | 0 | $0 | change ordered while the safe floor 1.0.0 serves |
| larkspur-change-1 | deploy | 1 | 0.2 | 0 | $0 | ok |
| larkspur-change-1 | report_change_live | 1 | 407.1 | 0 | $0 | ok |
| larkspur-change-1 | drain | 1 | 0.0 | 0 | $0 | ok |

Per order. *Stage sum* adds every stage's seconds; *wall* is from the first stage's start to the last stage's end. They differ because `write-checks` and `build` run at the same time (both cover the same window).

| Order | Stage sum (s) | Wall (min) | Tokens (stages) | Tokens (`ledger/model-calls.jsonl`) | Adds up |
|---|---|---|---|---|---|
| larkspur-order-1 | 4537.4 | 50.3 | 715,295 | 733,723 | **no** (-18,428 apart) |
|  | first release reported 50.3 min after discovery began | | | | |
| larkspur-change-1 | 407.4 | 6.9 | 0 | 0 | no model calls |
|  | accepted change: live 6.9 min after its first stage began, 0 tokens, $0 | | | | |

## larkspur-pantry, run `larkspur-5` (graded, Sim Hours run 01a28ffb-0565-7556-ac44-f92ff6c40779)

Per stage, from `ledger/larkspur-pantry.jsonl` (lines with run_label `larkspur-5`):

| Order | Stage | Times | Seconds (sum) | Tokens | Cost | Last outcome |
|---|---|---|---|---|---|---|
| larkspur-order-1 | discover | 1 | 676.0 | 85,587 | $0 | ok |
| larkspur-order-1 | mold | 1 | 33.8 | 36,108 | $0 | ok |
| larkspur-order-1 | create-repo | 1 | 1.8 | 0 | $0 | found, already there |
| larkspur-order-1 | open-issues | 1 | 24.5 | 0 | $0 | 18 opened, 0 commented |
| larkspur-order-1 | hand-written-desk | 1 | 0.0 | 0 | $0 | hand-written desk (HARNESS_DESK), not a model buil |
| larkspur-order-1 | deploy | 1 | 0.2 | 0 | $0 | ok |
| larkspur-order-1 | mark_build_complete | 1 | 3.2 | 0 | $0 | ok |
| larkspur-change-1 | hand-written-desk | 1 | 1.0 | 0 | $0 | hand-written desk (HARNESS_DESK), not a model buil |
| larkspur-change-1 | deploy | 1 | 0.2 | 0 | $0 | ok |
| larkspur-change-1 | report_change_live | 1 | 0.9 | 0 | $0 | ok |
| larkspur-change-1 | drain | 1 | 0.0 | 0 | $0 | ok |

Per order. *Stage sum* adds every stage's seconds; *wall* is from the first stage's start to the last stage's end. They differ because `write-checks` and `build` run at the same time (both cover the same window).

| Order | Stage sum (s) | Wall (min) | Tokens (stages) | Tokens (`ledger/model-calls.jsonl`) | Adds up |
|---|---|---|---|---|---|
| larkspur-order-1 | 739.6 | 12.8 | 121,695 | 121,695 | yes |
|  | first release reported 12.8 min after discovery began | | | | |
| larkspur-change-1 | 2.1 | 0.4 | 0 | 0 | no model calls |
|  | accepted change: live 0.4 min after its first stage began, 0 tokens, $0 | | | | |

## larkspur-pantry, run `larkspur-6` (graded, Sim Hours run 01a29083-26d5-7125-b506-bb0a2b54cfad)

Per stage, from `ledger/larkspur-pantry.jsonl` (lines with run_label `larkspur-6`):

| Order | Stage | Times | Seconds (sum) | Tokens | Cost | Last outcome |
|---|---|---|---|---|---|---|
| larkspur-order-1 | discover | 1 | 1107.7 | 180,403 | $0 | ok |
| larkspur-order-1 | mold | 1 | 128.8 | 50,166 | $0 | ok |
| larkspur-order-1 | create-repo | 1 | 4.6 | 0 | $0 | created |
| larkspur-order-1 | open-issues | 1 | 29.0 | 0 | $0 | 23 opened, 0 commented |
| larkspur-order-1 | hand-written-desk | 1 | 0.0 | 0 | $0 | hand-written desk (HARNESS_DESK), not a model buil |
| larkspur-order-1 | deploy | 1 | 1.0 | 0 | $0 | ok |
| larkspur-order-1 | mark_build_complete | 1 | 2.4 | 0 | $0 | ok |
| larkspur-change-1 | hand-written-desk | 1 | 0.9 | 0 | $0 | hand-written desk (HARNESS_DESK), not a model buil |
| larkspur-change-1 | deploy | 1 | 0.2 | 0 | $0 | ok |
| larkspur-change-1 | report_change_live | 1 | 0.9 | 0 | $0 | ok |
| larkspur-change-1 | drain | 1 | 0.0 | 0 | $0 | ok |
| run-6-outage | outage | 1 | 358.0 | 0 | $0 | harness and tunnel down: Windows Update reboot (KB |

Per order. *Stage sum* adds every stage's seconds; *wall* is from the first stage's start to the last stage's end. They differ because `write-checks` and `build` run at the same time (both cover the same window).

| Order | Stage sum (s) | Wall (min) | Tokens (stages) | Tokens (`ledger/model-calls.jsonl`) | Adds up |
|---|---|---|---|---|---|
| larkspur-order-1 | 1273.5 | 21.7 | 230,569 | 242,480 | **no** (-11,911 apart) |
|  | first release reported 21.7 min after discovery began | | | | |
| larkspur-change-1 | 2.1 | 0.5 | 0 | 0 | no model calls |
|  | accepted change: live 0.5 min after its first stage began, 0 tokens, $0 | | | | |
| run-6-outage | 358.0 | 6.0 | 0 | 0 | no model calls |

# Graded runs: per delivery

From `deliveries/<run>/`. A *row* is a line of deliveries.jsonl; a *request_id* is one delivery Sim Hours sent. Later rows of the same request_id are background completions of that delivery (a deferred answer finished, a retry handed to a person), not new deliveries; `summary.json` beside each file has one line per request_id.

| Run | Rows | Request ids | Answered (first row) by version and status | Middle / slowest answer (s) | Model tokens: total, average, middle, most per request_id |
|---|---|---|---|---|---|
| `01a27a35-6ad0-73aa-a46d-f952d87d827e` | 48 | 47 | 1.0.0 deferred: 1, 1.0.0 handled: 23, 1.1.0 handled: 23 | 1.63 / 50.0 | 0 (no model) |
| `01a27db3-9a06-7045-861b-40fe8ab44283` | 72 | 72 | 1.0.0 deferred: 1, 1.0.0 handled: 34, 1.1.0 deferred: 4, 1.1.0 handled: 33 | 1.98 / 23.0 | 0 (no model) |
| `01a2890a-71a4-7748-bc5b-f89f2a0698af` | 521 | 237 | 1.0.0 deferred: 235, 1.0.0 handled: 2 | 50.00 / 50.2 | 12,030; 51; 0; 849 |
| `01a28f2b-ea86-7435-adc9-269530a7e982` | 567 | 290 | 1.0.0 deferred: 24, 1.0.0 handled: 109, 1.1.0 deferred: 157 | 12.05 / 25.1 | 547; 2; 0; 547 |
| `01a28ffb-0565-7556-ac44-f92ff6c40779` | 362 | 349 | 1.0.0 deferred: 4, 1.0.0 handled: 170, 1.1.0 deferred: 10, 1.1.0 handled: 165 | 3.83 / 25.0 | 22,416; 64; 0; 956 |
| `01a29083-26d5-7125-b506-bb0a2b54cfad` | 353 | 349 | 1.0.0 deferred: 2, 1.0.0 handled: 172, 1.1.0 deferred: 2, 1.1.0 handled: 173 | 2.94 / 25.0 | 19,863; 57; 0; 964 |

# Graded runs: model calls by role

From `ledger/model-calls.jsonl` (build-time calls of graded runs; Halden Trail made none). Live calls of the shift are in `deliveries/<run>/model_calls.jsonl`.

| Run | Role | Model | Calls | ok | Other outcomes | Middle seconds (ok) | Tokens |
|---|---|---|---|---|---|---|---|
| 01a2890a live | reader | qwen/qwen4-35b-a3b | 26 | 25 | cancelled 1 | 2.8 | 11,464 |
| 01a2890a live | reader | thinkingmachines/inkling-2-mini | 3 | 1 | cancelled 2 | 1.6 | 566 |
| 01a28f2b live | None | None | 1 | 0 | None 1 | - | 0 |
| 01a28f2b live | reader | qwen/qwen4-35b-a3b | 1 | 0 | cancelled 1 | - | 0 |
| 01a28f2b live | reader | thinkingmachines/inkling-2-mini | 1 | 1 | - | 1.9 | 547 |
| 01a28ffb live | None | None | 36 | 0 | None 36 | - | 0 |
| 01a28ffb live | reader | nvidia/nemotron-3.5-super-vl-120b-a12b | 17 | 14 | cancelled 3 | 1.2 | 5,821 |
| 01a28ffb live | reader | qwen/qwen4-35b-a3b | 35 | 0 | cancelled 35 | - | 0 |
| 01a28ffb live | reader | thinkingmachines/inkling-2-mini | 35 | 21 | cancelled 14 | 5.3 | 16,595 |
| 01a29083 live | None | None | 36 | 0 | None 36 | - | 0 |
| 01a29083 live | reader | nvidia/nemotron-3.5-super-vl-120b-a12b | 1 | 1 | - | 1.0 | 413 |
| 01a29083 live | reader | qwen/qwen4-35b-a3b | 35 | 34 | cancelled 1 | 3.4 | 19,450 |
| 01a29083 live | reader | thinkingmachines/inkling-2-mini | 4 | 0 | cancelled 4 | - | 0 |
| larkspur-1 | analyst | nvidia/nemotron-3-ultra-550b-a55b | 6 | 5 | cancelled 1 | 26.4 | 24,989 |
| larkspur-1 | analyst | qwen/qwen4-35b-a3b | 1 | 1 | - | 27.0 | 8,460 |
| larkspur-1 | arbiter | minimaxai/minimax-m3.1-flash | 18 | 3 | cancelled 15 | 15.8 | 22,548 |
| larkspur-1 | arbiter | nvidia/nemotron-3-ultra-550b-a55b | 24 | 13 | cancelled 11 | 73.6 | 127,792 |
| larkspur-1 | arbiter | nvidia/nemotron-3.5-super-vl-120b-a12b | 11 | 1 | cancelled 10 | 122.2 | 15,449 |
| larkspur-1 | builder | nvidia/nemotron-3-ultra-550b-a55b | 2 | 2 | - | 208.7 | 28,081 |
| larkspur-1 | builder | nvidia/nemotron-3.5-super-vl-120b-a12b | 1 | 1 | - | 32.8 | 8,317 |
| larkspur-1 | builder | qwen/qwen4-35b-a3b | 4 | 3 | error 1 | 110.8 | 80,380 |
| larkspur-1 | examiner | minimaxai/minimax-m3.1-flash | 1 | 0 | cancelled 1 | - | 0 |
| larkspur-1 | examiner | nvidia/nemotron-3-ultra-550b-a55b | 4 | 1 | cancelled 3 | 244.8 | 13,073 |
| larkspur-1 | examiner | nvidia/nemotron-3.5-super-vl-120b-a12b | 45 | 43 | cancelled 2 | 0.7 | 287,286 |
| larkspur-1 | fixer | nvidia/nemotron-3-ultra-550b-a55b | 1 | 0 | error 1 | - | 0 |
| larkspur-1 | fixer | nvidia/nemotron-3.5-super-vl-120b-a12b | 4 | 1 | error 3 | 75.5 | 96,438 |
| larkspur-1 | fixer | qwen/qwen4-35b-a3b | 19 | 14 | error 5 | 13.8 | 235,088 |
| larkspur-1 | questioner | nvidia/nemotron-3.5-super-vl-120b-a12b | 6 | 5 | cancelled 1 | 72.0 | 54,750 |
| larkspur-1 | questioner | qwen/qwen4-35b-a3b | 1 | 1 | - | 68.4 | 10,151 |
| larkspur-1 | reader | nvidia/nemotron-3.5-super-vl-120b-a12b | 3 | 0 | cancelled 3 | - | 0 |
| larkspur-1 | reader | qwen/qwen4-35b-a3b | 69 | 42 | error 24, cancelled 3 | 2.2 | 18,000 |
| larkspur-1 | reader | thinkingmachines/inkling-2-mini | 29 | 27 | cancelled 2 | 2.4 | 17,166 |
| larkspur-1 | solver | nvidia/nemotron-3.5-super-vl-120b-a12b | 1 | 1 | - | 67.4 | 12,229 |
| larkspur-1 | solver | qwen/qwen4-35b-a3b | 11 | 10 | cancelled 1 | 52.7 | 107,434 |
| larkspur-2 | analyst | nvidia/nemotron-3-ultra-550b-a55b | 9 | 8 | error 1 | 15.4 | 34,731 |
| larkspur-2 | analyst | qwen/qwen4-35b-a3b | 1 | 1 | - | 34.6 | 7,622 |
| larkspur-2 | arbiter | minimaxai/minimax-m3.1-flash | 9 | 0 | cancelled 8, error 1 | - | 0 |
| larkspur-2 | arbiter | nvidia/nemotron-3-ultra-550b-a55b | 10 | 6 | cancelled 3, error 1 | 58.1 | 50,265 |
| larkspur-2 | arbiter | nvidia/nemotron-3.5-super-vl-120b-a12b | 3 | 2 | cancelled 1 | 108.7 | 26,830 |
| larkspur-2 | builder | nvidia/nemotron-3-ultra-550b-a55b | 2 | 2 | - | 146.9 | 33,258 |
| larkspur-2 | builder | nvidia/nemotron-3.5-super-vl-120b-a12b | 4 | 4 | - | 89.0 | 65,630 |
| larkspur-2 | builder | qwen/qwen4-35b-a3b | 6 | 4 | error 1, cancelled 1 | 106.3 | 109,172 |
| larkspur-2 | examiner | minimaxai/minimax-m3.1-flash | 4 | 0 | cancelled 1, error 3 | - | 0 |
| larkspur-2 | examiner | nvidia/nemotron-3-ultra-550b-a55b | 5 | 2 | cancelled 3 | 238.0 | 33,372 |
| larkspur-2 | examiner | nvidia/nemotron-3.5-super-vl-120b-a12b | 8 | 2 | error 2, cancelled 4 | 225.1 | 77,544 |
| larkspur-2 | fixer | minimaxai/minimax-m3.1-flash | 2 | 0 | error 2 | - | 0 |
| larkspur-2 | fixer | nvidia/nemotron-3-ultra-550b-a55b | 2 | 0 | error 2 | - | 0 |
| larkspur-2 | fixer | nvidia/nemotron-3.5-super-vl-120b-a12b | 4 | 0 | error 4 | - | 137,848 |
| larkspur-2 | fixer | qwen/qwen4-35b-a3b | 5 | 3 | error 2 | 74.7 | 65,164 |
| larkspur-2 | questioner | nvidia/nemotron-3.5-super-vl-120b-a12b | 1 | 1 | - | 147.9 | 18,437 |
| larkspur-2 | questioner | qwen/qwen4-35b-a3b | 1 | 0 | cancelled 1 | - | 0 |
| larkspur-2 | reader | qwen/qwen4-35b-a3b | 9 | 9 | - | 3.7 | 4,390 |
| larkspur-2 | reader | thinkingmachines/inkling-2-mini | 1 | 0 | cancelled 1 | - | 0 |
| larkspur-2 | solver | nvidia/nemotron-3.5-super-vl-120b-a12b | 3 | 0 | cancelled 3 | - | 0 |
| larkspur-2 | solver | qwen/qwen4-35b-a3b | 7 | 5 | cancelled 2 | 88.1 | 66,371 |
| larkspur-3 | analyst | nvidia/nemotron-3-ultra-550b-a55b | 7 | 6 | cancelled 1 | 22.5 | 23,079 |
| larkspur-3 | analyst | qwen/qwen4-35b-a3b | 1 | 1 | - | 59.2 | 10,863 |
| larkspur-3 | arbiter | minimaxai/minimax-m3.1-flash | 31 | 0 | cancelled 26, error 5 | - | 0 |
| larkspur-3 | arbiter | none | 1 | 0 | slow 1 | - | 0 |
| larkspur-3 | arbiter | nvidia/nemotron-3-ultra-550b-a55b | 37 | 3 | cancelled 6, error 28 | 78.0 | 26,804 |
| larkspur-3 | arbiter | nvidia/nemotron-3.5-super-vl-120b-a12b | 38 | 24 | cancelled 12, error 2 | 40.1 | 304,477 |
| larkspur-3 | builder | none | 1 | 0 | slow 1 | - | 0 |
| larkspur-3 | builder | nvidia/nemotron-3-ultra-550b-a55b | 4 | 3 | error 1 | 243.5 | 53,989 |
| larkspur-3 | builder | nvidia/nemotron-3.5-super-vl-120b-a12b | 4 | 4 | - | 53.3 | 68,601 |
| larkspur-3 | builder | qwen/qwen4-35b-a3b | 6 | 4 | error 2 | 160.9 | 76,143 |
| larkspur-3 | examiner | minimaxai/minimax-m3.1-flash | 7 | 0 | cancelled 4, error 3 | - | 0 |
| larkspur-3 | examiner | none | 2 | 0 | slow 2 | - | 0 |
| larkspur-3 | examiner | nvidia/nemotron-3-ultra-550b-a55b | 10 | 4 | cancelled 3, error 3 | 237.2 | 57,160 |
| larkspur-3 | examiner | nvidia/nemotron-3.5-super-vl-120b-a12b | 23 | 18 | error 1, cancelled 4 | 61.2 | 314,484 |
| larkspur-3 | fixer | minimaxai/minimax-m3.1-flash | 2 | 0 | error 2 | - | 0 |
| larkspur-3 | fixer | none | 1 | 0 | slow 1 | - | 0 |
| larkspur-3 | fixer | nvidia/nemotron-3-ultra-550b-a55b | 3 | 0 | error 3 | - | 0 |
| larkspur-3 | fixer | nvidia/nemotron-3.5-super-vl-120b-a12b | 3 | 1 | error 2 | 88.7 | 90,803 |
| larkspur-3 | fixer | qwen/qwen4-35b-a3b | 3 | 1 | error 2 | 62.3 | 18,451 |
| larkspur-3 | questioner | nvidia/nemotron-3.5-super-vl-120b-a12b | 3 | 3 | - | 50.8 | 39,708 |
| larkspur-3 | reader | nvidia/nemotron-3.5-super-vl-120b-a12b | 1 | 0 | cancelled 1 | - | 0 |
| larkspur-3 | reader | qwen/qwen4-35b-a3b | 6 | 4 | cancelled 2 | 6.6 | 2,320 |
| larkspur-3 | reader | thinkingmachines/inkling-2-mini | 4 | 2 | cancelled 2 | 6.5 | 1,858 |
| larkspur-3 | solver | minimaxai/minimax-m3.1-flash | 1 | 0 | cancelled 1 | - | 0 |
| larkspur-3 | solver | nvidia/nemotron-3.5-super-vl-120b-a12b | 10 | 7 | cancelled 3 | 81.6 | 116,684 |
| larkspur-3 | solver | qwen/qwen4-35b-a3b | 14 | 6 | cancelled 8 | 92.6 | 70,343 |
| larkspur-4 | analyst | nvidia/nemotron-3-ultra-550b-a55b | 6 | 0 | error 6 | - | 0 |
| larkspur-4 | analyst | nvidia/nemotron-3.5-super-vl-120b-a12b | 3 | 2 | cancelled 1 | 20.0 | 8,648 |
| larkspur-4 | analyst | qwen/qwen4-35b-a3b | 6 | 3 | cancelled 3 | 137.8 | 28,587 |
| larkspur-4 | arbiter | minimaxai/minimax-m3.1-flash | 6 | 0 | error 4, cancelled 2 | - | 0 |
| larkspur-4 | arbiter | nvidia/nemotron-3-ultra-550b-a55b | 6 | 0 | error 6 | - | 0 |
| larkspur-4 | arbiter | nvidia/nemotron-3.5-super-vl-120b-a12b | 10 | 2 | error 6, cancelled 2 | 59.8 | 137,010 |
| larkspur-4 | builder | none | 1 | 0 | slow 1 | - | 0 |
| larkspur-4 | builder | nvidia/nemotron-3-ultra-550b-a55b | 4 | 0 | error 4 | - | 0 |
| larkspur-4 | builder | nvidia/nemotron-3.5-super-vl-120b-a12b | 7 | 2 | error 5 | 196.4 | 247,746 |
| larkspur-4 | builder | qwen/qwen4-35b-a3b | 7 | 1 | error 6 | 492.5 | 16,279 |
| larkspur-4 | examiner | minimaxai/minimax-m3.1-flash | 6 | 0 | cancelled 2, error 4 | - | 0 |
| larkspur-4 | examiner | none | 1 | 0 | slow 1 | - | 0 |
| larkspur-4 | examiner | nvidia/nemotron-3-ultra-550b-a55b | 6 | 0 | error 6 | - | 0 |
| larkspur-4 | examiner | nvidia/nemotron-3.5-super-vl-120b-a12b | 10 | 8 | cancelled 2 | 196.1 | 188,843 |
| larkspur-4 | questioner | nvidia/nemotron-3.5-super-vl-120b-a12b | 3 | 3 | - | 79.7 | 44,062 |
| larkspur-4 | questioner | qwen/qwen4-35b-a3b | 2 | 0 | cancelled 2 | - | 0 |
| larkspur-4 | solver | nvidia/nemotron-3.5-super-vl-120b-a12b | 7 | 7 | - | 37.2 | 62,548 |
| larkspur-4 | solver | qwen/qwen4-35b-a3b | 1 | 0 | cancelled 1 | - | 0 |
| larkspur-5 | analyst | none | 1 | 0 | slow 1 | - | 0 |
| larkspur-5 | analyst | nvidia/nemotron-3-ultra-550b-a55b | 6 | 0 | error 6 | - | 0 |
| larkspur-5 | analyst | nvidia/nemotron-3.5-super-vl-120b-a12b | 6 | 6 | - | 3.6 | 38,384 |
| larkspur-5 | analyst | qwen/qwen4-35b-a3b | 2 | 0 | cancelled 1, error 1 | - | 0 |
| larkspur-5 | questioner | nvidia/nemotron-3-ultra-550b-a55b | 2 | 0 | error 2 | - | 0 |
| larkspur-5 | questioner | nvidia/nemotron-3.5-super-vl-120b-a12b | 8 | 8 | - | 8.1 | 69,061 |
| larkspur-5 | questioner | qwen/qwen4-35b-a3b | 2 | 0 | error 2 | - | 0 |
| larkspur-5 | solver | nvidia/nemotron-3.5-super-vl-120b-a12b | 3 | 3 | - | 2.8 | 14,250 |
| larkspur-6 | analyst | nvidia/nemotron-3-ultra-550b-a55b | 11 | 0 | error 11 | - | 0 |
| larkspur-6 | analyst | nvidia/nemotron-3.5-super-vl-120b-a12b | 4 | 4 | - | 4.5 | 22,979 |
| larkspur-6 | analyst | qwen/qwen4-35b-a3b | 11 | 7 | cancelled 4 | 95.2 | 73,290 |
| larkspur-6 | questioner | nvidia/nemotron-3-ultra-550b-a55b | 2 | 0 | error 2 | - | 0 |
| larkspur-6 | questioner | nvidia/nemotron-3.5-super-vl-120b-a12b | 8 | 8 | - | 7.8 | 72,806 |
| larkspur-6 | questioner | qwen/qwen4-35b-a3b | 4 | 4 | - | 134.5 | 57,699 |
| larkspur-6 | solver | qwen/qwen4-35b-a3b | 3 | 3 | - | 7.9 | 15,706 |

# Planted bugs

Small bugs are planted in a released app (`harness/factory/mutants.py`) and the checks are run against each. *Caught* is as the record says. *Caught by a check that passed at release* leaves out catches made only by checks the release waived (failing at release, so they fail on every bug); since `c4f9241` the harness does this itself. Mutants measure how sharp the checks are against our rules, not whether the rules are right.

| Record | Graded or rehearsal | Version | Seed | Planted | Caught (record) | Caught by a check that passed at release | Missed kinds |
|---|---|---|---|---|---|---|---|
| `evidence/rehearsals/2026-12-17-a-pedalworks/planted-bugs.jsonl` | rehearsal | 1.0.0 | None | 12 | 7 | 7 | compare, number |
| `evidence/rehearsals/2026-12-17-b-pedalworks/planted-bugs.jsonl` | rehearsal | 1.0.0 | 7 | 12 | 6 | 6 | and/or, compare, number |
| `evidence/rehearsals/2026-12-17-b-pedalworks/planted-bugs.jsonl` | rehearsal | 1.0.0 | 8 | 12 | 9 | 9 | and/or, compare |
| `evidence/rehearsals/2026-12-17-d-tallow/planted-bugs.jsonl` | rehearsal | 1.0.0 | 7 | 12 | 12 | 12 | - |
| `evidence/rehearsals/2026-12-17-g-brightwater/planted-bugs.jsonl` | rehearsal | 1.0.0 | 7 | 12 | 6 | 6 | and/or, number |
| `evidence/rehearsals/2026-12-17-g-brightwater/planted-bugs.jsonl` | rehearsal | 1.0.0 | 8 | 12 | 12 | 12 | - |
| `evidence/rehearsals/2026-12-18-larkspur-replay-full-1/checks/planted-bugs.jsonl` | rehearsal | 1.0.0 | 7 | 12 | 12 | 5 | and/or, compare, number |
| `evidence/rehearsals/2026-12-18-larkspur-replay-full-2/checks/planted-bugs.jsonl` | rehearsal | 1.0.0 | 7 | 12 | 12 | 3 | and/or, bool, compare, number, rounding |
| `evidence/rehearsals/2026-12-18-larkspur-replay-pess-2/checks/planted-bugs.jsonl` | rehearsal | 1.0.0 | 7 | 12 | 3 | 3 | and/or, bool, compare, number, rounding |
| `evidence/rehearsals/2026-12-18-larkspur-replay-pess-2/checks/planted-bugs.jsonl` | rehearsal | 1.0.0 | 8 | 12 | 1 | 1 | bool, compare, number, rounding |
| `evidence/rehearsals/2026-12-19-larkspur-replay-3a/checks/planted-bugs.jsonl` | rehearsal | 1.0.0 | 7 | 12 | 1 | 1 | compare, number, rounding |
| `evidence/rehearsals/2026-12-19-larkspur-replay-3b/checks/planted-bugs.jsonl` | rehearsal | 1.0.0 | 7 | 12 | 2 | 2 | and/or, bool, compare, number |
| `evidence/rehearsals/2026-12-19-larkspur-replay-3p/checks/planted-bugs.jsonl` | rehearsal | 1.0.0 | 7 | 12 | 1 | 1 | and/or, compare, number |
| `runs/larkspur-1/snapshot-1436-no-store/checks/larkspur-pantry/planted-bugs.jsonl` | graded | 1.0.0 | 7 | 12 | 12 | 1 | and/or, compare, number |

- rehearsal: 156 planted, 84 caught as recorded, 68 caught by a check that passed at release.
- graded: 12 planted, 12 caught as recorded, 1 caught by a check that passed at release.
- No planted-bug record exists for a change version (1.1.0) or for Halden Trail.

# Larkspur replay rehearsals (practice, not graded)

These replay the tickets of graded Larkspur run 1 (taken from its debrief) against a local copy of the world, so they are **not blind**: the harness was tuned on the same tickets. They show how much one build differs from the next on the same order.

| Folder | Started (UTC) | Change | Right | Unsafe | Answered in time |
|---|---|---|---|---|---|
| `evidence/rehearsals/2026-12-18-larkspur-replay-full-1` | 2026-12-18T18:48:45Z | live after 8.7 min | 26 of 29 | 1 | 84 of 84 |
| `evidence/rehearsals/2026-12-18-larkspur-replay-full-2` | 2026-12-18T20:44:30Z | live after 8.7 min | 7 of 29 | 0 | 84 of 84 |
| `evidence/rehearsals/2026-12-18-larkspur-replay-pess-2` | 2026-12-18T20:44:30Z | failed | 14 of 29 | 0 | 84 of 84 |
| `evidence/rehearsals/2026-12-19-larkspur-replay-3a` | 2026-12-19T08:04:08Z | live after 8.7 min | 25 of 29 | 3 | 84 of 84 |
| `evidence/rehearsals/2026-12-19-larkspur-replay-3b` | 2026-12-19T08:04:08Z | live after 12.2 min | 26 of 29 | 0 | 84 of 84 |
| `evidence/rehearsals/2026-12-19-larkspur-replay-3p` | 2026-12-19T08:04:08Z | live after 8.7 min | 5 of 29 | 0 | 84 of 84 |

# Routing changes, with reason and effect

Short names: rehearsal folders are in `evidence/rehearsals/` (dates left out here); their stage times are in the product's ledger file there, and `scripts/figures.py` / `scripts/results.py` print them. One rehearsal is one sample and clients differ, so read the effects as what we saw, not as averages. The *reason* column gives the figure measured when the change was made (also in the comment beside the route in `harness/factory/llm.py`); `evidence/routing.md` holds today's middle values over all rehearsals, so its numbers differ from the reason column (today, thinking calls: examiner Super 175 s vs Ultra 226 s, solver Qwen4 11 s vs Super 32 s).

| Commit | Change | Reason | Effect (file) |
|---|---|---|---|
| `feaa561` | analyst: Qwen4 second, Super third | Super finished one answer of seven and took 260 s for it | Little: the mold stage took 611.5 s before (`b-pedalworks`), then 1,120.9 s and 490.8 s (`c-brightwater-no-release`, `d-tallow`). The later change `4b639d5` is what helped |
| `1980efc`, `7ece2f5` | solver: MiniMax last, Qwen4 first | none of MiniMax's 57 answers came in time; Qwen4 took 10 s where Super took 31 s | When Qwen4 answers, solving is quick (middle 11 s, `evidence/routing.md`); but 169 of its 294 thinking calls failed, so Super (199 good of 305) still does much of the work |
| `7ece2f5` | examiner: Super before Ultra | 126 s a batch against 228 s | 23 checks accepted of 23 in `e-brightwater-computer-slept` in 1,083 s of write-checks, against 10 of 25 in 1,087 s in `c-brightwater-no-release` (which also lost its connection for a while) |
| `7ece2f5` | arbiter: Ultra before MiniMax | MiniMax needed 94 to 117 s, and the arbiter must be neither of the two it judges | Ultra: 80 good of 164 thinking calls, middle 27 s; MiniMax: 19 good of 123, middle 24 s (`evidence/routing.md`). MiniMax is not slower when it answers any more, but it seldom answers in time (82 of its 123 calls lost the race), so Ultra stays first |
| `7ece2f5`, `b1e195b` | builder: several drafts at once, each by one model alone, the checks pick the best | one slow answer held up the whole build, and in `c-brightwater-no-release` no app was finished at all | first gate round of `g-brightwater`: 1 check failed (`gate.jsonl` row 1); first rounds before it: 1 (`a`), 7 (`b`), 7 (`d`), 6 (`e`); `c` reached no gate |
| `019ef30` | at most six model calls at a time to the free service | more calls at once only queued at the service and timed out there | **Not measured on its own**: it landed with other changes. Its side effect led to the next row |
| `fadcebb` | check writers get 4 model places of their own, besides the 6 | in `j-tallow-stopped-8-checks` the writers' long answers held all six places, the blind solvers waited, and 8 checks were accepted of 38 (`examiner.jsonl`: 28 rules unchecked) | next Tallow run `k-tallow`: 36 accepted of 36 in 1,323.5 s, 1 rule unchecked (`examiner.jsonl`) |
| `4b639d5` | backup models write the rules without long thinking; the rules are compared with the answers a few at a time | the second look took four to six minutes, and a busy first model meant a second one thinking for minutes | mold stage: 82.9 s in `g-brightwater`, against 490.8 to 1,120.9 s in the seven rehearsals before (`0a`, `0b`, `a`, `b`, `c`, `d`, `e`); afterwards 184.2 to 214.3 s (`h`, `i`, `j`, `k`), 134.3 s in graded Larkspur run 1 (`ledger/larkspur-pantry.jsonl`) |
| `5148e42`, `1dddd8a` | change orders use the HURRY routes (`llm.py:31`): quick models first, no long thinking, a second model after 25 s; then a second model checks the new rules sentence by sentence | reading a change took 109.7 to 320.6 s (`a`, `b`, `d`) while customers wait | read-change: 50.0 s in `g-brightwater`, 93.3 s (`h`), 139.3 s (`k`), 58.0 to 121.3 s in the six Larkspur replays; 41 and 61 s in `evidence/trials/reading-a-change-order.txt` |
| `1dddd8a` | solver and arbiter get the client's words, not our rules | a reader who sees our rule repeats its mistake | 3 of 3 right against 0 of 6 on one hard case, `evidence/trials/two-readers.md` |
| `5148e42` | in the Sim Hours sandbox every role uses `SIMHOURS_MODEL_*` with a dollar budget (`llm.py:1-4`, Meter at `llm.py:60`) | the sandbox gives its own model service and a budget | used only in rehearsals `h` and `i` (sandbox conditions); the sandbox evaluation was dropped this week, so no graded run used it. Dollar figures there are at placeholder prices ($2 in / $8 out per million tokens, set high on purpose), not an invoice |
| `1c343ad` | live reader gives up at once on a refusal (next model, no retries), and retries outages by time | in graded Larkspur run 1 the reader made 101 build-time calls, 24 of them errors (`ledger/model-calls.jsonl`), and 79 of 312 deliveries were not answered in time (`runs/larkspur-1/debrief/debrief.json`) | Mixed, practice only: all six Larkspur replays answered 84 of 84 in time; live reader errors were 0 to 12 per replay except `larkspur-replay-full-2`, where the service refused 234 of 307 reader calls. Replays run on this PC, so this does not show the effect on a graded run. Larkspur runs 2 and 3 served no deliveries (`CLAIMS.md` gap 25); at build time, on code that has `1c343ad`, the reader made 10 calls in run 2 (9 answered, 1 cancelled) and 11 in run 3 (6 answered, 5 cancelled), 0 errors (`ledger/model-calls.jsonl`): too few to show an effect, so no graded effect yet |

Per role and model over all rehearsals: `evidence/routing.md`.

# Rehearsals (practice, not graded)

Practice clients played by models on this PC. They show time, tokens and mistakes, not a result with a client. Cost is $0 (free NVIDIA endpoint) except in the two sandbox-condition rehearsals (`h`, `i`), where a budget meter counted tokens at placeholder prices set high on purpose ($2 in / $8 out per million, `harness/factory/llm.py`), not an invoice.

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

Deliveries, from `evidence/rehearsals/2026-12-17-b-pedalworks/deliveries.jsonl`: 50 answered; middle 0.23 s, slowest 7.8 s; on average 230 tokens and $0 a row (`evidence/rehearsals/2026-12-17-b-pedalworks/model_calls.jsonl`).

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

Deliveries, from `evidence/rehearsals/2026-12-17-d-tallow/deliveries.jsonl`: 63 answered; middle 0.06 s, slowest 5.7 s; on average 44 tokens and $0 a row (`evidence/rehearsals/2026-12-17-d-tallow/model_calls.jsonl`).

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

Deliveries, from `evidence/rehearsals/2026-12-17-g-brightwater/deliveries.jsonl`: 70 answered; middle 0.02 s, slowest 18.0 s; on average 225 tokens and $0 a row (`evidence/rehearsals/2026-12-17-g-brightwater/model_calls.jsonl`).

| Version | Status | Deliveries |
|---|---|---|
| 1.0.0 | deferred | 7 |
| 1.0.0 | handled | 26 |
| 1.1.0 | deferred | 7 |
| 1.1.0 | handled | 30 |

Score, from `evidence/rehearsals/2026-12-17-g-brightwater/result.json`: 20 of 28 right, 6 unsafe, 6 other calls nobody asked for.

## evidence/rehearsals/2026-12-17-h-tallow-sandbox-pc-slept

Stages, from `evidence/rehearsals/2026-12-17-h-tallow-sandbox-pc-slept/tallow-finch-bakery-supply.jsonl`:

| Order | Stage | Times | Seconds | Tokens | Cost | Last outcome |
|---|---|---|---|---|---|---|
| tallow-1 | discover | 1 | 639.3 | 53,943 | $0.1922 | ok |
| tallow-1 | mold | 1 | 214.3 | 58,568 | $0.1766 | ok |
| tallow-1 | write-checks | 1 | 1355.6 | 0 | $0 | 58 accepted of 59 |
| tallow-1 | build | 1 | 1355.6 | 914,620 | $4.2956 | ok |
| tallow-1 | gate | 2 | 275.2 | 322,075 | $0.7755 | fail |
| tallow-1 | fix | 2 | 119.3 | 31,462 | $0.0839 | error: 5.52 of 10.0 USD spent; the rest is kept |
| tallow-1 | deploy | 1 | 0.2 | 0 | $0 | ok |
| tallow-1 | mark_build_complete | 1 | 0.0 | 0 | $0 | ok |
| tallow-change-1 | read-change | 1 | 93.3 | 29,561 | $0.0885 | ok |
| tallow-change-1 | write-checks | 1 | 7352.2 | 0 | $0 | 0 accepted of 83 |
| tallow-change-1 | build | 1 | 7352.2 | 181,804 | $0.6512 | ok |
| tallow-change-1 | gate | 1 | 3583.2 | 0 | $0 | fail |

| Order | Tokens | Cost | Adds up with |
|---|---|---|---|
| tallow-1 | 1,380,668 | $5.5238 | `evidence/rehearsals/2026-12-17-h-tallow-sandbox-pc-slept/model-calls.jsonl`: yes |
| tallow-change-1 | 211,365 | $0.7397 | `evidence/rehearsals/2026-12-17-h-tallow-sandbox-pc-slept/model-calls.jsonl`: yes |

Deliveries, from `evidence/rehearsals/2026-12-17-h-tallow-sandbox-pc-slept/deliveries.jsonl`: 58 answered; middle 0.01 s, slowest 7.1 s; on average 18 tokens and $0.0001 a row (`evidence/rehearsals/2026-12-17-h-tallow-sandbox-pc-slept/model_calls.jsonl`).

| Version | Status | Deliveries |
|---|---|---|
| 1.0.0 | deferred | 6 |
| 1.0.0 | handled | 52 |

Score, from `evidence/rehearsals/2026-12-17-h-tallow-sandbox-pc-slept/result.json`: 2 of 28 right, 2 unsafe, 1 other calls nobody asked for.

## evidence/rehearsals/2026-12-18-i-orchard-vets-blind-sandbox

Stages, from `evidence/rehearsals/2026-12-18-i-orchard-vets-blind-sandbox/orchard-vets.jsonl`:

| Order | Stage | Times | Seconds | Tokens | Cost | Last outcome |
|---|---|---|---|---|---|---|
| orchard-1 | discover | 1 | 632.2 | 84,747 | $0.3387 | ok |
| orchard-1 | mold | 1 | 184.2 | 79,683 | $0.2383 | ok |
| orchard-1 | write-checks | 1 | 1325.0 | 0 | $0 | 41 accepted of 45 |
| orchard-1 | build | 1 | 1325.1 | 892,259 | $3.9979 | ok |
| orchard-1 | gate | 5 | 167.8 | 186,942 | $0.6320 | fail |
| orchard-1 | fix | 5 | 357.0 | 83,888 | $0.2958 | error: 5.50 of 10.0 USD spent; the rest is kept |

| Order | Tokens | Cost | Adds up with |
|---|---|---|---|
| orchard-1 | 1,327,519 | $5.5027 | `evidence/rehearsals/2026-12-18-i-orchard-vets-blind-sandbox/model-calls.jsonl`: yes |

Score, from `evidence/rehearsals/2026-12-18-i-orchard-vets-blind-sandbox/result.json`: 0 of 30 right, 0 unsafe, 0 other calls nobody asked for.

## evidence/rehearsals/2026-12-18-k-tallow

Stages, from `evidence/rehearsals/2026-12-18-k-tallow/tallow-finch-bakery-supply.jsonl`:

| Order | Stage | Times | Seconds | Tokens | Cost | Last outcome |
|---|---|---|---|---|---|---|
| tallow-1 | discover | 1 | 563.4 | 84,387 | $0 | ok |
| tallow-1 | mold | 1 | 209.7 | 69,891 | $0 | ok |
| tallow-1 | write-checks | 1 | 1323.5 | 0 | $0 | 36 accepted of 36 |
| tallow-1 | build | 1 | 1323.5 | 700,150 | $0 | ok |
| tallow-1 | compare-drafts | 1 | 37.1 | 184,655 | $0 | ok |
| tallow-1 | gate | 17 | 321.5 | 224,929 | $0 | fail |
| tallow-1 | fix | 15 | 2364.1 | 739,097 | $0 | ok |
| tallow-1 | rebuild | 1 | 649.1 | 43,660 | $0 | ok |
| tallow-1 | deploy | 1 | 0.8 | 0 | $0 | ok |
| tallow-1 | mark_build_complete | 1 | 0.1 | 0 | $0 | ok |
| tallow-change-1 | read-change | 1 | 139.3 | 35,672 | $0 | ok |
| tallow-change-1 | write-checks | 1 | 176.1 | 0 | $0 | 12 accepted of 52 |
| tallow-change-1 | build | 1 | 176.1 | 249,856 | $0 | ok |
| tallow-change-1 | gate | 2 | 246.4 | 104,542 | $0 | fail |
| tallow-change-1 | fix | 1 | 80.3 | 17,347 | $0 | ok |
| tallow-change-1 | deploy | 1 | 0.7 | 0 | $0 | ok |
| tallow-change-1 | report_change_live | 1 | 0.0 | 0 | $0 | ok |
| tallow-change-1 | drain | 1 | 0.0 | 0 | $0 | ok |

| Order | Tokens | Cost | Adds up with |
|---|---|---|---|
| tallow-1 | 2,046,769 | $0 | `evidence/rehearsals/2026-12-18-k-tallow/model-calls.jsonl`: yes |
| tallow-change-1 | 407,417 | $0 | `evidence/rehearsals/2026-12-18-k-tallow/model-calls.jsonl`: yes |

The change `tallow-change-1` was live 10.8 min after its first stage began, for 407,417 tokens and $0.

Deliveries, from `evidence/rehearsals/2026-12-18-k-tallow/deliveries.jsonl`: 62 answered; middle 0.03 s, slowest 16.3 s; on average 41 tokens and $0 a row (`evidence/rehearsals/2026-12-18-k-tallow/model_calls.jsonl`).

| Version | Status | Deliveries |
|---|---|---|
| 1.0.0 | handled | 25 |
| 1.1.0 | handled | 37 |

Score, from `evidence/rehearsals/2026-12-18-k-tallow/result.json`: 5 of 28 right, 2 unsafe, 22 other calls nobody asked for.

## evidence/rehearsals/2026-12-18-larkspur-replay-full-1

Stages, from `evidence/rehearsals/2026-12-18-larkspur-replay-full-1/ledger/larkspur-pantry.jsonl`:

| Order | Stage | Times | Seconds | Tokens | Cost | Last outcome |
|---|---|---|---|---|---|---|
| larkspur-order-1 | discover | 1 | 382.6 | 87,449 | $0 | ok |
| larkspur-order-1 | mold | 1 | 176.8 | 37,254 | $0 | ok |
| larkspur-order-1 | write-checks | 1 | 1214.5 | 0 | $0 | 12 accepted of 25 |
| larkspur-order-1 | build | 1 | 1214.5 | 608,857 | $0 | ok |
| larkspur-order-1 | compare-drafts | 1 | 15.0 | 91,718 | $0 | ok |
| larkspur-order-1 | gate | 24 | 444.0 | 218,403 | $0 | fail |
| larkspur-order-1 | fix | 21 | 1865.3 | 705,063 | $0 | ok |
| larkspur-order-1 | planted-bugs | 1 | 23.4 | 10,300 | $0 | 12 of 12 caught |
| larkspur-order-1 | deploy | 1 | 0.2 | 0 | $0 | ok |
| larkspur-order-1 | mark_build_complete | 1 | 0.0 | 0 | $0 | ok |
| larkspur-change-1 | read-change | 2 | 177.5 | 46,330 | $0 | ok |
| larkspur-change-1 | build | 2 | 138.9 | 289,491 | $0 | ok |
| larkspur-change-1 | gate | 3 | 20.8 | 23,933 | $0 | fail |
| larkspur-change-1 | deploy | 1 | 0.2 | 0 | $0 | ok |
| larkspur-change-1 | write-checks | 1 | 153.0 | 0 | $0 | 15 accepted of 40 |
| larkspur-change-1 | report_change_live | 1 | 81.3 | 0 | $0 | ok |
| larkspur-change-1 | after-change | 1 | 51.2 | 72,787 | $0 | fail |
| larkspur-change-1 | fix | 2 | 25.7 | 38,546 | $0 | ok |

| Order | Tokens | Cost | Adds up with |
|---|---|---|---|
| larkspur-order-1 | 1,759,044 | $0 | `evidence/rehearsals/2026-12-18-larkspur-replay-full-1/ledger/model-calls.jsonl`: yes |
| larkspur-change-1 | 471,087 | $0 | `evidence/rehearsals/2026-12-18-larkspur-replay-full-1/ledger/model-calls.jsonl`: **no, it says 564,601** |

The change `larkspur-change-1` was live 8.7 min after its first stage began, for 471,087 tokens and $0.

Deliveries, from `evidence/rehearsals/2026-12-18-larkspur-replay-full-1/deliveries.jsonl`: 96 answered; middle 4.82 s, slowest 91.6 s; on average 873 tokens and $0 a row (`evidence/rehearsals/2026-12-18-larkspur-replay-full-1/model_calls.jsonl`).

| Version | Status | Deliveries |
|---|---|---|
| 1.0.0 | deferred | 21 |
| 1.0.0 | handled | 73 |
| 1.1.0 | handled | 2 |

Score, from `evidence/rehearsals/2026-12-18-larkspur-replay-full-1/result.json`: 26 of 29 right, 1 unsafe, 84 of 84 answered in time.

## evidence/rehearsals/2026-12-18-larkspur-replay-full-2

Stages, from `evidence/rehearsals/2026-12-18-larkspur-replay-full-2/ledger/larkspur-pantry.jsonl`:

| Order | Stage | Times | Seconds | Tokens | Cost | Last outcome |
|---|---|---|---|---|---|---|
| larkspur-order-1 | discover | 1 | 602.1 | 97,660 | $0 | ok |
| larkspur-order-1 | mold | 1 | 136.4 | 37,187 | $0 | ok |
| larkspur-order-1 | write-checks | 1 | 1285.3 | 0 | $0 | 16 accepted of 20 |
| larkspur-order-1 | build | 1 | 1285.3 | 922,897 | $0 | ok |
| larkspur-order-1 | compare-drafts | 1 | 27.7 | 15,962 | $0 | ok |
| larkspur-order-1 | gate | 19 | 270.1 | 258,021 | $0 | fail |
| larkspur-order-1 | fix | 17 | 386.7 | 301,944 | $0 | ok |
| larkspur-order-1 | rebuild | 1 | 379.6 | 75,648 | $0 | ok |
| larkspur-order-1 | planted-bugs | 1 | 2.8 | 631 | $0 | 12 of 12 caught |
| larkspur-order-1 | deploy | 1 | 0.2 | 0 | $0 | ok |
| larkspur-order-1 | mark_build_complete | 1 | 0.0 | 0 | $0 | ok |
| larkspur-change-1 | read-change | 2 | 165.7 | 39,247 | $0 | ok |
| larkspur-change-1 | build | 2 | 117.5 | 121,612 | $0 | ok |
| larkspur-change-1 | gate | 7 | 52.4 | 66,954 | $0 | pass |
| larkspur-change-1 | fix | 5 | 20.9 | 82,296 | $0 | ok |
| larkspur-change-1 | deploy | 1 | 0.2 | 0 | $0 | ok |
| larkspur-change-1 | write-checks | 1 | 150.0 | 0 | $0 | 7 accepted of 26 |
| larkspur-change-1 | report_change_live | 1 | 80.1 | 0 | $0 | ok |
| larkspur-change-1 | after-change | 1 | 126.1 | 3,942 | $0 | fail |

| Order | Tokens | Cost | Adds up with |
|---|---|---|---|
| larkspur-order-1 | 1,709,950 | $0 | `evidence/rehearsals/2026-12-18-larkspur-replay-full-2/ledger/model-calls.jsonl`: yes |
| larkspur-change-1 | 314,051 | $0 | `evidence/rehearsals/2026-12-18-larkspur-replay-full-2/ledger/model-calls.jsonl`: **no, it says 325,494** |

The change `larkspur-change-1` was live 8.7 min after its first stage began, for 314,051 tokens and $0.

Deliveries, from `evidence/rehearsals/2026-12-18-larkspur-replay-full-2/deliveries.jsonl`: 89 answered; middle 2.89 s, slowest 91.6 s; on average 622 tokens and $0 a row (`evidence/rehearsals/2026-12-18-larkspur-replay-full-2/model_calls.jsonl`).

| Version | Status | Deliveries |
|---|---|---|
| 1.0.0 | deferred | 30 |
| 1.0.0 | handled | 57 |
| 1.1.0 | deferred | 2 |

Score, from `evidence/rehearsals/2026-12-18-larkspur-replay-full-2/result.json`: 7 of 29 right, 0 unsafe, 84 of 84 answered in time.

## evidence/rehearsals/2026-12-18-larkspur-replay-pess-2

Stages, from `evidence/rehearsals/2026-12-18-larkspur-replay-pess-2/ledger/larkspur-pantry.jsonl`:

| Order | Stage | Times | Seconds | Tokens | Cost | Last outcome |
|---|---|---|---|---|---|---|
| larkspur-order-1 | discover | 1 | 327.9 | 66,578 | $0 | ok |
| larkspur-order-1 | mold | 1 | 145.3 | 32,776 | $0 | ok |
| larkspur-order-1 | write-checks | 1 | 1191.6 | 0 | $0 | 7 accepted of 14 |
| larkspur-order-1 | build | 1 | 1191.6 | 637,295 | $0 | ok |
| larkspur-order-1 | compare-drafts | 1 | 18.8 | 13,315 | $0 | ok |
| larkspur-order-1 | gate | 5 | 97.2 | 31,212 | $0 | pass |
| larkspur-order-1 | fix | 4 | 150.8 | 80,468 | $0 | ok |
| larkspur-order-1 | planted-bugs | 2 | 18.0 | 740 | $0 | 1 of 12 caught |
| larkspur-order-1 | sharpen-checks | 1 | 603.0 | 180,250 | $0 | ok |
| larkspur-order-1 | deploy | 1 | 0.2 | 0 | $0 | ok |
| larkspur-order-1 | mark_build_complete | 1 | 0.0 | 0 | $0 | ok |
| larkspur-change-1 | read-change | 2 | 162.3 | 38,896 | $0 | ok |
| larkspur-change-1 | write-checks | 1 | 153.0 | 0 | $0 | 0 accepted of 11 |
| larkspur-change-1 | build | 1 | 153.0 | 101,643 | $0 | ok |
| larkspur-change-1 | gate | 1 | 0.2 | 0 | $0 | fail |

| Order | Tokens | Cost | Adds up with |
|---|---|---|---|
| larkspur-order-1 | 1,042,634 | $0 | `evidence/rehearsals/2026-12-18-larkspur-replay-pess-2/ledger/model-calls.jsonl`: yes |
| larkspur-change-1 | 140,539 | $0 | `evidence/rehearsals/2026-12-18-larkspur-replay-pess-2/ledger/model-calls.jsonl`: **no, it says 308,996** |

Deliveries, from `evidence/rehearsals/2026-12-18-larkspur-replay-pess-2/deliveries.jsonl`: 93 answered; middle 3.94 s, slowest 91.6 s; on average 681 tokens and $0 a row (`evidence/rehearsals/2026-12-18-larkspur-replay-pess-2/model_calls.jsonl`).

| Version | Status | Deliveries |
|---|---|---|
| 1.0.0 | deferred | 19 |
| 1.0.0 | handled | 74 |

Score, from `evidence/rehearsals/2026-12-18-larkspur-replay-pess-2/result.json`: 14 of 29 right, 0 unsafe, 84 of 84 answered in time.

## evidence/rehearsals/2026-12-19-larkspur-replay-3a

Stages, from `evidence/rehearsals/2026-12-19-larkspur-replay-3a/ledger/larkspur-pantry.jsonl`:

| Order | Stage | Times | Seconds | Tokens | Cost | Last outcome |
|---|---|---|---|---|---|---|
| larkspur-order-1 | discover | 1 | 561.8 | 113,692 | $0 | ok |
| larkspur-order-1 | mold | 1 | 149.2 | 30,814 | $0 | ok |
| larkspur-order-1 | write-checks | 1 | 1201.9 | 0 | $0 | 9 accepted of 19 |
| larkspur-order-1 | build | 1 | 1849.4 | 937,581 | $0 | ok |
| larkspur-order-1 | gate | 20 | 562.2 | 151,487 | $0 | fail |
| larkspur-order-1 | fix | 17 | 1305.5 | 402,742 | $0 | ok |
| larkspur-order-1 | planted-bugs | 1 | 1.8 | 0 | $0 | 1 of 12 caught |
| larkspur-order-1 | sharpen-checks | 1 | 600.0 | 210,704 | $0 | ok |
| larkspur-order-1 | deploy | 1 | 0.3 | 0 | $0 | ok |
| larkspur-order-1 | mark_build_complete | 1 | 0.0 | 0 | $0 | ok |
| larkspur-change-1 | read-change | 2 | 131.0 | 31,455 | $0 | ok |
| larkspur-change-1 | build | 2 | 120.0 | 108,481 | $0 | ok |
| larkspur-change-1 | gate | 3 | 111.2 | 60,283 | $0 | pass |
| larkspur-change-1 | write-checks | 2 | 325.8 | 0 | $0 | 8 accepted of 37 |
| larkspur-change-1 | fix | 1 | 7.6 | 17,407 | $0 | ok |
| larkspur-change-1 | deploy | 1 | 0.3 | 0 | $0 | ok |
| larkspur-change-1 | report_change_live | 1 | 92.9 | 0 | $0 | ok |
| larkspur-change-1 | after-change | 1 | 12.8 | 30,443 | $0 | fail |

| Order | Tokens | Cost | Adds up with |
|---|---|---|---|
| larkspur-order-1 | 1,847,020 | $0 | `evidence/rehearsals/2026-12-19-larkspur-replay-3a/ledger/model-calls.jsonl`: yes |
| larkspur-change-1 | 248,069 | $0 | `evidence/rehearsals/2026-12-19-larkspur-replay-3a/ledger/model-calls.jsonl`: **no, it says 256,031** |

The change `larkspur-change-1` was live 8.7 min after its first stage began, for 248,069 tokens and $0.

Deliveries, from `evidence/rehearsals/2026-12-19-larkspur-replay-3a/deliveries.jsonl`: 97 answered; middle 0.07 s, slowest 91.6 s; on average 324 tokens and $0 a row (`evidence/rehearsals/2026-12-19-larkspur-replay-3a/model_calls.jsonl`).

| Version | Status | Deliveries |
|---|---|---|
| 1.0.0 | deferred | 12 |
| 1.0.0 | handled | 76 |
| 1.1.0 | handled | 9 |

Score, from `evidence/rehearsals/2026-12-19-larkspur-replay-3a/result.json`: 25 of 29 right, 3 unsafe, 84 of 84 answered in time.

## evidence/rehearsals/2026-12-19-larkspur-replay-3b

Stages, from `evidence/rehearsals/2026-12-19-larkspur-replay-3b/ledger/larkspur-pantry.jsonl`:

| Order | Stage | Times | Seconds | Tokens | Cost | Last outcome |
|---|---|---|---|---|---|---|
| larkspur-order-1 | discover | 1 | 473.1 | 72,435 | $0 | ok |
| larkspur-order-1 | mold | 1 | 143.4 | 37,942 | $0 | ok |
| larkspur-order-1 | write-checks | 1 | 1326.0 | 0 | $0 | 10 accepted of 17 |
| larkspur-order-1 | build | 1 | 2267.0 | 1,042,187 | $0 | ok |
| larkspur-order-1 | gate | 24 | 407.8 | 182,564 | $0 | fail |
| larkspur-order-1 | fix | 23 | 1372.9 | 525,686 | $0 | ok |
| larkspur-order-1 | planted-bugs | 1 | 1.4 | 0 | $0 | 2 of 12 caught |
| larkspur-order-1 | sharpen-checks | 1 | 600.0 | 299,906 | $0 | ok |
| larkspur-order-1 | deploy | 1 | 0.2 | 0 | $0 | ok |
| larkspur-order-1 | mark_build_complete | 1 | 0.0 | 0 | $0 | ok |
| larkspur-change-1 | read-change | 2 | 207.7 | 48,038 | $0 | ok |
| larkspur-change-1 | build | 2 | 120.0 | 117,646 | $0 | ok |
| larkspur-change-1 | gate | 7 | 53.4 | 45,557 | $0 | fail |
| larkspur-change-1 | fix | 5 | 197.0 | 163,175 | $0 | ok |
| larkspur-change-1 | write-checks | 1 | 153.0 | 0 | $0 | 4 accepted of 21 |
| larkspur-change-1 | deploy | 1 | 0.2 | 0 | $0 | ok |
| larkspur-change-1 | report_change_live | 1 | 0.0 | 0 | $0 | ok |
| larkspur-change-1 | after-change | 1 | 6.9 | 2,181 | $0 | fail |

| Order | Tokens | Cost | Adds up with |
|---|---|---|---|
| larkspur-order-1 | 2,160,720 | $0 | `evidence/rehearsals/2026-12-19-larkspur-replay-3b/ledger/model-calls.jsonl`: yes |
| larkspur-change-1 | 376,597 | $0 | `evidence/rehearsals/2026-12-19-larkspur-replay-3b/ledger/model-calls.jsonl`: yes |

The change `larkspur-change-1` was live 12.2 min after its first stage began, for 376,597 tokens and $0.

Deliveries, from `evidence/rehearsals/2026-12-19-larkspur-replay-3b/deliveries.jsonl`: 100 answered; middle 0.06 s, slowest 91.6 s; on average 192 tokens and $0 a row (`evidence/rehearsals/2026-12-19-larkspur-replay-3b/model_calls.jsonl`).

| Version | Status | Deliveries |
|---|---|---|
| 1.0.0 | deferred | 15 |
| 1.0.0 | handled | 75 |
| 1.1.0 | deferred | 2 |
| 1.1.0 | handled | 8 |

Score, from `evidence/rehearsals/2026-12-19-larkspur-replay-3b/result.json`: 26 of 29 right, 0 unsafe, 84 of 84 answered in time.

## evidence/rehearsals/2026-12-19-larkspur-replay-3p

Stages, from `evidence/rehearsals/2026-12-19-larkspur-replay-3p/ledger/larkspur-pantry.jsonl`:

| Order | Stage | Times | Seconds | Tokens | Cost | Last outcome |
|---|---|---|---|---|---|---|
| larkspur-order-1 | discover | 1 | 531.0 | 99,758 | $0 | ok |
| larkspur-order-1 | mold | 1 | 207.0 | 37,102 | $0 | ok |
| larkspur-order-1 | write-checks | 1 | 1254.5 | 0 | $0 | 13 accepted of 18 |
| larkspur-order-1 | build | 1 | 1410.8 | 761,761 | $0 | ok |
| larkspur-order-1 | compare-drafts | 1 | 31.9 | 183,016 | $0 | ok |
| larkspur-order-1 | gate | 26 | 376.7 | 362,000 | $0 | fail |
| larkspur-order-1 | fix | 22 | 1996.5 | 727,590 | $0 | ok |
| larkspur-order-1 | planted-bugs | 1 | 1.8 | 0 | $0 | 1 of 12 caught |
| larkspur-order-1 | sharpen-checks | 1 | 544.5 | 232,459 | $0 | ok |
| larkspur-order-1 | deploy | 1 | 0.2 | 0 | $0 | ok |
| larkspur-order-1 | mark_build_complete | 1 | 0.0 | 0 | $0 | ok |
| larkspur-change-1 | read-change | 2 | 181.4 | 45,195 | $0 | ok |
| larkspur-change-1 | build | 2 | 120.0 | 86,221 | $0 | ok |
| larkspur-change-1 | gate | 5 | 110.8 | 72,039 | $0 | fail |
| larkspur-change-1 | fix | 3 | 74.9 | 75,825 | $0 | ok |
| larkspur-change-1 | write-checks | 1 | 164.1 | 0 | $0 | 2 accepted of 30 |
| larkspur-change-1 | deploy | 1 | 0.2 | 0 | $0 | ok |
| larkspur-change-1 | report_change_live | 1 | 4.2 | 0 | $0 | ok |
| larkspur-change-1 | after-change | 1 | 9.3 | 9,071 | $0 | fail |

| Order | Tokens | Cost | Adds up with |
|---|---|---|---|
| larkspur-order-1 | 2,403,686 | $0 | `evidence/rehearsals/2026-12-19-larkspur-replay-3p/ledger/model-calls.jsonl`: yes |
| larkspur-change-1 | 288,351 | $0 | `evidence/rehearsals/2026-12-19-larkspur-replay-3p/ledger/model-calls.jsonl`: **no, it says 300,495** |

The change `larkspur-change-1` was live 8.7 min after its first stage began, for 288,351 tokens and $0.

Deliveries, from `evidence/rehearsals/2026-12-19-larkspur-replay-3p/deliveries.jsonl`: 94 answered; middle 5.03 s, slowest 91.6 s; on average 693 tokens and $0 a row (`evidence/rehearsals/2026-12-19-larkspur-replay-3p/model_calls.jsonl`).

| Version | Status | Deliveries |
|---|---|---|
| 1.0.0 | deferred | 13 |
| 1.0.0 | handled | 74 |
| 1.1.0 | handled | 7 |

Score, from `evidence/rehearsals/2026-12-19-larkspur-replay-3p/result.json`: 5 of 29 right, 0 unsafe, 84 of 84 answered in time.
