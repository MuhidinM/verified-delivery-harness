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


def _queued(target) -> float:
    """Seconds this event's calls waited for a free place to the world (world.QueueClock); the event limit does not count them."""
    clock = getattr(target, "queued", None)
    return clock.seconds() if clock is not None else 0.0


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
        self._asking: dict[int, set[asyncio.Task]] = {}  # eid -> its asks the harness is still answering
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
                first = json.loads(await asyncio.wait_for(self.proc.stdout.readline(), START_S) or b'{"t":"bad","error":"exited","down":true}')
            except asyncio.TimeoutError:
                first = {"t": "bad", "error": f"did not start within {START_S} s", "down": True}
            if first["t"] != "ready":
                await self.stop()
                # slow or killed on a busy host is an outage, worth waiting out; an app that cannot import is not
                raise AppError(first.get("error", "did not start"), down=first.get("down", False))
            self.restarts += 1
            self._spawn(self._pump(self.proc))

    @property
    def alive(self):
        return self.proc is not None and self.proc.returncode is None

    def _spawn(self, coro):
        t = asyncio.create_task(coro)
        self._tasks.add(t)
        t.add_done_callback(self._tasks.discard)
        return t

    def _ask(self, m, proc):
        t, eid = self._spawn(self._answer(m, proc)), m.get("eid")
        asks = self._asking.setdefault(eid, set())
        asks.add(t)

        def done(_):
            asks.discard(t)
            if not asks and self._asking.get(eid) is asks:
                self._asking.pop(eid, None)
            if t.cancelled():  # its event ended: without an answer the app's thread would wait for ever
                self._reply(proc, {"t": "answer", "cid": m["cid"], "down": "that event has ended"})
        t.add_done_callback(done)

    def _end(self, eid):
        """Ends one event and only that one: its asks are cancelled, and each cancelled ask still answers "down", so the app's thread
        gets ToolDown and finishes instead of waiting for ever."""
        self._events.pop(eid, None)
        for t in list(self._asking.get(eid, ())):
            t.cancel()

    def _send(self, msg):
        self.proc.stdin.write((json.dumps(msg, default=str) + "\n").encode())

    def _reply(self, proc, msg):
        """An answer goes only to the process that asked: a new process counts its asks from 1 again."""
        if proc is self.proc:
            with contextlib.suppress(Exception):
                self._send(msg)

    async def _pump(self, proc):
        while line := await proc.stdout.readline():
            m = json.loads(line)
            if m["t"] == "ask":
                self._ask(m, proc)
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
        for eid, (f, _) in list(self._events.items()):
            if not f.done():
                f.set_exception(AppError("the app process stopped", down=True))
            self._end(eid)  # its calls stop too. Larkspur run 1: calls left running beside the retried event, 601 duplicate sends
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
        await proc.wait()

    async def _answer(self, m, proc):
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
        self._reply(proc, out)

    async def handle(self, event: dict, target, limit: float | None = None) -> dict:
        """The app's answer to one event. Past `limit` seconds (not counting time queued for the world), only this event ends
        if it is waiting for the harness. Larkspur run 1: one slow event stopped the whole process 4 times, and 141 other
        events failed with it. The process stops only for an app that is busy on its own: an endless loop."""
        if not self.alive:
            await self.start()
        eid, f = next(self._ids), asyncio.get_running_loop().create_future()
        self._events[eid] = (f, target)
        self._send({"t": "event", "eid": eid, "event": event})
        try:
            if limit is None:
                return await f
            loop = asyncio.get_running_loop()
            end = loop.time() + limit
            while (left := end + _queued(target) - loop.time()) > 0:
                # at least 1 s: while this event sits in the world's queue, `left` stays what it was when it joined the queue
                done, _ = await asyncio.wait({f}, timeout=max(left, 1.0))
                if done:
                    return f.result()
            # The runner answers a ping on its own thread. If it does, only this event's thread is busy, with no ask: an endless loop,
            # which every re-run repeats. Not an outage, so the front door does not wait it out by time (that would stop the shared
            # process every few minutes for 90 min) and factory.watch counts it as a crash. No pong: the whole process hangs, an outage.
            looping = not self._asking.get(eid) and await self.ping()
            if f.done():
                return f.result()
            if self._asking.get(eid):  # waiting for the harness, or it asked during the ping: it was between two asks
                raise AppError(f"no answer from the app in {limit:g} s; it was still waiting for the services", down=True)
            self._end(eid)
            await self.stop()  # a thread in an endless loop cannot be stopped alone; the other events are tried again
            raise AppError(f"no answer from the app in {limit:g} s" + (", busy without waiting for the services" if looping else ""),
                           down=not looping)
        finally:
            self._end(eid)

    async def ping(self, timeout=5) -> bool:
        if not self.alive:
            return False
        n, f = next(self._ids), asyncio.get_running_loop().create_future()
        self._pings[n] = f
        try:  # also asked when an event is over its limit: a pipe that broke meanwhile is "no pong", not a new kind of error
            self._send({"t": "ping", "n": n})
            return await asyncio.wait_for(f, timeout)
        except (asyncio.TimeoutError, OSError, RuntimeError, AttributeError):
            return False
        finally:
            self._pings.pop(n, None)

    async def stop(self):
        proc = self.proc
        if proc is not None:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            await proc.wait()
