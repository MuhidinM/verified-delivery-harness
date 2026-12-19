# Design

How the harness turns a client it has never met into a running, checked app. Two paths share one front door: Halden Trail (interim) is a hand-written desk in `products/halden_trail/`; every other client, Larkspur Pantry included, goes through the factory in `harness/factory/`.

```
submit_order -> discover -> mold -> create repo + issues -> write-checks || build -> gate <-> fix -> planted bugs -> deploy -> live
                  |                     (GitHub, harness token)            |              |                           |
             ask_person,           examiner + blind solver + arbiter    builder      checks repo $DATA/checks/<product>   router: one pointer
             practice tools        (checks never shown to the builder)  (prompt only)
change order -> read-change -> new rules -> new checks -> build 1.1.0 beside 1.0.0 -> gate -> switch -> old version drains
```

## Front door (`harness/frontdoor.py`)
The four contract tools (`describe`, `submit_order`, `order_status`, `deliver`) on `/mcp`, and webhooks on `/hooks`. Every call is signed with the Sim Hours secret (`verify`). An order and a delivery are each done once: a repeated `request_id` returns the stored first answer and, since `c4f9241`, writes a deliveries row with the note "repeat of request_id: first answer returned" (`t_deliver`). A *new* request_id for a case already answered gets the same answer (`_same_case`, note "same case as an earlier request_id"); its `served_by_version` is the version whose decision is returned, and no app runs for it.

## Discovery and the mold (`factory/discovery.py`)
Questions in rounds; each round sees the earlier answers, so it follows up. It tries the practice services to learn reply shapes. Every question and answer is logged to `conversations/<order>.jsonl`. The mold (`mold.md`, `mold.json`) gives each rule a **source** (`q<n>` = a logged answer, `d<n>` = a document, `brief`, `change`, or `default`), a DEFAULT mark and a **why**. Since `c4f9241` the writer is asked again if a rule lacks a source or why, a `q<n>` must exist, a mold-review finding must be adopted or listed as not adopted with a reason, and each work step ends with `[R<n>]` or `[default: reason]`. Halden Trail's mold was written by hand (see `products/halden_trail/mold.md`, which cites the logged lines). Index: `conversations/README.md`.

## Product repositories and issues (`factory/github.py`, `factory/home.py`)
At the first order the factory finds or creates the product repository on GitHub under the harness's own token (`HARNESS_GITHUB_TOKEN`, owner `HARNESS_GITHUB_OWNER`), opens an issue for the order and one per mold rule, commits as `verified-delivery-harness[bot]` naming the issue, order and run, tags each version, and at release closes each rule issue that has a passing check (with the check ids) or leaves it open with a comment. Ledger stages `create-repo` and `open-issues` hold the URLs. The token reaches git through the environment only, never a URL or the command line. Without a token the repo stays local and the ledger says so. This code is from `c4f9241` and has not yet run against github.com in a graded run (`CLAIMS.md`).

