# How each model did in each role (rehearsals)

Written by `scripts/collect.py`: `python scripts/routing.py` over these 13 files:

- `evidence/rehearsals/2026-12-17-0a-pedalworks-stopped/model-calls.jsonl`
- `evidence/rehearsals/2026-12-17-0b-pedalworks-no-release/model-calls.jsonl`
- `evidence/rehearsals/2026-12-17-a-pedalworks/model-calls.jsonl`
- `evidence/rehearsals/2026-12-17-b-pedalworks/model-calls.jsonl`
- `evidence/rehearsals/2026-12-17-c-brightwater-no-release/model-calls.jsonl`
- `evidence/rehearsals/2026-12-17-d-tallow/model-calls.jsonl`
- `evidence/rehearsals/2026-12-17-e-brightwater-computer-slept/model-calls.jsonl`
- `evidence/rehearsals/2026-12-17-f-brightwater-stopped-by-hand/model-calls.jsonl`
- `evidence/rehearsals/2026-12-17-g-brightwater/model-calls.jsonl`
- `evidence/rehearsals/2026-12-17-h-tallow-sandbox-pc-slept/model-calls.jsonl`
- `evidence/rehearsals/2026-12-18-i-orchard-vets-blind-sandbox/model-calls.jsonl`
- `evidence/rehearsals/2026-12-18-j-tallow-stopped-8-checks/model-calls.jsonl`
- `evidence/rehearsals/2026-12-18-k-tallow/model-calls.jsonl`

