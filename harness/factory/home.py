"""A git repo per product, written only by the harness under its own name. Checks live in a separate repo."""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import time
from pathlib import Path

from .github import GitHub, redact

NAME, MAIL = "verified-delivery-harness[bot]", "harness-bot@users.noreply.github.com"


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


class Home:
    def __init__(self, path: Path, remote: str | None = None, gh: GitHub | None = None):
        self.dir = Path(path)
        self.remote = remote
        self.gh = gh if gh is not None and gh.ready else None
        self.repo: dict | None = None  # the GitHub repository, once connect() found or created it
        self.gh_errors: list[str] = []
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
        if self.gh and a[0] in ("push", "ls-remote", "fetch"):
            env |= self.gh.git_env()  # the token as a header in the environment: never in argv, the remote URL or a log        # git gives up by itself on a host that stalls: under 1000 bytes/s for 10 s
        slow = ["-c", "http.lowSpeedLimit=1000", "-c", "http.lowSpeedTime=10"] if a[0] in ("push", "ls-remote") else []
        r = subprocess.run(["git", *slow, *a], cwd=self.dir, capture_output=True, text=True, env=env, timeout=25 if slow else 60)
        if r.returncode:
            raise RuntimeError(redact(f"git {a[0]}: {r.stderr.strip()[:300]}"))
        return r.stdout.strip()

    def write(self, name, text):
        p = self.dir / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8", newline="\n")

    # ------------------------------------------------------------ GitHub: the product's repository and its issues
    def connect(self, name: str, description: str, private: bool = True) -> dict:
        """Find or create the product's GitHub repository under the harness's identity and push there from now on.
        Returns what the ledger records: html_url, created, or skipped and why."""
        if not self.gh:
            return {"skipped": "no HARNESS_GITHUB_TOKEN: the product repository is a local git folder only"}
        try:
            self.repo = self.gh.ensure_repo(name, description, private)
        except Exception as e:
            self.gh_errors.append(redact(e))
            return {"error": redact(e)[:300]}
        self.remote = self.repo["clone_url"]
        self.write(".harness/repo.json", json.dumps({k: self.repo[k] for k in ("full_name", "html_url", "created", "created_at")}, indent=1))
        return dict(self.repo)

    def _issues(self) -> dict:
        p = self.dir / ".harness" / "issues.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}

    def _keep_issue(self, n, rec):
        have = self._issues()
        have[str(n)] = rec
        self.write(".harness/issues.json", json.dumps(have, indent=1))

    def issue_url(self, n) -> str | None:
        return (self._issues().get(str(n)) or {}).get("html_url")

    def issue(self, title, body, labels=()) -> int:
        """A GitHub issue under the harness's identity when a repository is connected, mirrored as issues/NNNN.md; the file alone otherwise."""
        n, url = None, None
        if self.gh and self.repo:
            try:
                got = self.gh.open_issue(self.repo["full_name"], title, body + f"\n\n_Opened by {NAME}._", labels)
                n, url = got["number"], got["html_url"]
            except Exception as e:  # an issue is a record, not a condition of the build
                self.gh_errors.append(redact(e))
        if n is None:
            n = max([int(p.stem) for p in (self.dir / "issues").glob("*.md") if p.stem.isdigit()] + [0]) + 1
        self.write(f"issues/{n:04d}.md", f"# #{n} {title}\n\nOpened {_now()} by {NAME}. State: open\n" + (f"GitHub: {url}\n" if url else "") + f"\n{body}\n")
        self._keep_issue(n, {"title": title, "html_url": url, "state": "open", "opened": _now()})
        return n

    def comment(self, n, note):
        rec = self._issues().get(str(n)) or {}
        if self.gh and self.repo and rec.get("html_url"):
            try:
                self.gh.comment(self.repo["full_name"], n, note)
            except Exception as e:
                self.gh_errors.append(redact(e))
        name = self.dir / f"issues/{n:04d}.md"
        if name.exists():
            self.write(f"issues/{n:04d}.md", name.read_text(encoding="utf-8") + f"\n{_now()}: {note}\n")

    def close(self, n, note):
        rec = self._issues().get(str(n)) or {}
        if self.gh and self.repo and rec.get("html_url"):
            try:
                self.gh.close_issue(self.repo["full_name"], n, note)
            except Exception as e:
                self.gh_errors.append(redact(e))
        name = f"issues/{n:04d}.md"
        p = self.dir / name
        text = p.read_text(encoding="utf-8") if p.exists() else f"# #{n}\n\nState: open\n"
        self.write(name, text.replace("State: open", "State: closed", 1) + f"\nClosed {_now()}: {note}\n")
        if rec:
            self._keep_issue(n, rec | {"state": "closed", "closed": _now()})

    def rule_issues(self, mold, version) -> list[dict]:
        """One issue per rule of the mold, so that every requirement has its own thread; a rule that already has one gets a comment when a
        change alters it. Kept in .harness/rules.json, so that a restart opens none twice."""
        p = self.dir / ".harness" / "rules.json"
        have = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
        changed = {str(x) for x in mold.get("changed_rules") or []}
        out = []
        for r in mold["rules"]:
            rid = str(r["id"])
            text = f"{r.get('text')}\n\nSource: {r.get('source')}. Default: {'yes' if r.get('default') else 'no'}. Why: {r.get('why') or '-'}"
            if rid in have:
                if rid in changed:
                    self.comment(have[rid], f"Changed in {version}: {text}")
                    out.append({"rule": rid, "number": have[rid], "url": self.issue_url(have[rid]), "action": "commented"})
                continue
            n = self.issue(f"{rid}: {str(r.get('text'))[:90]}", f"Requirement {rid} of mold {version}.\n\n{text}",
                           labels=["rule"] + (["default"] if r.get("default") else []))
            have[rid] = n
            out.append({"rule": rid, "number": n, "url": self.issue_url(n), "action": "opened"})
            if self.gh and self.repo:
                time.sleep(0.3)  # GitHub limits how fast one identity may create content
        self.write(".harness/rules.json", json.dumps(have, indent=1))
        return out

    def settle_rules(self, coverage: dict, version) -> list[dict]:
        """At a release: a rule with a passing check is closed, naming the checks; a rule without one stays open and says so."""
        p = self.dir / ".harness" / "rules.json"
        have = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
        state = self._issues()
        out = []
        for rid, n in have.items():
            row = (coverage.get("rules") or {}).get(rid)
            if row is None:
                continue
            if row["checks"] and (state.get(str(n)) or {}).get("state") != "closed":
                self.close(n, f"Covered in {version} by checks {', '.join(row['checks'])}.")
                out.append({"rule": rid, "number": n, "action": "closed"})
            elif not row["checks"]:
                self.comment(n, f"Released in {version} with no check on this rule: {row.get('reason') or 'none written'}.")
                out.append({"rule": rid, "number": n, "action": "left open: no check"})
        return out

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
