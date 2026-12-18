"""Collect the real service replies of earlier runs into harness/factory/seen_replies.json, which ships with the harness.

Larkspur run 1: practice never returned an order, so the checks and the builder both guessed a flat orders_get reply. The real one is
{"order": {...}} (87 of them in that run's world_calls.jsonl), and live the app read a total of 0 on every refund. The deploy image
leaves runs/ and deliveries/ out, so what the services really answer has to travel in the code. factory.new_product puts these
samples behind the practice ones, for the tools the world has.

Kept by world (the tools/list of each world_calls.jsonl): runs/ also holds Halden's runs, whose helpdesk_get_ticket has another shape,
and a build takes only the samples of a world that is its own (factory.load_seen).

Per tool: at most 8 samples, one of each shape, replies that worked first, then refusals the world gave for good (as
{"refused": text}); timeouts, outages and searches that found nothing are left out.

Usage: .venv/Scripts/python scripts/seen_replies.py [run folder ...]   (default: every run under runs/)
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from harness.factory.factory import SEEN, real_replies, world_tools  # noqa: E402


def files(folders) -> list[Path]:
    """world_calls.jsonl of each run: runs/<run>/deliveries/<id>/ and runs/<run>/snapshot-*/deliveries/<id>/."""
    out = []
    for d in folders:
        d = Path(d)
        out += sorted(d.glob("deliveries/*/world_calls.jsonl")) + sorted(d.glob("snapshot-*/deliveries/*/world_calls.jsonl"))
    return out


def found_nothing(reply) -> bool:
    """A reply whose every field is an empty list: {"ticket_ids": []}. It shows no record's shape, only a question that found nothing.
    Larkspur run 1: the shipped sample helpdesk_search "order:LRO-1" -> [] taught the builder the "order:" prefix, which never found a
    ticket (209 calls, all [])."""
    return isinstance(reply, dict) and bool(reply) and "refused" not in reply and all(isinstance(v, list) and not v for v in reply.values())


def kept(samples: dict) -> dict:
    """The samples without those that found nothing; a tool left with none is left out."""
    out = {tool: [x for x in xs if not found_nothing(x[1])] for tool, xs in samples.items()}
    return {tool: xs for tool, xs in out.items() if xs}


def worlds(found) -> list[dict]:
    """One entry per world: its services, and the samples of every run in it."""
    by: dict[tuple, list] = {}
    for f in found:
        by.setdefault(tuple(world_tools(f)), []).append(f)
    return [{"tools": list(names), "samples": kept(real_replies(fs))} for names, fs in by.items() if names]


def main(argv):
    folders = argv or sorted(p for p in (ROOT / "runs").iterdir() if p.is_dir())
    found = files(folders)
    if not found:
        sys.exit(f"no world_calls.jsonl under {[str(f) for f in folders]}")
    got = worlds(found)
    SEEN.write_text(json.dumps({"worlds": got}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    for f in found:
        print(f"read {f.relative_to(ROOT) if f.is_relative_to(ROOT) else f}")
    for w in got:
        print(f"world of {len(w['tools'])} services ({', '.join(w['tools'][:4])}, ...)")
        for tool, xs in w["samples"].items():
            print(f"  {tool}: {sum('refused' not in r for _, r in xs)} worked, {sum('refused' in r for _, r in xs)} refused")
    print(f"-> {SEEN.relative_to(ROOT)}")


if __name__ == "__main__":
    main(sys.argv[1:])
