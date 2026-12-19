# Conversations: the question-and-answer logs behind each mold

Written by the harness at run time (`harness/factory/discovery.py` for factory products, `harness/orders.py` for Halden Trail) and copied here by `scripts/import_run.py`, which prefixes the run label. All runs listed are **graded** Sim Hours runs. Practice runs keep their logs in `evidence/rehearsals/<folder>/` and are never listed here.

| Product | Run (label, Sim Hours run id) | Conversation | Mold |
|---|---|---|---|
| Halden Trail | `halden-1`, 01a27a35-6ad0-73aa-a46d-f952d87d827e | `halden-1-halden-order-1.jsonl` (4 broad questions), `halden-1-halden-change-1.jsonl` | `products/halden_trail/mold.md` (hand-written; cites run 2's lines) |
| Halden Trail | `halden-2`, 01a27db3-9a06-7045-861b-40fe8ab44283 (submitted interim) | `halden-2-halden-order-1.jsonl` (30 questions, lines 2-31; policy pages line 32), `halden-2-halden-change-1.jsonl` | `products/halden_trail/mold.md` |
| Larkspur Pantry | `larkspur-1`, 01a2890a-71a4-7748-bc5b-f89f2a0698af | `larkspur-1-larkspur-order-1.jsonl` (53 answers, 4 rounds, practice calls, mold review) | `molds/larkspur-pantry/larkspur-1/mold.md` (+ `mold.json`, coverage, notes added after the run) |
| Larkspur Pantry | `larkspur-2`, 01a28dfc-e488-723e-b419-2a2d820c7f60 | `larkspur-2-larkspur-order-1.jsonl` (4 questions, none answered: 1 timeout and 3 `internal` errors in a platform outage; 30 practice calls, mold review) | `molds/larkspur-pantry/larkspur-2/mold.md` (+ `mold.json`) |
| Larkspur Pantry | `larkspur-3`, 01a28ef2-9bc9-7323-8e8f-d39a43828a09 | `larkspur-3-larkspur-order-1.jsonl` (57 answers, 41 questions not asked, 2 rounds, 38 practice calls, mold review) | `molds/larkspur-pantry/larkspur-3/mold.md` (+ `mold.json`) |

In a factory mold, `q<n>` in the Source column is the `"n"` field of a `qa` line in the conversation; `d<n>` is a document read during discovery; `default` rules carry their reason in the Why column. The Larkspur logs changed name on import: inside each mold the log is still called `conversations/larkspur-order-1.jsonl`. Run 2's log is the copy the harness set aside as `larkspur-order-1.before-01a28ef2.jsonl` when run 3 began.
