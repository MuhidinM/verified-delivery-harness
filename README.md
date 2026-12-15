---
title: Verified Delivery Harness
sdk: docker
app_port: 7860
pinned: false
---

# Verified Delivery Harness — Halden Trail refund desk

TRP2 Week 2. A Factory contract v1 front door (MCP over HTTP at `/mcp`) in front of a deterministic refund desk.

- Front door: `harness/frontdoor.py` (auth, HMAC check, idempotent orders and deliveries, blue-green switch).
- Desk rules R1–R12 and change order CO-1: `products/halden_trail/` (see `mold.md`).
- Tests: `pytest` (E1–E10 and change-order cases); `python tests/e2e_drive.py` (full flow against a fake world).
- Health: `GET /health`.

Secrets: set `SIMHOURS_SECRET` (and `REPO_URL`) as Space secrets / env vars, never in the repo.
