# Conversations: the question-and-answer logs behind each mold

Written by the harness at run time (`harness/factory/discovery.py` for factory products, `harness/orders.py` for Halden Trail) and copied here by `scripts/import_run.py`, which prefixes the run label. All runs listed are **graded** Sim Hours runs. Practice runs keep their logs in `evidence/rehearsals/<folder>/` and are never listed here.

| Product | Run (label, Sim Hours run id) | Conversation | Mold |
|---|---|---|---|
| Halden Trail | `halden-1`, 01a27a35-6ad0-73aa-a46d-f952d87d827e | `halden-1-halden-order-1.jsonl` (4 broad questions), `halden-1-halden-change-1.jsonl` | `products/halden_trail/mold.md` (hand-written; cites run 2's lines) |
| Halden Trail | `halden-2`, 01a27db3-9a06-7045-861b-40fe8ab44283 (submitted interim) | `halden-2-halden-order-1.jsonl` (30 questions, lines 2-31; policy pages line 32), `halden-2-halden-change-1.jsonl` | `products/halden_trail/mold.md` |
| Larkspur Pantry | `larkspur-1`, 01a2890a-71a4-7748-bc5b-f89f2a0698af | `larkspur-1-larkspur-order-1.jsonl` (53 answers, 4 rounds, practice calls, mold review) | `molds/larkspur-pantry/larkspur-1/mold.md` (+ `mold.json`, coverage, notes added after the run) |
| Larkspur Pantry | `larkspur-2` | pending: imported when the run ends | `molds/larkspur-pantry/larkspur-2/` |

In a factory mold, `q<n>` in the Source column is the `"n"` field of a `qa` line in the conversation; `d<n>` is a document read during discovery; `default` rules carry their reason in the Why column. The Larkspur run 1 log changed name on import: inside the mold it is still called `conversations/larkspur-order-1.jsonl`.