| Role | Model | Thinks | Calls | Good | Failed | Cancelled | Middle seconds | Middle tokens out |
|---|---|---|---|---|---|---|---|---|
| analyst | nemotron-3-ultra-550b-a55b | yes | 103 | 79 | 18 | 6 | 16 | 622 |
| analyst | qwen4-35b-a3b | yes | 21 | 6 | 14 | 1 | 118 | 10,215 |
| analyst | nemotron-3-ultra-550b-a55b | not logged | 20 | 20 | 0 | 0 | 14 | 548 |
| analyst | nemotron-3.5-super-vl-120b-a12b | yes | 19 | 11 | 2 | 6 | 37 | 2,749 |
| analyst | qwen4-35b-a3b | no | 10 | 0 | 10 | 0 | - | - |
| analyst | nemotron-3.5-super-vl-120b-a12b | no | 9 | 8 | 0 | 1 | 37 | 3,150 |
| analyst | nemotron-3-ultra-550b-a55b | no | 6 | 5 | 0 | 1 | 19 | 2,101 |
| analyst | nemotron-3.5-super-vl-120b-a12b | not logged | 2 | 0 | 2 | 0 | - | - |
| arbiter | nemotron-3-ultra-550b-a55b | yes | 164 | 80 | 29 | 55 | 27 | 1,565 |
| arbiter | minimax-m3.1-flash | yes | 123 | 19 | 22 | 82 | 24 | 655 |
| arbiter | nemotron-3.5-super-vl-120b-a12b | yes | 87 | 32 | 6 | 49 | 24 | 1,969 |
| arbiter | minimax-m3.1-flash | not logged | 28 | 18 | 10 | 0 | 117 | 1,384 |
| arbiter | nemotron-3.5-super-vl-120b-a12b | not logged | 16 | 8 | 8 | 0 | 32 | 2,865 |
| arbiter | nemotron-3-ultra-550b-a55b | not logged | 4 | 0 | 4 | 0 | - | - |
| arbiter | nemotron-3-ultra-550b-a55b | no | 2 | 2 | 0 | 0 | 16 | 936 |
| arbiter | nemotron-3.5-super-vl-120b-a12b | no | 2 | 2 | 0 | 0 | 13 | 1,392 |
| arbiter | none | yes | 1 | 0 | 1 | 0 | - | - |
| arbiter | minimax-m3.1-flash | no | 1 | 1 | 0 | 0 | 64 | 1,453 |
| builder | qwen4-35b-a3b | yes | 21 | 3 | 18 | 0 | 281 | 25,948 |
| builder | nemotron-3.5-super-vl-120b-a12b | no | 13 | 13 | 0 | 0 | 54 | 4,636 |
| builder | nemotron-3.5-super-vl-120b-a12b | yes | 10 | 0 | 6 | 4 | - | - |
| builder | qwen4-35b-a3b | no | 7 | 2 | 5 | 0 | 53 | 4,696 |
| builder | qwen4-35b-a3b | not logged | 5 | 2 | 3 | 0 | 269 | 27,054 |
| builder | minimax-m3.1-flash | yes | 5 | 0 | 3 | 2 | - | - |
| builder | nemotron-3-ultra-550b-a55b | no | 5 | 3 | 2 | 0 | 107 | 6,561 |
| builder | nemotron-3.5-super-vl-120b-a12b | not logged | 4 | 0 | 4 | 0 | - | - |
| builder | minimax-m3.1-flash | not logged | 4 | 0 | 4 | 0 | - | - |
| builder | nemotron-3-ultra-550b-a55b | yes | 3 | 2 | 1 | 0 | 261 | 12,078 |
| examiner | nemotron-3.5-super-vl-120b-a12b | yes | 174 | 92 | 19 | 63 | 175 | 14,250 |
| examiner | nemotron-3-ultra-550b-a55b | yes | 138 | 37 | 34 | 67 | 226 | 8,905 |
| examiner | nemotron-3.5-super-vl-120b-a12b | no | 100 | 79 | 4 | 17 | 3 | 94 |
| examiner | minimax-m3.1-flash | yes | 94 | 6 | 19 | 69 | 378 | 9,924 |
| examiner | minimax-m3.1-flash | no | 20 | 10 | 2 | 8 | 51 | 1,947 |
| examiner | nemotron-3-ultra-550b-a55b | no | 15 | 2 | 3 | 10 | 53 | 5,375 |
| examiner | nemotron-3-ultra-550b-a55b | not logged | 12 | 11 | 1 | 0 | 212 | 10,074 |
| examiner | nemotron-3.5-super-vl-120b-a12b | not logged | 10 | 0 | 10 | 0 | - | - |
| examiner | minimax-m3.1-flash | not logged | 5 | 0 | 5 | 0 | - | - |
| fixer | qwen4-35b-a3b | no | 84 | 46 | 37 | 1 | 10 | 702 |
| fixer | nemotron-3-ultra-550b-a55b | no | 40 | 30 | 9 | 1 | 19 | 1,446 |
| fixer | qwen4-35b-a3b | yes | 28 | 4 | 24 | 0 | 19 | 2,111 |
| fixer | nemotron-3.5-super-vl-120b-a12b | no | 24 | 6 | 12 | 6 | 21 | 1,818 |
| fixer | minimax-m3.1-flash | no | 16 | 6 | 9 | 1 | 28 | 1,124 |
| fixer | nemotron-3.5-super-vl-120b-a12b | yes | 13 | 5 | 6 | 2 | 174 | 12,182 |
| fixer | nemotron-3-ultra-550b-a55b | yes | 12 | 5 | 5 | 2 | 25 | 2,458 |
| fixer | minimax-m3.1-flash | yes | 6 | 0 | 6 | 0 | - | - |
| questioner | nemotron-3.5-super-vl-120b-a12b | yes | 40 | 27 | 1 | 12 | 111 | 8,490 |
| questioner | qwen4-35b-a3b | yes | 26 | 4 | 16 | 6 | 70 | 5,358 |
| questioner | nemotron-3-ultra-550b-a55b | yes | 21 | 9 | 1 | 11 | 45 | 3,099 |
| questioner | nemotron-3.5-super-vl-120b-a12b | not logged | 9 | 9 | 0 | 0 | 96 | 7,769 |
| questioner | qwen4-35b-a3b | no | 5 | 3 | 2 | 0 | 9 | 667 |
| questioner | qwen4-35b-a3b | not logged | 2 | 0 | 2 | 0 | - | - |
| questioner | nemotron-3.5-super-vl-120b-a12b | no | 2 | 2 | 0 | 0 | 6 | 246 |
| reader | qwen4-35b-a3b | yes | 555 | 184 | 362 | 9 | 2 | 108 |
| reader | inkling-2-mini | yes | 373 | 309 | 43 | 21 | 2 | 225 |
| reader | nemotron-3.5-super-vl-120b-a12b | yes | 71 | 56 | 0 | 15 | 4 | 255 |
| reader | qwen4-35b-a3b | not logged | 60 | 46 | 14 | 0 | 2 | 112 |
| reader | inkling-2-mini | not logged | 14 | 14 | 0 | 0 | 4 | 294 |
| reader | nemotron-3.5-super-vl-120b-a12b | not logged | 4 | 0 | 4 | 0 | - | - |
| solver | nemotron-3.5-super-vl-120b-a12b | yes | 305 | 199 | 16 | 90 | 32 | 2,496 |
| solver | qwen4-35b-a3b | yes | 294 | 42 | 169 | 83 | 11 | 930 |
| solver | minimax-m3.1-flash | yes | 177 | 5 | 19 | 153 | 55 | 1,711 |
| solver | qwen4-35b-a3b | no | 31 | 5 | 26 | 0 | 12 | 1,223 |
| solver | nemotron-3.5-super-vl-120b-a12b | not logged | 30 | 28 | 2 | 0 | 28 | 2,196 |
| solver | nemotron-3.5-super-vl-120b-a12b | no | 28 | 28 | 0 | 0 | 8 | 774 |
| solver | minimax-m3.1-flash | not logged | 23 | 0 | 23 | 0 | - | - |
| solver | qwen4-35b-a3b | not logged | 5 | 1 | 4 | 0 | 89 | 9,602 |
