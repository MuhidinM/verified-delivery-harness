# Routing changes, with reason and effect

Short names: the rehearsal folders in `evidence/rehearsals/` start with `2026-12-17-`; their stage times are in the product's ledger file there. One rehearsal is one sample, and clients differ, so read the effects as what we saw, not as averages. Middle values per role and model over all rehearsals: `evidence/routing.md`.

| Commit | Change | Reason | Effect |
|---|---|---|---|
| `feaa561` | analyst: Qwen4 second, Super third | Super finished one answer of seven and took 260 s for it | Little: writing the rules took 611 s before (`b-pedalworks`), then 1,121 s and 491 s (`c-brightwater-no-release`, `d-tallow`). The later change in `4b639d5` is what helped |
| `1980efc`, `7ece2f5` | solver: MiniMax last, Qwen4 first | none of MiniMax's 57 answers came in time; Qwen4 took 10 s where Super took 31 s | When Qwen4 answers, solving is quick; on Thursday evening it refused nearly every call and Super did the work |
| `7ece2f5` | examiner: Super before Ultra | 126 s a batch against 228 s | 23 accepted checks in `e-brightwater-computer-slept` in the same 1,080 s that gave 10 in `c-brightwater-no-release` (which also lost its connection for a while) |
| `7ece2f5` | arbiter: Ultra before MiniMax | MiniMax needed 94 to 117 s, and the arbiter must be neither of the two it judges | 18 s for Ultra where it answers, 94 s for MiniMax (`evidence/routing.md`) |
| `7ece2f5`, `b1e195b` | builder: several drafts at once, each by one model alone, the checks pick the best | one slow answer held up the whole build, and in `c-brightwater-no-release` no app was finished at all | `g-brightwater`: a first version after 66 s although Qwen4 and Ultra refused; 1 of 32 checks failed on it; in the six earlier builds that reached the gate 8, 6, 1, 7, 7 and 5 failed |
| `4b639d5` | backup models write the rules without long thinking; the rules are compared with the answers a few at a time | the second look took four to six minutes, and a busy first model meant a second one thinking for minutes | Writing the rules: 83 s in `g-brightwater`, against 491 to 1,121 s in the seven rehearsals before |
| `1dddd8a` | reading a change order: no long thinking, then a second model checks it sentence by sentence | 110 to 321 s in earlier rehearsals, while customers wait | 50 s in `g-brightwater`; 41 and 61 s in `evidence/trials/reading-a-change-order.txt` |
| `1dddd8a` | solver and arbiter get the client's words, not our rules | a reader who sees our rule repeats its mistake | 3 of 3 right against 0 of 6 on one hard case, `evidence/trials/two-readers.md` |
