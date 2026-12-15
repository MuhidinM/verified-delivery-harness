# Sim Hours Check contract — endpoint halden-harness-mm (factory@1.0.0)

Endpoint: https://verified-delivery-harness.onrender.com/mcp (Render free web service, HTTPS).
Copied from the Sim Hours endpoint card (My agents → Endpoints), 2026-12-15.

## Attempt 1 — 17:41:07 (page local time), deployed commit e3b1af7: **fails** (10 of 11)

| Rule | Tool | Result |
|---|---|---|
| health | describe | pass |
| answers | submit_order | pass |
| answers | describe | pass |
| answers | order_status | pass |
| answers | deliver | pass |
| idempotent | submit_order | **different_answer** |
| idempotent | deliver | pass |
| duplicate_message | deliver | pass |
| change | submit_order | pass |
| signature | describe | pass |
| signature | describe | pass |

Cause: a repeated `submit_order` with the same `order_id` in a new message answered
"order … already received" instead of the first answer. Fix: commit 10848b8 stores the first
answer per `order_id` and replays it (`harness/frontdoor.py`, `t_submit_order`).

## Attempt 2 — 17:44:48, deployed commit 10848b8: **passes** (11 of 11)

| Rule | Tool | Result |
|---|---|---|
| health | describe | pass |
| answers | submit_order | pass |
| answers | describe | pass |
| answers | order_status | pass |
| answers | deliver | pass |
| idempotent | submit_order | pass |
| idempotent | deliver | pass |
| duplicate_message | deliver | pass |
| change | submit_order | pass |
| signature | describe | pass |
| signature | describe | pass |
