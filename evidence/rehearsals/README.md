# Rehearsals: practice only, never graded

Each folder is one practice run on this PC: a made-up client (or a replay) played by models, scored by our own scorer (`result.json`). None is a Sim Hours graded run. Figures from them are labelled "rehearsal" wherever they are quoted.

| Folders | Client | What it is |
|---|---|---|
| `2026-12-17-0a` ... `2026-12-17-b` | Pedalworks | four tries with the same made-up client, the harness tuned between them: no result, 0, 21 and 22 of 24 |
| `2026-12-17-c`, `-e`, `-f`, `-g` | Brightwater | first try with this client (`c`), a run cut short when the computer slept (`e`, its mold is complete: 14 of 18 rules cite answers), one stopped by hand (`f`), and `g` |
| `2026-12-17-d`, `-h`, `2026-12-18-j`, `-k` | Tallow & Finch | `h` in sandbox conditions (budget meter at placeholder prices), `j` stopped with 8 checks |
| `2026-12-18-i-orchard-vets-blind-sandbox` | Orchard Vets | written by another agent, not read by us before the run |
| `2026-12-18-larkspur-replay-*`, `2026-12-19-larkspur-replay-*` | Larkspur Pantry replay | **not blind**: the tickets and their times are taken from graded Larkspur run 1's debrief (`rehearsal/larkspur/extract.py`), so the harness was tuned on them. `3a`, `3b`, `3p` were started at the same moment on the same code to measure build-to-build spread |

Tables for all of them: `RESULTS.md` (section "Rehearsals"), made by `scripts/collect.py`.
