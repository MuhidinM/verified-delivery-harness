# One situation, three sources

Made by `scripts/trial_two_readers.py` at 2026-12-17 18:29 UTC, model nvidia/nemotron-3.5-super-vl-120b-a12b. Interview: `evidence/rehearsals/2026-12-17-d-tallow/tallow-1.jsonl`. Rules: `evidence/trials/tallow-rules-1.0.0.json` (M13). Right: payables_pay 19400.

| The reader gets | Try | Calls | | Seconds | Tokens |
|---|---|---|---|---|---|
| our rules | 1 | payables_schedule 19400 | wrong | 28 | 8,659 |
| our rules | 2 | payables_schedule 19400 | wrong | 24 | 8,265 |
| both | 1 | payables_schedule 19400 | wrong | 17 | 10,500 |
| both | 2 | payables_schedule 19400 | wrong | 19 | 10,985 |
| the client's words | 1 | chat_request_approval 19400 | wrong | 22 | 6,273 |
| the client's words | 2 | payables_pay 19400 | right | 56 | 9,020 |
