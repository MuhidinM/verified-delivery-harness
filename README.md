# The Verified Delivery Harness

Give it a client's request and the people to ask. It interviews them, writes the rules down, has models write the app, checks the app with tests the writers never see, puts it live, and ships the client's change while customers are being served. Sim Hours plays the client.

```
client's request -> interview -> rules ("mold") -> several drafts of the app -> hidden checks -> release -> live traffic -> change order -> new version beside the old one
```

How it works and why: [DESIGN.md](DESIGN.md). What it has done so far, with figures: [RESULTS.md](RESULTS.md). Every release: [RELEASES.md](RELEASES.md). What is claimed and what is known to be weak: [CLAIMS.md](CLAIMS.md).

**Graded Sim Hours runs in this repo:** Halden Trail run 1 (composite 50) and run 2 (composite 98, the submitted interim run); Larkspur Pantry run 1 (composite 50), run 2 (no stored grade), run 3 (composite 9), run 4 (composite 63 from Sim Hours `endpoint_runs`; its debrief is not yet fetched), run 5 (composite 98, tier high, `runs/larkspur-5/debrief/debrief.json`) and run 6 (composite 98, tier high, `runs/larkspur-6/debrief/debrief.json`); runs 2 and 3 released nothing, run 4 released only the safe floor, a hand-over desk with no model, after its build failed on model errors, and **runs 5 and 6 released a desk written by a person with an AI coding assistant, not by the harness's models** (`CLAIMS.md` gap 32). Run 6 is the first where the harness's machine account `muhidin-harness-bot` created the product repo and its issues (`ledger/larkspur-pantry.jsonl` lines 88-89, gap 33); a Windows Update reboot stopped it for 358 s during the interview (gap 36). All eight are imported with `scripts/import_run.py`.

**Submitted final Larkspur run: run 6** (`01a29083-26d5-7125-b506-bb0a2b54cfad`, composite 98; `is_final` true in `evidence/larkspur-final-run.json`), chosen for the machine-account repo and issues; run 5 has the same composite 98 (`runs/imports/larkspur-5/endpoint_runs.json`). The user submitted it. Everything under `evidence/rehearsals/` is practice on this PC, never a graded result.

## Start it

Needs Python 3.12 or newer and git.

```
pip install -r requirements.txt
uvicorn harness.frontdoor:app --port 7860
```

or `docker build -t harness . && docker run -p 7860:7860 -e SIMHOURS_SECRET -e NVIDIA_API_KEY harness`.

| Setting | What for |
|---|---|
| `SIMHOURS_SECRET` | the registration secret: every call to `/mcp` and `/hooks` must be signed with it |
| `NVIDIA_API_KEY` | the models (free tier of NVIDIA build). Not needed for Halden Trail, which uses none |
| `MODEL_BASE_URL`, `MODEL_<ROLE>` | another OpenAI-compatible service, or another route for one role, e.g. `MODEL_BUILDER="a,b"` |
| `HARNESS_GITHUB_TOKEN` (or `GH_TOKEN`), `HARNESS_GITHUB_OWNER`, `HARNESS_GITHUB_ORG=1` | the harness's own GitHub identity: it creates each product repository and its issues with this token (`harness/factory/github.py`). Without it the product repo stays a local git folder |
| `PRODUCT_REPO_SUFFIX` | appended to the product repo name, e.g. `-h`, so the harness creates a fresh repo instead of finding one made by hand |
| `PRODUCT_GIT_REMOTE`, `PRODUCT_REPO_URL` | older way: push to a remote that already exists. Set both or neither |
| `GATE_MONEY_RUNS` (3), `GUARD_PAYS` (1) | how often a money-moving check runs; whether the money guard pays the smaller allowed amount itself (0 = hand to a person) |
| `BUILD_MINUTES`, `CHANGE_MINUTES`, `SHIFT_MINUTES` | time limits for a build and a change, and what is kept free for the shift |
| `SIMHOURS_MODEL_*`, `SIMHOURS_BUDGET_USD`, `SIMHOURS_GIT_REMOTE`, `SIMHOURS_WORKDIR` | set by the Sim Hours sandbox. They win over the ones above |

Secrets belong in the host's settings, never in the repo. `GET /health` says whether the server is up.

## Try it

```
python -m pytest                        # the harness's own tests, no model needed
python -m tests.e2e_drive               # Halden Trail from order to change, against a made-up world
python -m rehearsal.play tallow out     # a whole run for a made-up client with real models: 1 to 2 hours
```

`rehearsal/` holds four made-up clients with people to interview, services, a shift and a change order. The harness never sees their rules; a score compares what it did with what should have happened. They are practice, not evidence about a real client.

## What is where

