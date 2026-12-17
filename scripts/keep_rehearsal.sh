#!/bin/sh
# Keeps what backs a rehearsal's figures: keep_rehearsal.sh <rehearsal output folder> <name under evidence/rehearsals>
to="evidence/rehearsals/$2"; mkdir -p "$to" || exit 1
cp "$1/result.json" "$1/answers.json" "$to/"
[ -f "$1.log" ] && cp "$1.log" "$to/log.txt"
for f in "$1"/ledger/*.jsonl "$1"/conversations/*.jsonl "$1"/checks/*/*.jsonl; do [ -f "$f" ] && cp "$f" "$to/"; done
for f in "$1"/deliveries/*/deliveries.jsonl "$1"/deliveries/*/model_calls.jsonl; do [ -f "$f" ] && cp "$f" "$to/"; done
for d in "$1"/products/*/; do for f in "$d/mold.md" "$d/app.py"; do [ -f "$f" ] && cp "$f" "$to/"; done; done
for f in "$1"/checks/*/1.*.json; do [ -f "$f" ] && cp "$f" "$to/checks-$(basename "$f")"; done
du -sh "$to"
