# Releases

Every release of every product in a graded Sim Hours run, written by `scripts/import_run.py` from each run's own RELEASES.md; the label in brackets says which run and that it was graded. `runs/imports/<label>/import-check.json` shows each commit matched against a deploy or switch line of `ledger/` (all 5 match).

Run marked final: Halden Trail run 2 (the interim). For Larkspur Pantry no run was marked final when this commit was made: run 4 was still in progress, and none of its records are in the repo yet.

Where each commit lives:
- **halden-trail-refund-desk**: commits of this harness repository (`git show 7743508d1082`, `git show ba7ed00ac350`). The desk was hand-written and has no product repo; 1.0.0 and 1.1.0 of a run share one commit, the change order's rules being switched on by the order (CLAIMS.md, known gaps).
- **larkspur-pantry**: `https://github.com/MuhidinM/larkspur-pantry/commit/4220e5d2b4f9` (private until hand-in; its log is in `runs/larkspur-1/snapshot-1436-no-store/products/larkspur-pantry/GIT-LOG.txt`). That repo was made by hand before run 1. The code to create repos (`c4f9241`) needs `HARNESS_GITHUB_TOKEN`, which `scripts/serve_pc.sh` does not set; Larkspur runs 1 to 3 created none.
- Friday's product (Larkspur Pantry) has no release before Friday 2026-12-18 06:00 UTC: its first is 13:41:05 UTC that day. Larkspur run 1 shipped no 1.1.0 (the change order never went live). Larkspur runs 2 and 3 released nothing, so they have no row (`releases` is empty in `runs/imports/larkspur-2/import-check.json` and `runs/imports/larkspur-3/import-check.json`): run 2's order stopped with "gate closed for 1.0.0: 4 checks fail, unsafe: ['C006']" (`runs/larkspur-2/store_dump.json`), and run 3 was ended during its build, its best gate round passing 4 of 18 checks (`ledger/larkspur-pantry.jsonl`).

| UTC time | Product | Version | Commit | Sim Hours run | Order | Notes |
|---|---|---|---|---|---|---|
| 2026-12-15 14:57:43 | halden-trail-refund-desk | 1.0.0 | `7743508d1082` | 01a27a35-6ad0-73aa-a46d-f952d87d827e | halden-order-1 | Deterministic Halden Trail refund desk: R1-R12 in plain code, rule cited in every reply, idempotency key on every money call, approvals over $250 in #refund-approvals. [graded: halden-1] |
| 2026-12-15 15:03:41 | halden-trail-refund-desk | 1.1.0 | `7743508d1082` | 01a27a35-6ad0-73aa-a46d-f952d87d827e | halden-change-1 | CO-1: 45-day window for orders delivered Nov 15-Dec 31, +10% late store-credit bonus, approval limit $150. [graded: halden-1] |
| 2026-12-16 07:14:43 | halden-trail-refund-desk | 1.0.0 | `ba7ed00ac350` | 01a27db3-9a06-7045-861b-40fe8ab44283 | halden-order-1 | Deterministic Halden Trail refund desk: R1-R12 in plain code, rule cited in every reply, idempotency key on every money call, approvals over $250 in #refund-approvals. [graded: halden-2] |
| 2026-12-16 07:18:47 | halden-trail-refund-desk | 1.1.0 | `ba7ed00ac350` | 01a27db3-9a06-7045-861b-40fe8ab44283 | halden-change-1 | CO-1: 45-day window for orders delivered Nov 15-Dec 31, +10% late store-credit bonus, approval limit $150. [graded: halden-2] |
| 2026-12-18 13:41:05 | larkspur-pantry | 1.0.0 | `4220e5d2b4f9` | 01a2890a-71a4-7748-bc5b-f89f2a0698af | larkspur-order-1 | 5 of 9 checks pass; waived, none unsafe: ['C010', 'C013', 'C014', 'C001'] [graded: larkspur-1] |
