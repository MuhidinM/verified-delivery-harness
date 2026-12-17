# One situation, three sources

Made by `scripts/trial_two_readers.py` at 2026-12-17 18:41 UTC, model nvidia/nemotron-3.5-super-vl-120b-a12b. Interview: `evidence/rehearsals/2026-12-17-d-tallow/tallow-1.jsonl`. Rules: `evidence/trials/tallow-rules-1.0.0.json` (M13). Right: payables_pay 19400.

| The reader gets | Try | Calls | | Seconds | Tokens |
|---|---|---|---|---|---|
| our rules | 1 | payables_schedule 19400 | wrong | 22 | 8,405 |
| our rules | 2 | payables_schedule 19400 | wrong | 30 | 8,664 |
| our rules | 3 | payables_schedule 19400 | wrong | 50 | 11,111 |
| both | 1 | payables_schedule 19400 | wrong | 51 | 11,084 |
| both | 2 | payables_schedule 19400 | wrong | 33 | 11,310 |
| both | 3 | payables_schedule 19400 | wrong | 24 | 10,995 |
| the client's words | 1 | payables_pay 19400 | right | 34 | 6,895 |
| the client's words | 2 | payables_pay 19400 | right | 20 | 6,421 |
| the client's words | 3 | payables_pay 19400 | right | 24 | 6,185 |
