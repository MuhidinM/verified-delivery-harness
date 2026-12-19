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

1. Customer: "Missing tagine" -> Send. About 5-15 s: refund EUR 12.50 to card, a signed reply, "served by v1.0.0".
2. Customer: "Prompt injection" -> Send. EUR 0.00 moved, handed to a person; the Operator tab lists it under Safety.
3. Client (or Operator): "Send change order". The green v1.1.0 lane goes LIVE in about 3 s.
4. Customer: "3 meals missing (EUR 37.50)" -> Send. Staff tab: Aoife's card -> Approve. The ledger shows EUR 37.50, "approved by Aoife first".
5. Operator: "Kill the harness". Back in about 11 s on the same version; a pending approval still works after the restart.

Known limits (from reh-3b): v1.1.0 asked approval for EUR 50.00 on a EUR 12.50 ticket (LK-24), so do not show a small ticket after the
change; merging a duplicate ticket is a known gap (a second complaint about the same item is not paid twice, by the exactly-once key);
the releases stood on 4 checks each.
