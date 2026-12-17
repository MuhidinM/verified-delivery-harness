"""A git repo per product, written only by the harness under its own name. Checks live in a separate repo."""
from __future__ import annotations

import asyncio
import os
import subprocess
import time
from pathlib import Path

NAME, MAIL = "verified-delivery-harness[bot]", "harness-bot@users.noreply.github.com"


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


class Home:
    def __init__(self, path: Path, remote: str | None = None):
        self.dir = Path(path)
        self.remote = remote
        self.push_error = None
        self.way: int | None = None  # which of the ways in _push worked last time
        self.dir.mkdir(parents=True, exist_ok=True)
        if not (self.dir / ".git").exists():
            self.git("init", "-q", "-b", "main")

    def git(self, *a):
        env = {k: v for k, v in os.environ.items() if k in ("PATH", "SYSTEMROOT", "TEMP", "TMP", "HOME")}
        env |= {"GIT_AUTHOR_NAME": NAME, "GIT_AUTHOR_EMAIL": MAIL, "GIT_COMMITTER_NAME": NAME, "GIT_COMMITTER_EMAIL": MAIL,
                "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_GLOBAL": os.devnull}
        if os.environ.get("SIMHOURS_GIT_REMOTE"):  # the sandbox may hand over its git login in any of git's own ways
            env = {k: v for k, v in os.environ.items() if k.startswith(("GIT_", "SSH_")) or k.lower().endswith("_proxy")} | env
            if "GIT_CONFIG_GLOBAL" in os.environ:
                env["GIT_CONFIG_GLOBAL"] = os.environ["GIT_CONFIG_GLOBAL"]
            else:
                env.pop("GIT_CONFIG_GLOBAL")
        # git gives up by itself on a host that stalls: under 1000 bytes/s for 10 s
        slow = ["-c", "http.lowSpeedLimit=1000", "-c", "http.lowSpeedTime=10"] if a[0] in ("push", "ls-remote") else []
        r = subprocess.run(["git", *slow, *a], cwd=self.dir, capture_output=True, text=True, env=env, timeout=25 if slow else 60)
        if r.returncode:
            raise RuntimeError(f"git {a[0]}: {r.stderr.strip()[:300]}")
        return r.stdout.strip()

    def write(self, name, text):
        p = self.dir / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8", newline="\n")

    def issue(self, title, body) -> int:
        n = len(list((self.dir / "issues").glob("*.md"))) + 1
        self.write(f"issues/{n:04d}.md", f"# #{n} {title}\n\nOpened {_now()} by {NAME}. State: open\n\n{body}\n")
        return n

    def close(self, n, note):
        name = f"issues/{n:04d}.md"
        text = (self.dir / name).read_text(encoding="utf-8")
        self.write(name, text.replace("State: open", "State: closed", 1) + f"\nClosed {_now()}: {note}\n")

    async def save(self, *a, push=True, **kw) -> str:
        """commit(), away from the event loop: deliveries go on while git works."""
        return await asyncio.to_thread(self.commit, *a, push=push, **kw)

    def commit(self, issue, what, order_id, run_id, tag=None, push=True) -> str:
        self.git("add", "-A")
        if self.git("status", "--porcelain"):
            self.git("commit", "-q", "-m", f"#{issue} {what}\n\nOrder: {order_id}\nRun: {run_id}")
        sha = self.git("rev-parse", "HEAD")
        if tag:
            self.git("tag", "-f", tag)
        if self.remote and push:
            self._push(tag, str(run_id or "run")[:8])
        return sha

    def _push(self, tag, run):
        """To main; if an earlier run's history is there, to a branch of this run's own. A single repository given as the remote gets
        a branch per product. A failed push must not stop a release; the caller reports it."""
        one = self.remote.rsplit("/", 1)[0]
        name = self.dir.name
        ways = [(self.remote, "main", tag), (self.remote, f"run-{run}", tag and f"{tag}-{run}"), (one, name, tag and f"{name}-{tag}"),
                (one, f"{name}-run-{run}", tag and f"{name}-{tag}-{run}")]
        errors = []
        for i in sorted(range(4), key=lambda i: i != self.way):  # the way that worked last time first
            to, branch, as_tag = ways[i]
            try:
                self.git("push", "-q", to, f"HEAD:refs/heads/{branch}", *([f"refs/tags/{tag}:refs/tags/{as_tag}"] if tag else []))
                self.push_error, self.way = None, i
                return
            except Exception as e:
                errors.append(str(e).replace(self.remote, "<remote>").replace(one, "<remote>"))
                if isinstance(e, subprocess.TimeoutExpired):  # the host stalls: other branches would stall too
                    break
        self.push_error = " / ".join(errors)[:600]
