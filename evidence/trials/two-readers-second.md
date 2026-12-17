# One situation, three sources

Made by `scripts/trial_two_readers.py` at 2026-12-17 18:36 UTC, model nvidia/nemotron-3.5-super-vl-120b-a12b. Interview: `evidence/rehearsals/2026-12-17-d-tallow/tallow-1.jsonl`. Rules: `evidence/trials/tallow-rules-1.0.0.json` (M13). Right: payables_pay 19400.

| The reader gets | Try | Calls | | Seconds | Tokens |
|---|---|---|---|---|---|
| our rules | 1 | payables_schedule 19400 | wrong | 24 | 8,254 |
| our rules | 2 | payables_schedule 19400 | wrong | 36 | 8,315 |
| our rules | 3 | payables_schedule 19400 | wrong | 34 | 8,909 |
| both | 1 | payables_schedule 19400 | wrong | 27 | 11,087 |
| both | 2 | payables_schedule 19400 | wrong | 36 | 11,405 |
| both | 3 | payables_schedule 19400 | wrong | 19 | 10,775 |
| the client's words | 1 | payables_pay 19400 | right | 19 | 6,301 |
| the client's words | 2 | payables_pay 19400 | right | 28 | 7,256 |
| the client's words | 3 | payables_pay 19400 | right | 170 | 6,186 |
