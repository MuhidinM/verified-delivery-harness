"""Traffic channel: which version is live, blue-green switch, per-version in-flight counts.

deploy(app)   -> start a version beside the others and health-check it (not live yet)
switch(ver)   -> atomic pointer swap; deliveries already running finish on the version
                 that took them; new deliveries go to the new one. Nothing is dropped:
                 there is no moment with no live version.
acquire(ver)  -> context manager giving the live app (or the named version, for work that already
                 started on it) and counting it in flight.
"""
from __future__ import annotations

import asyncio
import contextlib
import time


class Router:
    def __init__(self, store):
        self.store = store
        self.apps: dict[str, object] = {}
        self.inflight: dict[str, int] = {}
        self.live: str | None = store.get("live_version")
        self.history: list[dict] = store.get("switch_history", [])

    def reset(self):
        """New run: nothing is live until that run's first release."""
        for a in self.apps.values():
            if hasattr(a, "stop"):
                asyncio.get_running_loop().create_task(a.stop())
        self.apps, self.inflight, self.live, self.history = {}, {}, None, []

    def deploy(self, app) -> dict:
        h = app.health()
        if not h.get("ok"):
            self.store.event("deploy.unhealthy", version=app.version, health=h)
            raise RuntimeError(f"version {app.version} failed health check: {h}")
        self.apps[app.version] = app
        self.inflight.setdefault(app.version, 0)
        self.store.event("deploy.ready", version=app.version, health=h)
        return h

    def switch(self, version: str, reason: str) -> dict:
        if version not in self.apps:
            raise RuntimeError(f"version {version} not deployed")
        old = self.live
        self.live = version  # single assignment: atomic for the event loop
        rec = {"at": time.time(), "from": old, "to": version, "reason": reason,
               "inflight_on_old_at_switch": self.inflight.get(old, 0) if old else 0}
        self.history.append(rec)
        self.store.put("live_version", version)
        self.store.put("switch_history", self.history)
        self.store.event("switch", **rec)
        return rec

    @contextlib.asynccontextmanager
    async def acquire(self, version: str | None = None):
        v = version if version in self.apps else self.live
        if v is None or v not in self.apps:
            raise RuntimeError("no live version")
        counts = self.inflight  # reset() starts a new dict: work of an ended run must not count in the next one
        counts[v] += 1
        try:
            yield self.apps[v]
        finally:
            counts[v] -= 1

    async def drain(self, version: str, timeout: float = 150.0) -> int:
        t0 = time.time()
        while self.inflight.get(version, 0) > 0 and time.time() - t0 < timeout:
            await asyncio.sleep(0.2)
        return self.inflight.get(version, 0)

    def status(self) -> dict:
        return {"live": self.live, "deployed": sorted(self.apps), "inflight": dict(self.inflight),
                "switches": self.history}