| Path | What |
|---|---|
| `harness/` | front door (`frontdoor.py`), orders, router, store; `harness/factory/` builds apps for new clients |
| `harness/factory/github.py`, `home.py` | create the product repo and its issues on GitHub under the harness's token; commit and tag each version as `verified-delivery-harness[bot]` |
| `products/halden_trail/` | the interim's refund desk, written by hand; its mold `mold.md` cites the logged answers |
| `ledger/` | every recorded stage of every graded run (Larkspur run 1 only up to the 14:36 UTC snapshot, CLAIMS gap 20), per product, each line tagged `run_label`, `kind` (graded) and `run_id`; `model-calls.jsonl` has every model call |
| `conversations/` | the question-and-answer logs, `<run>-<order>.jsonl`; index in `conversations/README.md` |
| `molds/` | each product's mold per run, with its rule-to-check coverage |
| `deliveries/<run_id>/` | every delivery served in each graded run, plus `summary.json` (one line per request_id) |
| `runs/` | the raw records of each graded run as fetched (`run1`, `run2` = Halden Trail; `larkspur-1` to `larkspur-6`; larkspur-2 and -3 are partial, CLAIMS gap 25; larkspur-4 has no debrief, gap 29), and `runs/imports/` the import checks |
| `evidence/` | rehearsals (practice), trials, routing measurements |
| `scripts/` | `import_run.py` (records into ledger/, conversations/, deliveries/, molds/, RELEASES.md), `collect.py` (writes RESULTS.md), `figures.py`, `results.py`, `routing.py`, `coverage_map.py` |
| `tests/` | the harness's own tests (`python -m pytest`) |

**Product repositories:** `MuhidinM/larkspur-pantry` (made by hand on 2026-12-18 after Larkspur run 1, which pushed to no GitHub repo; runs 2 and 3 pushed to it; private, see `CLAIMS.md` gaps 1 and 22). From `c4f9241` the harness can create `<owner>/<product><PRODUCT_REPO_SUFFIX>` and its issues itself, given `HARNESS_GITHUB_TOKEN`. Larkspur runs 1-4 had none, so their issues are markdown files in the product repo (CLAIMS gap 1). Run 5 used the user's token and the existing `MuhidinM/larkspur-pantry`; from run 6 `scripts/serve_pc.sh` sets the machine account's token, and run 6 created `muhidin-harness-bot/larkspur-pantry` (private during the run, public since about 02:55 UTC on 2026-12-20, CLAIMS gaps 33 and 42). Halden Trail has no product repo: its releases point at commits of this repository.

**Checks** are kept in a separate git repository per product, `$DATA/checks/<product>/`, outside the builders' reach (DESIGN.md, "Where the checks live"). Graded copies are in `runs/<run>/.../checks/`.

## Registered coding harnesses and models

| Harness | Entry | Stages | Models (route order, `harness/factory/llm.py:18-31`) |
|---|---|---|---|
| this repo's factory builder | `harness/factory/builder.py` | build, fix | builder: Qwen4 35B (with and without thinking), Nemotron 3.5 Super, Nemotron 3 Ultra; fixer: Qwen4, Super, Ultra, MiniMax M3.1 Flash |
| this repo's discovery | `harness/factory/discovery.py` | discover, mold, read-change | questioner: Super, Qwen4, Ultra; analyst: Ultra, Qwen4, Super |
| this repo's examiner | `harness/factory/examiner.py` | write-checks | examiner: Super, Ultra, MiniMax; solver: Qwen4, Super, MiniMax; arbiter: Ultra, MiniMax, Super |
| live reader | `harness/factory/targets.py` (`ctx.read`) | live deliveries | reader: Qwen4, Inkling 2 Mini, Super |
| Halden Trail desk | `products/halden_trail/` | all | none (no model) |
| Larkspur desk (hand-written) | `harness/factory/desks/larkspur_pantry.py`, released when `HARNESS_DESK` names it (`factory.py:400`) | build and change order in Larkspur runs 5 and 6 | none at run time; written before the runs by a person with Claude Code (CLAIMS gaps 32, 41) |

All models are on NVIDIA build's free tier through its OpenAI-compatible API; `MODEL_<ROLE>` overrides a route. External coding harnesses (Week 1's pi plugin, Claude Code) are **not registered** as stage runners: no stage calls them. Claude Code wrote the Larkspur desk before runs 5 and 6, outside the harness and outside any ledger.

## Reused and credited

| What | From | How it is used |
|---|---|---|
| Routing ideas: a fallback chain per role, cost counted at list prices set high on purpose | Week 1 `routed-harness` (our own TypeScript pi plugin, `routing-policy.json`) | the idea only; no code was ported. `harness/factory/llm.py` is new Python |
| The NVIDIA key file of Week 1 | `routed-harness/.env` | read by `scripts/serve_pc.sh` and `rehearsal/larkspur/play.py` (`LARKSPUR_KEY_FILE`) on this PC only; the key is never printed or committed |
| FastAPI, Uvicorn, HTTPX, Pydantic, pytest | PyPI (`requirements.txt`) | libraries |
| Factory contract, Halden Trail brief, Larkspur scenario | Sim Hours / 10 Academy | the contract we implement; the brief's policy page is the source of the Halden mold |

**Our own parts:** everything in `harness/`, `products/`, `rehearsal/`, `scripts/` and `tests/`, written for this project with Claude Code (commits say so). No code was copied from other repositories.
