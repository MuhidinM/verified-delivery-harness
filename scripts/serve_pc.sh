#!/usr/bin/env bash
# Serve the harness from this PC for a Sim Hours run (Larkspur run 1 lost everything when Render's 0.1 CPU
# box was killed at 14:38 UTC; here state lives on disk and a crash restarts over the same store).
#   scripts/serve_pc.sh https://<tunnel-host>      (the tunnel runs apart, so a restart keeps the address)
# Secrets are read from files at start and only placed in this process's environment; none is printed or written.
set -u
cd "$(dirname "$0")/.."
PUBLIC_URL="${1:?give the public https URL of the tunnel}"
PORT="${PORT:-7860}"
STATE="${STATE:-D:/Projects/tenx/week-02/live-state}"
mkdir -p "$STATE/state"

val() { sed -n "s/^$2=//p" "$1" 2>/dev/null | head -1 | tr -d '\r"'"'"; }
export SIMHOURS_SECRET="$(val .env SIMHOURS_SECRET)"
export NVIDIA_API_KEY="$(val ../../routed-harness/.env NVIDIA_API_KEY)"
gh_token="$(sed -n 's#.*//MuhidinM:\([^@]*\)@github.*#\1#p' ~/.git-credentials | head -1)"
[ -n "$SIMHOURS_SECRET" ] || { echo "SIMHOURS_SECRET missing from .env"; exit 1; }
[ -n "$NVIDIA_API_KEY" ] || { echo "NVIDIA_API_KEY missing"; exit 1; }
[ -n "$gh_token" ] || { echo "GitHub token missing from ~/.git-credentials"; exit 1; }
# each product goes to github.com/MuhidinM/<product> (created beforehand, private); the release names it without the token
export PRODUCT_GIT_REMOTE="https://x-access-token:${gh_token}@github.com/MuhidinM"
export PRODUCT_REPO_URL="https://github.com/MuhidinM"
export PUBLIC_URL DATA_ROOT="$STATE" STORE_PATH="$STATE/state/harness.db" PYTHONUNBUFFERED=1
# the harness's GitHub identity: the machine account muhidin-harness-bot (fine-grained token, HARNESS_GITHUB_TOKEN in .env). It creates
# the product repo under itself and opens the issues through the GitHub API (harness/factory/github.py); the ledger records each call.
# Run 5 used the user's own token (CLAIMS gap 33). Never the user's token here: without the bot's, products stay in local git folders
export HARNESS_GITHUB_TOKEN="$(val .env HARNESS_GITHUB_TOKEN)"
[ -n "$HARNESS_GITHUB_TOKEN" ] || echo "HARNESS_GITHUB_TOKEN missing from .env: products stay in local git folders"
# the hand-written Larkspur desk (harness/factory/desks/) goes out instead of a model build; HARNESS_DESK= (empty) turns it off
export HARNESS_DESK="${HARNESS_DESK-larkspur_pantry}"
unset gh_token

while true; do   # a crash restarts over the same store: _rehydrate/_restore_built resume the order and live version
  echo "$(date -u +%FT%TZ) starting on port $PORT"
  .venv/Scripts/python -m uvicorn harness.frontdoor:app --host 127.0.0.1 --port "$PORT" --log-level warning
  echo "$(date -u +%FT%TZ) server exited with $?; restarting in 3 s"
  sleep 3
done
