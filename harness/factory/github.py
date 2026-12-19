"""The harness's own GitHub identity: it creates each product repository and its issues through the GitHub REST API.

The token comes from HARNESS_GITHUB_TOKEN (else GH_TOKEN). It is never logged, never put in a URL that is written anywhere, and
never handed to git on the command line: git gets it as an http.extraheader through GIT_CONFIG_* environment variables.
With no token every call is a no-op that says why (`GitHub.ready` is False), so a run without one still builds, tests and serves;
the repository is then a local git folder only and the ledger says so.

Owner: HARNESS_GITHUB_OWNER, else the account the token belongs to (GET /user). HARNESS_GITHUB_ORG=1 creates under an organisation.
Tests hand in `send`, a fake of the HTTP call.
"""
from __future__ import annotations

import base64
import json
import os
import re
import time
import urllib.error
import urllib.request

API = "https://api.github.com"
SECRET = re.compile(r"(gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|x-access-token:[^@\s]+)")


def token_from_env() -> str | None:
    return os.environ.get("HARNESS_GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or None


def redact(text) -> str:
    return SECRET.sub("<token>", str(text))


class GitHubError(RuntimeError):
    def __init__(self, status, message):
        super().__init__(f"GitHub {status}: {redact(message)[:300]}")
        self.status = status


def _urllib_send(method, url, headers, body):
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            raw = r.read()
            return r.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw) if raw else {}
        except ValueError:
            return e.code, {"message": raw[:300].decode("utf-8", "replace")}


class GitHub:
    def __init__(self, token: str | None = None, owner: str | None = None, send=None, api: str = API):
        self._token = token if token is not None else token_from_env()
        self._owner = owner or os.environ.get("HARNESS_GITHUB_OWNER") or None
        self.org = os.environ.get("HARNESS_GITHUB_ORG") == "1"
        self.send = send or _urllib_send
        self.api = api.rstrip("/")
        self.calls: list[dict] = []  # method, path, status, at: what the ledger may show (no token, no body)

    @property
    def ready(self) -> bool:
        return bool(self._token)

    def _call(self, method, path, body=None, ok=(200, 201)):
        if not self.ready:
            raise GitHubError(0, "no token: set HARNESS_GITHUB_TOKEN")
        headers = {"Authorization": f"Bearer {self._token}", "Accept": "application/vnd.github+json",
                   "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "verified-delivery-harness"}
        data = json.dumps(body).encode() if body is not None else None
        if data:
            headers["Content-Type"] = "application/json"
        status, got = self.send(method, f"{self.api}{path}", headers, data)
        self.calls.append({"method": method, "path": path, "status": status, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
        if status not in ok:
            raise GitHubError(status, (got or {}).get("message", ""))
        return status, got

    def owner(self) -> str:
        if not self._owner:
            _, me = self._call("GET", "/user")
            self._owner = me["login"]
        return self._owner

    def ensure_repo(self, name: str, description: str = "", private: bool = True) -> dict:
        """The product's repository, created if it is not there yet. Returns html_url, clone_url, created (did this call create it)."""
        owner = self.owner()
        status, got = self._call("GET", f"/repos/{owner}/{name}", ok=(200, 404))
        created = status == 404
        if created:
            path = f"/orgs/{owner}/repos" if self.org else "/user/repos"
            _, got = self._call("POST", path, {"name": name, "description": description[:300], "private": private,
                                               "has_issues": True, "auto_init": False})
        return {"full_name": got.get("full_name") or f"{owner}/{name}", "html_url": got.get("html_url") or f"https://github.com/{owner}/{name}",
                "clone_url": got.get("clone_url") or f"https://github.com/{owner}/{name}.git", "created": created,
                "private": got.get("private", private), "created_at": got.get("created_at")}

    def open_issue(self, full_name: str, title: str, body: str, labels=()) -> dict:
        _, got = self._call("POST", f"/repos/{full_name}/issues", {"title": title[:250], "body": body[:60000], "labels": list(labels)})
        return {"number": got["number"], "html_url": got.get("html_url")}

    def comment(self, full_name: str, number: int, body: str) -> dict:
        _, got = self._call("POST", f"/repos/{full_name}/issues/{number}/comments", {"body": body[:60000]})
        return {"html_url": got.get("html_url")}

    def close_issue(self, full_name: str, number: int, note: str) -> dict:
        self.comment(full_name, number, note)
        _, got = self._call("PATCH", f"/repos/{full_name}/issues/{number}", {"state": "closed", "state_reason": "completed"})
        return {"number": number, "html_url": got.get("html_url"), "state": got.get("state", "closed")}

    def git_env(self) -> dict:
        """What git needs to push as the harness, as environment variables: the token stays out of argv and of the remote URL."""
        if not self.ready:
            return {}
        basic = base64.b64encode(f"x-access-token:{self._token}".encode()).decode()
        return {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
                "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {basic}"}
