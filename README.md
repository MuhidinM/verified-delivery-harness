# The Verified Delivery Harness

Give it a client's request and the people to ask. It interviews them, writes the rules down, has models write the app, checks the app with tests the writers never see, puts it live, and ships the client's change while customers are being served. Sim Hours plays the client.

```
client's request -> interview -> rules ("mold") -> several drafts of the app -> hidden checks -> release -> live traffic -> change order -> new version beside the old one
```

How it works and why: [DESIGN.md](DESIGN.md). What it has done so far, with figures: `RESULTS.md`. What is claimed and what is known to be weak: `CLAIMS.md`.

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
| `PRODUCT_GIT_REMOTE`, `PRODUCT_REPO_URL` | where product repos are pushed, and how they are named in a release. Set both or neither |
| `BUILD_MINUTES`, `CHANGE_MINUTES`, `SHIFT_MINUTES` | time limits for a build and a change, and what is kept free for the shift |
| `SIMHOURS_MODEL_*`, `SIMHOURS_BUDGET_USD`, `SIMHOURS_GIT_REMOTE`, `SIMHOURS_WORKDIR` | set by the Sim Hours sandbox. They win over the ones above |

Secrets belong in the host's settings, never in the repo. `GET /health` says whether the server is up.

## Try it

```
python -m pytest                        # the harness's own tests, no model needed
python -m tests.e2e_drive               # Halden Trail from order to change, against a made-up world
python -m rehearsal.play tallow out     # a whole run for a made-up client with real models: 1 to 2 hours
```

`rehearsal/` holds three made-up clients with people to interview, services, a shift and a change order. The harness never sees their rules; a score compares what it did with what should have happened. They are practice, not evidence about a real client.

## What is where

| Folder | What |
|---|---|
| `harness/` | front door, orders, router, store; `harness/factory/` is the part that builds apps |
| `products/halden_trail/` | the interim's refund desk. Its rules were written by hand before the run, not by the factory |
| `runs/` | records of the two submitted Halden Trail runs |
| `evidence/` | records of rehearsals, the contract check, measurements behind the routing |
| `scripts/` | turn records into the tables of RESULTS.md and the routing figures |

A product's checks are kept in `checks/` under the data folder. The models that write the app get a prompt and no file access, so they can't read them.

## Models

All on NVIDIA build's free tier, through its OpenAI-compatible API: Nemotron 3 Ultra, Nemotron 3.5 Super, Qwen4 35B, MiniMax M3.1 Flash, Inkling 2 Mini. The coding harness is this repo's own: `harness/factory/builder.py` asks for a file or for edits, checks them and applies them. Which model does what, and why: the table in [DESIGN.md](DESIGN.md).

## What is not ours

FastAPI, Uvicorn, HTTPX, Pydantic and pytest are used as libraries. The contract and the Halden Trail brief are Sim Hours' and 10 Academy's. No code was copied from other repos. The harness was written with Claude Code; commits say so.
