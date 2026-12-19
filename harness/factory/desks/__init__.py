"""Hand-written desks: one module per product, released instead of a model build when HARNESS_DESK names it.

Larkspur runs 1-4 (2026-12-18/19) never got a model-built desk live that passed its checks: run 4's build failed on model errors (Nemotron
Ultra "DEGRADED", Super's empty answers) and the safe floor served. The user chose (2026-12-19 20:20 UTC) to release a desk written by a
person with an AI coding assistant, disclosed in CLAIMS.md, with the harness doing everything else. Off unless HARNESS_DESK is set.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

DESK_MARK = "HAND-WRITTEN DESK"


def desk_source(product) -> Path | None:
    names = {x.strip() for x in os.environ.get("HARNESS_DESK", "").split(",") if x.strip()}
    mod = str(product or "").replace("-", "_")
    p = Path(__file__).with_name(f"{mod}.py")
    return p if mod in names and p.exists() else None


def desk_code(product, version, change=False) -> str:
    src = desk_source(product).read_text(encoding="utf-8")
    src = re.sub(r"^CHANGE = (True|False)$", f"CHANGE = {bool(change)}", src, count=1, flags=re.M)
    return re.sub(r'^VERSION = "[^"]*"$', f'VERSION = "{version}"', src, count=1, flags=re.M)
