"""The real harness (harness.frontdoor) as a child process, and the signed calls Sim Hours would make to it.

Copied from rehearsal/larkspur/play.py (Live): same environment, same Standard Webhooks signing (tests/e2e_drive.py test secrets,
not real ones), same retry of a failed deliver under the same request_id. Everything is async: the harness calls back into the
world, which is mounted in the portal's own process and event loop.
"""
from __future__ import annotations

import asyncio
import itertools
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx

from rehearsal.larkspur import client
from rehearsal.larkspur.play import _key
from tests import e2e_drive

ROOT = Path(__file__).resolve().parents[1]
PRODUCT = "larkspur-pantry"
ORDER_ID, CHANGE_PREFIX = "larkspur-order-1", "larkspur-change-"
DEADLINE_S = 60.0


class Harness:
    def __init__(self, data: Path, port: int, world_url: str, run_id: str, prebuilt: Path | None = None):
        self.data, self.port, self.run_id = Path(data), port, run_id
        self.url = f"http://127.0.0.1:{port}"
        self.cfg = {"mcp_url": world_url, "factory_token": "ft", "app_token": "at", "webhook_secret": e2e_drive.HOOK_SECRET,
                    "expires_at": "2027-01-01T00:00:00Z"}
        self.env = os.environ | {"SIMHOURS_SIGNING_SECRET": e2e_drive.SECRET, "ALLOW_HTTP_WORLD": "1", "PUBLIC_URL": self.url,
                                 "DATA_ROOT": str(self.data), "STORE_PATH": str(self.data / "state" / "h.db"),
                                 "REPO_URL": "https://example.test/harness", "RETRY_FIRST_SECONDS": "3"} | _key()
        if prebuilt:
            self.env["PORTAL_PREBUILT_CHANGE"] = str(prebuilt)
        else:
            self.env.pop("PORTAL_PREBUILT_CHANGE", None)
        self.ids = itertools.count(1)
        self.changes = itertools.count(1)
        self.proc: subprocess.Popen | None = None
        self.starts = 0
        self.log = open(self.data / "harness.log", "a", encoding="utf-8")

    # ---- process
    def start(self):
        self.proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "harness.frontdoor:app", "--port", str(self.port), "--log-level", "warning"],
                                     cwd=ROOT, env=self.env, stdout=self.log, stderr=self.log)
        self.starts += 1

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def kill(self):
        if self.proc is not None and self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()

    async def up(self, timeout=60.0) -> bool:
        t0 = time.time()
        async with httpx.AsyncClient(timeout=5) as c:
            while time.time() - t0 < timeout:
                try:
                    (await c.get(self.url + "/health")).raise_for_status()
                    return True
                except httpx.HTTPError:
                    await asyncio.sleep(0.5)
        return False

    async def health(self) -> dict | None:
        try:
            async with httpx.AsyncClient(timeout=3) as c:
                r = await c.get(self.url + "/health")
                return r.json() if r.status_code == 200 else None
        except (httpx.HTTPError, ValueError):
            return None

    # ---- signed calls
    async def call(self, name, args, timeout=150.0):
        """(HTTP code or error name, structuredContent)."""
        body = json.dumps({"jsonrpc": "2.0", "id": next(self.ids), "method": "tools/call", "params": {"name": name, "arguments": args}}).encode()
        try:
            async with httpx.AsyncClient(timeout=timeout) as c:
                r = await c.post(self.url + "/mcp", content=body, headers=e2e_drive.sw_headers(e2e_drive.SECRET, body))
            if r.status_code != 200:
                return r.status_code, None
            return 200, r.json()["result"]["structuredContent"]
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
            return type(e).__name__, None

    async def order(self, text, vnow):
        return await self.call("submit_order", {"order_id": ORDER_ID, "kind": "new_product", "request_text": text, "virtual_now": vnow,
                                                "run_id": self.run_id, "client_name": client.NAME, "world": self.cfg})

    async def change(self, text, vnow):
        oid = f"{CHANGE_PREFIX}{next(self.changes)}"
        code, r = await self.call("submit_order", {"order_id": oid, "kind": "change", "product_id": PRODUCT, "request_text": text,
                                                   "virtual_now": vnow, "run_id": self.run_id, "client_name": client.NAME, "world": self.cfg})
        return oid, code, r

    async def status(self, oid):
        return (await self.call("order_status", {"order_id": oid}, timeout=10))[1]

    async def deliver(self, rid, ticket_id, order_id, vnow) -> dict:
        """Like Sim Hours: wait the deadline, then once more with the same request_id."""
        t0 = time.time()
        args = {"product_id": PRODUCT, "request_id": rid, "kind": "ticket.created", "virtual_now": vnow,
                "payload": {"order_id": order_id, "ticket_id": ticket_id}}
        code, r = await self.call("deliver", args, timeout=DEADLINE_S)
        tries = 1
        if code != 200:
            code, r = await self.call("deliver", args, timeout=DEADLINE_S)
            tries = 2
        return {"http": code, "tries": tries, "seconds": round(time.time() - t0, 1), **(r or {})}

    async def hook(self, data: dict, wid: str) -> int | str:
        body = json.dumps({"type": "approval.decided", "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "data": data}).encode()
        try:
            async with httpx.AsyncClient(timeout=60) as c:
                r = await c.post(self.url + "/hooks", content=body, headers=e2e_drive.sw_headers(e2e_drive.HOOK_SECRET, body, wid=wid))
            return r.status_code
        except httpx.HTTPError as e:
            return type(e).__name__
