# Deliveries of the graded Sim Hours runs

One folder per Sim Hours run id, copied from the harness's records by `scripts/import_run.py`. `deliveries.jsonl` holds, for each delivery the harness served: `request_id`, `served_by_version`, `status`, `at` (UTC), `ms`, `virtual_now`. `summary.json` has one line per request_id: the answer Sim Hours got (first row) and how it ended (last row).

| Folder | Product, run | Rows | Request ids |
|---|---|---|---|
| `01a27a35-6ad0-73aa-a46d-f952d87d827e` | Halden Trail run 1 (`halden-1`) | 48 | 47 |
| `01a27db3-9a06-7045-861b-40fe8ab44283` | Halden Trail run 2 (`halden-2`, submitted interim) | 72 | 72 |
| `01a2890a-71a4-7748-bc5b-f89f2a0698af` | Larkspur Pantry run 1 (`larkspur-1`) | 521 | 237 (incomplete, see `MISSING.md` there) |

Larkspur runs 2 (`01a28dfc-e488-723e-b419-2a2d820c7f60`) and 3 (`01a28ef2-9bc9-7323-8e8f-d39a43828a09`) released nothing and served no delivery (the notes in `runs/imports/larkspur-2/import-check.json` and `larkspur-3/import-check.json` say "deliveries.jsonl holds 0 request_ids"), so they have no folder here; `scripts/figures.py` cannot read a folder without `deliveries.jsonl`. Their `factory_calls.jsonl` is in `runs/larkspur-2/deliveries/` and `runs/larkspur-3/deliveries/`.

How to read the rows:
- **Several rows, one request_id**: later rows are background completions of the same delivery (a deferred answer finished, a retry handed to a person, with a `note`), not new deliveries.
- **`note: "same case as an earlier request_id"`**: a new request_id for a case already decided; the stored answer is returned, `served_by_version` is the version whose decision it is, and no app ran (`ms` 0).
- **`note: "repeat of request_id: first answer returned"`**: the same request_id again (written since `c4f9241`; earlier runs returned the first answer without a row, see `CLAIMS.md`).
