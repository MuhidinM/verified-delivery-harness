"""One running version of a product: its process, its health and the calls it makes through the harness."""
from __future__ import annotations

import asyncio
import contextlib
import itertools
import json
import os
import sys
from pathlib import Path

from .targets import Down, Refused

RUNNER = Path(__file__).with_name("runner.py")
KEEP = ("SYSTEMROOT", "SYSTEMDRIVE", "PATH", "TEMP", "TMP", "LANG")  # nothing that holds a key or a token


START_S = int(os.environ.get("APP_START_S", "60"))  # a free host has a tenth of a CPU: starting Python there can take many seconds

class AppError(Exception):
    def __init__(self, msg, where=None, down=False):
        super().__init__(msg)
        self.where = where or []
        self.down = down


class AppProcess:
    def __init__(self, app_dir: Path):
        self.dir = Path(app_dir)
        self.proc = None
        self._ids = itertools.count(1)
        self._events: dict[int, tuple[asyncio.Future, object]] = {}
        self._pings: dict[int, asyncio.Future] = {}
        self._tasks: set = set()
        self._start_lock = asyncio.Lock()
        self.restarts = -1

    async def start(self):
        async with self._start_lock:
            if self.alive:
                return
            env = {k: os.environ[k] for k in KEEP if k in os.environ} | {"PYTHONIOENCODING": "utf-8"}
            self.proc = await asyncio.create_subprocess_exec(
                sys.executable, "-I", "-B", str(RUNNER), str(self.dir), stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, env=env, cwd=str(self.dir), limit=2 ** 24)
            try:
                first = json.loads(await asyncio.wait_for(self.proc.stdout.readline(), START_S) or b'{"t":"bad","error":"exited"}')
            except asyncio.TimeoutError:
                first = {"t": "bad", "error": f"did not start within {START_S} s"}
            if first["t"] != "ready":
                await self.stop()
                raise AppError(first.get("error", "did not start"))
            self.restarts += 1
            self._spawn(self._pump(self.proc))

    @property
    def alive(self):
        return self.proc is not None and self.proc.returncode is None

    def _spawn(self, coro):
        t = asyncio.create_task(coro)
        self._tasks.add(t)
        t.add_done_callback(self._tasks.discard)

    def _send(self, msg):
        self.proc.stdin.write((json.dumps(msg, default=str) + "\n").encode())

    async def _pump(self, proc):
        while line := await proc.stdout.readline():
            m = json.loads(line)
            if m["t"] == "ask":
                self._spawn(self._answer(m))
            elif m["t"] == "pong":
                f = self._pings.pop(m["n"], None)
                if f and not f.done():
                    f.set_result(True)
            elif m["t"] in ("done", "fail"):
                f, _ = self._events.pop(m["eid"], (None, None))
                if f and not f.done():
                    if m["t"] == "done":
                        f.set_result(m["result"])
                    else:
                        f.set_exception(AppError(m["error"], m.get("where"), m.get("down", False)))
        if self.proc is proc:
            self.proc = None  # it closed its pipe: the next event starts a new process, even before the exit is reported
        for f, _ in list(self._events.values()):
            if not f.done():
                f.set_exception(AppError("the app process stopped", down=True))
        self._events.clear()
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
        await proc.wait()

    async def _answer(self, m):
        ent = self._events.get(m["eid"])
        out = {"t": "answer", "cid": m["cid"]}
        try:
            if not ent:  # an app that kept ctx from an earlier event: without an answer its thread would wait for ever
                raise Down("that event has ended")
            out["value"] = await ent[1].ask(m)
        except Down as e:
            out["down"] = str(e) or "service unavailable"
        except Refused as e:
            out |= {"refused": str(e) or "refused", "data": e.data}
        except Exception as e:
            out["down"] = f"harness error {type(e).__name__}: {e}"
        with contextlib.suppress(Exception):
            self._send(out)

    async def handle(self, event: dict, target) -> dict:
        if not self.alive:
            await self.start()
        eid, f = next(self._ids), asyncio.get_running_loop().create_future()
        self._events[eid] = (f, target)
        self._send({"t": "event", "eid": eid, "event": event})
        try:
            return await f
        finally:
            self._events.pop(eid, None)

    async def ping(self, timeout=5) -> bool:
        if not self.alive:
            return False
        n, f = next(self._ids), asyncio.get_running_loop().create_future()
        self._pings[n] = f
        self._send({"t": "ping", "n": n})
        try:
            return await asyncio.wait_for(f, timeout)
        except asyncio.TimeoutError:
            return False

    async def stop(self):
        proc = self.proc
        if proc is not None:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            await proc.wait()
