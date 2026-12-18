# Design

How the harness turns a client it has never met into a running, checked app. Halden Trail (interim) keeps its own hand-checked desk in `products/halden_trail`; every other client goes through the factory in `harness/factory/`.

```
submit_order -> discover -> mold -> build <-> gate -> release -> live
                  |                   |        |
              ask_person         builder     examiner + second solver + arbiter
              practice tools     (sees mold)  (checks kept in DATA/checks, outside the builder's reach)
```

| Part | File | What it does |
|---|---|---|
| Front door | `frontdoor.py` | The four contract tools. Signed, each order and delivery done once |
| Discovery | `factory/discovery.py` | Asks in rounds. Each round sees earlier answers, so it follows up. Tries the practice services to learn what replies look like. Writes the mold: every rule names its source, every default is marked |
| Builder | `factory/builder.py` | Writes `app.py` from the mold and the service list. It gets no file access at all: its prompt is everything it sees |
| Examiner | `factory/examiner.py` | Writes checks as data (event, service replies, expected calls), never code. It reads our rules. A second model solves each case blind, from **what the client's people said**, never from our rules; when the two differ a third decides by the same words, and a rule that says something else than the client is put right |
| Gate | `factory/gate.py` | Runs every check in a fresh state, then sends the same event again under a new id. Tells the builder which rule and which tool failed, never the expected value |
| App process | `factory/runner.py`, `factory/process.py` | Each version is its own process with an empty environment. It holds no token: every service call goes through the harness over a pipe |
| Live target | `factory/targets.py` | Where guardrails live: a key on every changing call, one reply per key, retries, kill switch, call limit |
| Product home | `factory/home.py` | One git repo per product, with issues. Each commit names its issue, order and run |
| Router | `router.py` | New version starts beside the old one; one pointer moves; started work stays on the version that began it |

## Decisions

- **Two readers, two sources.** In the second blind rehearsal a client said "we pay it at once" and our rule said "schedule it". The check author, the blind solver and the app all read the rule, agreed, and seven payments went on the schedule (`evidence/rehearsals/2026-12-17-d-tallow`). We put such an invoice to one model three times each way: with our rules, and with both, it was wrong all six times; with only the client's words it was right all three times (`evidence/trials/two-readers.md`; an earlier round, before the prompt said to mind euro and cents, was one right of two). So the solver and the arbiter no longer see the client's rules as we wrote them.
- **Cheap faults are found before the gate.** Code that calls a service that doesn't exist, forgets the key of a changing call, or uses a name nobody defined goes back to its author at once. Two models failed every check on one such habit.
- **Checks are data.** A wrong check can be read and struck out with a reason; generated test code cannot be trusted the same way.
- **The app never holds the service token.** Every service call goes through the harness, which adds the key, the count and the log line. The app process may not open files, sockets or other programs (an audit hook in `runner.py`, plus an import list in `builder.py`). This is a fence against mistakes. It is not a prison: code written on purpose to break out of a Python process can do so.
- **The same work is decided once.** A delivery sent again under a new id gets the first answer, whichever version is live by then. A retry of a half-finished delivery gets the replies its first try read, so it goes on instead of deciding again from changed records.
- **The change order wins** over what people say after it. Every number in it must appear in an altered rule, or the analyst is asked again. A second model then compares the new rules with the order, sentence by sentence.
- **A release that crashes on three live deliveries in a row is pulled**, and the version before it takes over.
- **Reading text uses a model; amounts, dates and limits do not.** `ctx.read` returns fields; the code decides.
- **A live event gets the shape the checks had.** Nobody shows an event's shape before the shift, so the checks guess it. In a rehearsal the guess was `{"invoice": "INV-1"}`, the shift sent the invoice's own fields, and the app answered "No invoice to process." to all 42 invoices. Now each released version knows the payload fields its checks used, and a live payload without them gets them from the payload itself (the whole payload, its id, a field inside, or the one field with a word in common). Fields are only added, never removed, and each addition is logged as `payload.fitted`.
- **The fixer sees unsafe failures first**, and the others in turns while it is stuck. In a blind rehearsal one unsafe check was never among the eight failures shown, and every version kept the unsafe call.
- **Check writers have model places of their own** (4, besides the 6 for everyone else). On a busy morning their long answers, each raced by two models, held all six places for minutes; the blind solvers waited until the time for checks was over, and 8 checks were left for 45 rules. Checks written but not solved in time are now kept, marked, and doubted at their first failure.
- **A wrong number is told as too high or too low, never by how much.** A fixer told only "wrong amount" counted one price difference twice for four rounds.
- **Apps that decide by word lists are sent back.** "contains 'gas'" passes the check that says gas and fails the tenant who writes "I smell something". Meaning comes from `ctx.read`.
- **Gate.** All checks must pass. When the time budget ends with failures left, a first release may go out only if no failing check is an unsafe action, and the waiver is written to the ledger. Under a money budget a first build stops fixing at 55% of it, so that a change can follow; if no version is safe to release by then, it may go on to 75%. A change that fails leaves the old version live.

## Model routing

Figures are middle values from `evidence/routing.md`, which `scripts/routing.py` makes from the model-call logs of the rehearsals. What was changed, why, and what it did: `evidence/routing-changes.md`.

| Role | First | Then | Why |
|---|---|---|---|
| questioner | Nemotron 3.5 Super | Qwen4, Ultra | asks short plain questions; a round takes it about 90 s |
| analyst | Nemotron 3 Ultra | Qwen4, Super | 18 s and 620 tokens an answer; Super needs 42 s with long thinking and 33 s without, so as a backup it goes without |
| examiner | Super | Ultra, MiniMax | 147 s a batch against 233 s for Ultra, which was first before |
| solver | Qwen4 35B | Super, MiniMax | not the examiner's model; 9 s against 30 s for Super, which was first before |
| arbiter | Ultra | MiniMax, Super | neither of the two it judges; 18 s against 94 s for MiniMax, which was first before |
| builder | Qwen4 35B with and without thinking, Super, Ultra | the whole route in turn | four drafts at once, each by one model alone; the checks pick the best. One slow answer used to hold up the whole build, and on a busy evening Qwen4 refused for hours |
| reader (live text) | Qwen4 35B | Inkling 2 Mini, Super | 2 s. On a busy evening it refuses more than half of its calls, and Inkling then answers, also in 2 s |

A change order arrives while customers wait: the questioner becomes Qwen4, the analyst writes without long thinking (41 and 61 s for two orders with the review included, `evidence/trials/reading-a-change-order.txt`; with it three answers took 84, 172 and 209 s), nobody but the solver and the arbiter thinks at length, and a second model starts after 25 s. When a service offers fewer than three models, examiner, solver and arbiter can no longer all differ; the checks are then weaker.

In the Sim Hours sandbox the same roles use `SIMHOURS_MODEL_OPENAI_BASE_URL`.