## Stages and how each is routed
Every stage writes a ledger line (`ledger/<product>.jsonl`: stage, models, tokens, cost, seconds, outcome) and every model call a line in `ledger/model-calls.jsonl`. Routes are in `harness/factory/llm.py:18-31`; each role has a first model and fallbacks, and a second model is started when the first is slow. Figures below are middle values over the 13 rehearsal logs listed in `evidence/routing.md` (`scripts/routing.py` over the rehearsals' model-call logs); every change of route and its reason is in `evidence/routing-changes.md` (copied into `RESULTS.md`), with the effect we saw where one was measured; two changes have none (CLAIMS gap 21).

| Role (stage) | First | Then | Why |
|---|---|---|---|
| questioner (discover) | Nemotron 3.5 Super | Qwen4, Ultra | 27 good of 40 thinking calls; Qwen4 only 4 of 26 |
| analyst (mold, read-change) | Nemotron 3 Ultra | Qwen4, Super | middle 16 s and 622 tokens an answer (Super 37 s); backups write without long thinking |
| examiner (write-checks) | Super | Ultra, MiniMax | middle 175 s a batch against 226 s for Ultra; 4 model places of its own besides the shared 6 |
| solver (write-checks, blind) | Qwen4 35B | Super, MiniMax | never the examiner's model; 11 s against 32 s for Super, but Qwen4 often refuses and Super then answers |
| arbiter (write-checks) | Ultra | MiniMax, Super | neither of the two it judges; Ultra 80 good of 164, MiniMax 19 of 123 |
| builder (build) | Qwen4 with and without thinking, Super, Ultra | the whole route | four drafts at once, one model each; the checks pick the best |
| fixer (fix) | Qwen4 | Super, Ultra, MiniMax | quick small edits; told the failing rule and tool, never the expected value |
| reader (live text, `ctx.read`) | Qwen4 | Inkling 2 Mini, Super | 2 s; Qwen4 refused 362 of 555 thinking calls, Inkling then answered (309 good of 373, 2 s); on a refusal it moves on at once |

A change order uses the HURRY routes (`llm.py:29`): quick models first, no long thinking except solver and arbiter, a second model after 25 s. With fewer than three models examiner, solver and arbiter cannot all differ, and the checks are weaker.

## Where the checks live, and how builders are kept from them
**Factory products:** a separate git repository per product, `$DATA/checks/<product>/` on the harness host (`factory.py` `_checks_dir`), never pushed to the product repo. It holds `<version>.json` (the checks as data: event, service replies, expected calls), `examiner.jsonl`, `gate.jsonl`, `struck.jsonl`, `planted-bugs.jsonl` and `coverage-<version>.json/.md`. Copies are kept for grading under `runs/<run>/checks/` and `molds/<product>/<run>/`. The builder and fixer get only a prompt (`builder.py`): the mold and the service list, then `gate.verdicts()` (rule id and kind of failure, never the expected value; `tests/test_factory.py`). They have no file or tool access. The built app runs in its own process with an empty environment and an audit hook that refuses files, sockets and subprocesses (`runner.py:137`); every service call goes through the harness. **Halden Trail:** its gate is `tests/test_desk_examples.py` in this repository, next to the hand-written desk, so there was no separation; disclosed in `CLAIMS.md`.

**Examiner configuration.** One model writes checks from our rules; a second (blind solver) works out each case from the client's own words only; when they differ a third (arbiter) decides from the same words, and a check or rule that disagrees with the client is struck or put right, with the reason in `struck.jsonl`.

**Gate (`factory/gate.py`).** Each check runs in a fresh world, then again under a new request_id (the same work must be done once). A check that moves money runs 3 times in fresh worlds (`GATE_MONEY_RUNS`) and passes only if all 3 pass; flaky ones are listed in `gate.jsonl`. All checks must pass; when time runs out a first release may go out only if no failing check is unsafe, and the waiver is written to the ledger and release notes. At release, `coverage.py` lists each rule's checks or why it has none, and names money rules with no check. Planted bugs (`mutants.py`) then measure whether the checks notice small changes; a waived check cannot count as catching one.

## Deployment and the traffic channel (`harness/router.py`, `factory/process.py`, `factory/runner.py`)
- **Deploy** = start the version's own process and health-check it (`router.deploy`). The front door is one FastAPI service, hosted on Render (`render.yaml`) or on this PC through a tunnel (`scripts/serve_pc.sh`); Sim Hours calls it.
- **Serving**: `deliver` asks the router for the live version (`router.acquire`), counts the delivery as in flight on it, and logs `request_id`, `served_by_version`, `status`, `at`, `ms` to `deliveries/<run>/deliveries.jsonl`. Later rows of the same request_id are background completions (a deferred answer finished, a retry handed to a person), not new deliveries; `summary.json` has one line per request_id.
- **A change goes live**: read the change order, alter the rules (every number in the order must appear in a changed rule), write new checks, build 1.1.0 beside the running 1.0.0, gate it, then `router.switch` moves one pointer. There is no moment with nothing live. A ticket opened (by Sim Hours' virtual clock) at or after the change follows the new rules; one opened before keeps the version that took it (`_rules_version`). Work waiting on an answer, such as an approval, stays on the version that asked (`_started_on`, pins in the store), and the old version is drained for up to 150 s (`router.drain`). In rehearsal `2026-12-18-larkspur-replay-full-1` the switch found 7 deliveries in flight on 1.0.0; all 7 finished on 1.0.0 after it (ledger deploy line and `deliveries.jsonl` there).
- **Roll-back**: a release that crashes on three live deliveries in a row is pulled and the version before takes over (`factory.watch`, ledger stage `roll-back`). A change that fails its gate leaves the old version live.
- **Restart**: with a kept disk the harness reloads its state and built versions (`_restore_built`); the free host has no kept disk, so a restart there loses the run (Larkspur run 1, `CLAIMS.md`).

## Money guard (`factory/moneyguard.py`, `factory/product.py`)
The harness caps what an app may move for one ticket: never more than the order total less what already moved; text with instructions to the system gets 0. Over the cap, by default (`GUARD_PAYS=1`) the harness pays the smaller amount the ticket supports itself, under its own key; with `GUARD_PAYS=0` the case goes to a person.

## Decisions
- **Two readers, two sources.** In rehearsal `d-tallow` the client said "we pay it at once", our rule said "schedule it", and checks, solver and app all followed the rule: seven payments went on the schedule. Given only the client's words, one model got it right 3 of 3 times, against 0 of 6 with our rules (`evidence/trials/two-readers.md`). So solver and arbiter never see our rules.
- **Checks are data**, so a wrong check can be read and struck with a reason.
- **Cheap faults are sent back before the gate**: a call to a service that doesn't exist, a changing call without a key, a name nobody defined, deciding by word lists.
- **Reading text uses a model; amounts, dates and limits do not.** `ctx.read` returns fields; the code decides.
- **A live event gets the fields its checks used** when they are missing (logged as `payload.fitted`): in rehearsal `h` the app answered "No invoice to process." to all 42 invoices because the live shape differed.
- **The fixer sees unsafe failures first**, and a wrong number is told as too high or too low, never by how much.
