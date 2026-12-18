"""How long an app process takes to start and answer here, and how much memory ten of them need."""
import asyncio
import pathlib
import resource
import sys
import tempfile
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))  # run as a file, the repo is not on the path

from harness.factory.process import AppProcess  # noqa: E402
from harness.factory.targets import FakeTarget  # noqa: E402


async def main():
    d = pathlib.Path(tempfile.mkdtemp())
    (d / "app.py").write_text("import datetime, zoneinfo\ndef handle(event, ctx):\n    return {'status': 'handled', 'summary': str(ctx.now)}\n")
    ten = [AppProcess(d) for _ in range(10)]
    for n, some in ((1, ten[:1]), (9, ten[1:])):
        t = time.time()
        await asyncio.gather(*(p.handle({"payload": {}, "virtual_now": "2026-12-18T09:00:00Z"}, FakeTarget({}, None, {})) for p in some))
        print(f"{n} started and answered in {time.time() - t:.1f} s")
    t = time.time()
    for _ in range(20):
        await ten[0].handle({"payload": {}, "virtual_now": "2026-12-18T09:00:00Z"}, FakeTarget({}, None, {}))
    print(f"a running one answers in {(time.time() - t) / 20 * 1000:.0f} ms")
    for f in ("memory.current", "memory.max"):
        p = pathlib.Path("/sys/fs/cgroup") / f
        print(f, p.read_text().strip() if p.exists() else "?")
    for p in ten:
        await p.stop()
    print("largest app process:", resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss // 1024, "MB")

asyncio.run(main())
