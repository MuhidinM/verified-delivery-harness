# Larkspur run 1: deliveries not all recorded

Sim Hours counted 313 answered calls (`runs/larkspur-1/debrief/debrief.json`, `hidden_event_counts.endpoint.answered`); `deliveries.jsonl` here holds 237 request_ids in 521 rows, the last at 2026-12-18T14:36:35Z (`runs/imports/larkspur-1/import-check.json`).

The run was served from the free Render host, which has no kept disk. Render restarted the instance at 14:38 UTC (its /health check took over 5 s; commit `1c343ad`), and every record written after the 14:36 snapshot was lost. This folder is the 14:36 snapshot (`runs/larkspur-1/snapshot-1436-no-store/`). The missing 76 deliveries are not filled in from the debrief by hand.
