"""Download the run records from the deployed front door into runs/<label>/ (for the repo).

Usage: .venv/Scripts/python scripts/fetch_records.py <label>   (token: RECORDS_TOKEN in .env)
"""
import io
import sys
import zipfile
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
URL = "https://verified-delivery-harness.onrender.com/records.zip"
env = dict(l.split("=", 1) for l in (ROOT / ".env").read_text(encoding="utf-8").splitlines() if "=" in l and not l.startswith("#"))
label = sys.argv[1] if len(sys.argv) > 1 else "latest"
r = httpx.get(URL, headers={"x-records-token": env["RECORDS_TOKEN"].strip()}, timeout=120)
r.raise_for_status()
out = ROOT / "runs" / label
out.mkdir(parents=True, exist_ok=True)
z = zipfile.ZipFile(io.BytesIO(r.content))
z.extractall(out)
print(f"{len(z.namelist())} files -> {out}")
