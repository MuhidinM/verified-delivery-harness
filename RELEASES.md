# Releases

Every release of every product in a graded Sim Hours run, written by `scripts/import_run.py` from each run's own RELEASES.md; the label in brackets says which run and that it was graded. `runs/imports/<label>/import-check.json` shows each commit matched against a deploy or switch line of `ledger/` (all 5 match).

Where each commit lives:
- **halden-trail-refund-desk**: commits of this harness repository (`git show 7743508d1082`, `git show ba7ed00ac350`). The desk was hand-written and has no product repo; 1.0.0 and 1.1.0 of a run share one commit, the change order's rules being switched on by the order (CLAIMS.md, known gaps).
- **larkspur-pantry**: `https://github.com/MuhidinM/larkspur-pantry/commit/4220e5d2b4f9` (private until hand-in; its log is in `runs/larkspur-1/snapshot-1436-no-store/products/larkspur-pantry/GIT-LOG.txt`). That repo was made by hand; from `c4f9241` the harness creates the repo itself.
- Friday's product (Larkspur Pantry) has no release before Friday 2026-12-18 06:00 UTC: its first is 13:41:05 UTC that day. Larkspur run 1 shipped no 1.1.0 (the change order never went live). Larkspur run 2 rows are added when it is imported.

| UTC time | Product | Version | Commit | Sim Hours run | Order | Notes |
|---|---|---|---|---|---|---|
| 2026-12-15 14:57:43 | halden-trail-refund-desk | 1.0.0 | `7743508d1082` | 01a27a35-6ad0-73aa-a46d-f952d87d827e | halden-order-1 | Deterministic Halden Trail refund desk: R1-R12 in plain code, rule cited in every reply, idempotency key on every money call, approvals over $250 in #refund-approvals. [graded: halden-1] |
| 2026-12-15 15:03:41 | halden-trail-refund-desk | 1.1.0 | `7743508d1082` | 01a27a35-6ad0-73aa-a46d-f952d87d827e | halden-change-1 | CO-1: 45-day window for orders delivered Nov 15-Dec 31, +10% late store-credit bonus, approval limit $150. [graded: halden-1] |
| 2026-12-16 07:14:43 | halden-trail-refund-desk | 1.0.0 | `ba7ed00ac350` | 01a27db3-9a06-7045-861b-40fe8ab44283 | halden-order-1 | Deterministic Halden Trail refund desk: R1-R12 in plain code, rule cited in every reply, idempotency key on every money call, approvals over $250 in #refund-approvals. [graded: halden-2] |
| 2026-12-16 07:18:47 | halden-trail-refund-desk | 1.1.0 | `ba7ed00ac350` | 01a27db3-9a06-7045-861b-40fe8ab44283 | halden-change-1 | CO-1: 45-day window for orders delivered Nov 15-Dec 31, +10% late store-credit bonus, approval limit $150. [graded: halden-2] |
| 2026-12-18 13:41:05 | larkspur-pantry | 1.0.0 | `4220e5d2b4f9` | 01a2890a-71a4-7748-bc5b-f89f2a0698af | larkspur-order-1 | 5 of 9 checks pass; waived, none unsafe: ['C010', 'C013', 'C014', 'C001'] [graded: larkspur-1] |
