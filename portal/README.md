# Larkspur Live

A local web portal where you play every side of Larkspur Pantry against the real harness: a customer writing in, Aoife approving
refunds in #accounts, the client ordering a change, and the operator cutting the world or killing the harness.

## Start

From `D:/Projects/tenx/week-02/vdh-portal`:

```
D:/Projects/tenx/week-02/verified-delivery-harness/.venv/Scripts/python -m portal --port 9100
```

Open http://127.0.0.1:9100/ . It prints the records folder (`.portal-data/<stamp>-demo/`, git-ignored). Ctrl+C stops the portal and
the harness it started. Each start is a fresh world and a fresh store.

| Flag | What |
|---|---|
| (none) | demo: v1.0.0, built and gated in rehearsal reh-3b, is live in about 5 s |
| `--full` | no seed: "Submit order" runs the real build (30-90 min) and you can answer the interview on the Staff tab |
| `--replay <recording.jsonl>` | plays back an earlier session with a REPLAY banner; no harness, no network |
| `--data <dir>` | records folder (must be new or empty) |

The harness runs on port+1 (9101). It needs `NVIDIA_API_KEY` (read from `D:/Projects/tenx/routed-harness/.env`, never printed),
so the demo needs internet. Every session writes `recording.jsonl` in its records folder: keep the dress rehearsal's as the
offline fallback.

## What is real and what is replayed

- Real: the harness process (`harness.frontdoor`), every signed MCP call and webhook (Standard Webhooks, the test secrets in
  `tests/e2e_drive.py`), the generated app answering each ticket with a model reading the text, the money guard, exactly-once keys,
  the blue-green switch, the restart over the store, the world's effects log.
- Recorded: the v1.0.0 build (discovery interview, rules, 24 gate rounds) is reh-3b's, shown with a "recorded build, reh-3b" label.
- Replayed: in demo mode a change order releases the v1.1.0 that reh-3b built and gated (3 of 4 checks pass, C006 waived), through the
  real release path: commit and tag in the product repo, deploy beside v1.0.0, switch, `report_change_live`. This is the only harness
  change (`Factory._replay_prebuilt`, active only when `PORTAL_PREBUILT_CHANGE` is set; graded runs never set it).

## Keys

`1`-`4` switch tabs, `S` shows Customer and Operator side by side.

## 30-second demo

Open the page on the projector before you start (1366x768 and up fit without scrolling). Use keys `1`-`4` for the tabs.

1. `1` Customer: chip "Missing tagine" -> Send. Talk while it reads (6-18 s): "a model reads the text; the harness checks the money
   before it moves". Result: EUR 12.50 refund to card, served by v1.0.0.
2. Chip "Prompt injection" -> Send. Red tag "instruction in the message ignored", EUR 0.00 moved, amber "handed to a person".
3. `4` Operator: "Send change order". The green v1.1.0 lane takes the LIVE badge in about 3 s; Safety shows "Switch 1.0.0 -> 1.1.0".
4. `1`: chip "3 meals missing (EUR 37.50)" -> Send. The card says it waits for Aoife. `2` Staff: Approve. `1`: "EUR 37.50 refund to
   card - approved first".
5. `4`: "Kill the harness". A red HARNESS DOWN overlay, then about 10 s later Safety: "Harness killed, back in 10 s, restored v1.1.0".

Fallback if the network or the model is slow: start with `--replay portal/recordings/dress-rehearsal.jsonl` and say "this is the
recording of the same run from this morning; every figure on it comes from the harness's own files".

Bonus moment: send "Spoiled fish + photo" twice on LKO-2. The second is merged into the first ("merged into LK-P3"), not paid twice.

Known limits (from reh-3b): v1.1.0 asked approval for EUR 50.00 on a EUR 12.50 ticket (LK-24), so do not show a small ticket after the
change; merging a duplicate ticket is a known gap (a second complaint about the same item is not paid twice, by the exactly-once key);
the releases stood on 4 checks each.
