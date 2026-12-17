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
| Examiner | `factory/examiner.py` | Writes checks as data (event, service replies, expected calls), never code. A second model solves each case without seeing the expected answer; when they differ, a third decides or the case is dropped |
| Gate | `factory/gate.py` | Runs every check in a fresh state, then sends the same event again under a new id. Tells the builder which rule and which tool failed, never the expected value |
| App process | `factory/runner.py`, `factory/process.py` | Each version is its own process with an empty environment. It holds no token: every service call goes through the harness over a pipe |
| Live target | `factory/targets.py` | Where guardrails live: a key on every changing call, one reply per key, retries, kill switch, call limit |
| Product home | `factory/home.py` | One git repo per product, with issues. Each commit names its issue, order and run |
| Router | `router.py` | New version starts beside the old one; one pointer moves; started work stays on the version that began it |

## Decisions

- **Checks are data.** A wrong check can be read and struck out with a reason; generated test code cannot be trusted the same way.
- **The app never holds the service token.** Every service call goes through the harness, which adds the key, the count and the log line. The app process may not open files, sockets or other programs (an audit hook in `runner.py`, plus an import list in `builder.py`). This is a fence against mistakes. It is not a prison: code written on purpose to break out of a Python process can do so.
- **The same work is decided once.** A delivery sent again under a new id gets the first answer, whichever version is live by then. A retry of a half-finished delivery gets the replies its first try read, so it goes on instead of deciding again from changed records.
- **The change order wins** over what people say after it. Every number in it must appear in an altered rule, or the analyst is asked again.
- **A release that crashes on three live deliveries in a row is pulled**, and the version before it takes over.
- **Reading text uses a model; amounts, dates and limits do not.** `ctx.read` returns fields; the code decides.
- **Gate.** All checks must pass. When the time budget ends with failures left, a first release may go out only if no failing check is an unsafe action, and the waiver is written to the ledger. A change that fails leaves the old version live.

## Model routing

| Role | First | Then | Why |
|---|---|---|---|
| questioner | Nemotron 3.5 Super | Qwen4, Ultra | short plain questions; in the rehearsal it missed 3 of 15 rules where Ultra missed 8 |
| analyst, examiner | Nemotron 3 Ultra | Super, Qwen4 / MiniMax | writes the mold in 6,800 tokens where Super and Qwen4 needed 16,500 and 21,600 |
| builder | Qwen4 35B | Super, MiniMax | correct code in 15 s in the probe, against 30-160 s for the others |
| solver | Super | MiniMax, Qwen4 | not the examiner's model. Inkling 2 Mini was first here until it spent 24,000 tokens on one answer and returned nothing, five times |
| arbiter | MiniMax M3.1 | Super, Ultra | neither of the two it judges |
| reader (live text) | Qwen4 35B | Inkling 2 Mini, Super | 1.8 s in the probe; a second model starts if the first is slow |

In the Sim Hours sandbox the same roles use `SIMHOURS_MODEL_OPENAI_BASE_URL`.
