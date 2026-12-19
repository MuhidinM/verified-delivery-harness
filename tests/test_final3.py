"""Final 3 code gaps: the harness's own GitHub identity (repos and issues), rule coverage, money checks run more than once,
planted bugs that a waived check cannot catch, and molds whose every rule and step says where it came from."""
import asyncio
import json
import os
import subprocess

from harness.factory import coverage, discovery, gate, mutants
from harness.factory.github import GitHub, redact
from harness.factory.home import Home
from harness.factory.targets import Reader
from tests.test_factory import CASES, GOOD, MOLD, TOOLS

TOKEN = "ghp_" + "x" * 36


class FakeAPI:
    """GitHub's REST API, as far as the harness uses it."""

    def __init__(self, have=()):
        self.repos = {f"bot/{n}": {"full_name": f"bot/{n}", "html_url": f"https://github.com/bot/{n}", "clone_url": f"https://github.com/bot/{n}.git"}
                      for n in have}
        self.issues, self.seen = {}, []

    def __call__(self, method, url, headers, body):
        assert headers["Authorization"] == f"Bearer {TOKEN}"
        path = url.split("api.github.com", 1)[1]
        data = json.loads(body) if body else {}
        self.seen.append((method, path, data))
        if method == "GET" and path == "/user":
            return 200, {"login": "bot"}
        if method == "GET" and path.startswith("/repos/"):
            name = path[len("/repos/"):]
            return (200, self.repos[name]) if name in self.repos else (404, {"message": "Not Found"})
        if method == "POST" and path == "/user/repos":
            r = {"full_name": f"bot/{data['name']}", "html_url": f"https://github.com/bot/{data['name']}", "clone_url": f"https://github.com/bot/{data['name']}.git",
                 "private": data["private"], "created_at": "2026-12-19T10:00:00Z"}
            self.repos[r["full_name"]] = r
            return 201, r
        if method == "POST" and path.endswith("/issues"):
            n = len(self.issues) + 1
            self.issues[n] = data | {"state": "open", "comments": []}
            return 201, {"number": n, "html_url": f"https://github.com/{path.split('/')[2]}/{path.split('/')[3]}/issues/{n}"}
        if method == "POST" and path.endswith("/comments"):
            self.issues[int(path.split("/")[-2])]["comments"].append(data["body"])
            return 201, {"html_url": "c"}
        if method == "PATCH":
            self.issues[int(path.split("/")[-1])]["state"] = data["state"]
            return 200, {"state": data["state"], "html_url": "i"}
        return 404, {"message": "?"}


def test_the_harness_creates_a_missing_repo_and_finds_an_existing_one():
    api = FakeAPI(have=["old"])
    gh = GitHub(TOKEN, send=api)
    new = gh.ensure_repo("larkspur-pantry", "built by the harness")
    assert new["created"] and new["html_url"] == "https://github.com/bot/larkspur-pantry" and api.repos["bot/larkspur-pantry"]["private"]
    assert not gh.ensure_repo("old")["created"]
    assert ("POST", "/user/repos") in [(m, p) for m, p, _ in api.seen]
    assert TOKEN not in json.dumps(gh.calls)  # what the ledger may show holds no token


def test_no_token_means_local_git_only_and_nothing_breaks(tmp_path, monkeypatch):
    monkeypatch.delenv("HARNESS_GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    gh = GitHub()
    assert not gh.ready and gh.git_env() == {}
    h = Home(tmp_path / "p", gh=gh)
    assert "skipped" in h.connect("p", "x")
    n = h.issue("Build p 1.0.0", "body")
    assert n == 1 and (tmp_path / "p" / "issues" / "0001.md").exists() and h.issue_url(n) is None
    h.close(n, "released")
    assert "State: closed" in (tmp_path / "p" / "issues" / "0001.md").read_text(encoding="utf-8")


def test_issues_are_github_issues_opened_and_closed_under_the_harness(tmp_path):
    api = FakeAPI()
    h = Home(tmp_path / "p", gh=GitHub(TOKEN, send=api))
    rec = h.connect("p", "desc")
    assert rec["created"] and h.remote == "https://github.com/bot/p.git" and TOKEN not in h.remote
    n = h.issue("Build p 1.0.0", "the request", ("release",))
    assert h.issue_url(n) == "https://github.com/bot/p/issues/1" and api.issues[1]["labels"] == ["release"]
    mold = {"rules": [{"id": "R1", "text": "Refund above 100 needs approval", "source": "q2", "why": "ann", "default": False},
                      {"id": "D1", "text": "Declined: nothing moves", "source": "default", "why": "nobody said", "default": True}]}
    opened = h.rule_issues(mold, "1.0.0")
    assert [x["rule"] for x in opened] == ["R1", "D1"] and api.issues[3]["labels"] == ["rule", "default"]
    assert h.rule_issues(mold, "1.0.0") == []  # a restart opens none twice
    cov = coverage.build(mold | {"rules": mold["rules"]}, [{"id": "C1", "rules": ["R1"]}], "1.0.0")
    settled = h.settle_rules(cov, "1.0.0")
    assert {"rule": "R1", "number": 2, "action": "closed"} in settled and api.issues[2]["state"] == "closed"
    assert api.issues[3]["state"] == "open" and "no check" in api.issues[3]["comments"][-1]
    h.close(n, "released as 1.0.0")
    assert api.issues[1]["state"] == "closed" and api.issues[1]["comments"] == ["released as 1.0.0"]


def test_commits_are_authored_by_the_harness_and_the_token_stays_out_of_argv(tmp_path):
    gh = GitHub(TOKEN, send=FakeAPI())
    env = gh.git_env()
    assert env["GIT_CONFIG_KEY_0"] == "http.https://github.com/.extraheader" and TOKEN not in json.dumps(env)  # base64, in env only
    h = Home(tmp_path / "p")
    h.write("a.txt", "x")
    h.commit(1, "first", "o1", "r1")
    author = subprocess.run(["git", "log", "-1", "--format=%an <%ae>|%s"], cwd=tmp_path / "p", capture_output=True, text=True).stdout.strip()
    assert author.startswith("verified-delivery-harness[bot]") and author.endswith("|#1 first")
    assert redact(f"fatal: https://x-access-token:{TOKEN}@github.com") == "fatal: https://<token>@github.com"


def test_coverage_names_every_rule_and_the_money_rules_without_a_check():
    mold = {"rules": [{"id": "R1", "text": "A refund of 300.00 or more needs approval"}, {"id": "R9", "text": "Cancel twice: say it is cancelled"},
                      {"id": "R10", "text": "A skipped box is not charged"}, {"id": "R2", "text": "Reply politely"}]}
    cases = [{"id": "C1", "rules": ["R2"]}, {"id": "C2", "rules": ["R1"]}]
    struck = [{"type": "struck", "version": "1.0.0", "case": {"id": "C7", "rules": ["R9"]}}]
    cov = coverage.build(mold, cases, "1.0.0", waived=[{"check": "C2"}], struck=struck)
    assert cov["uncovered"] == ["R1", "R9", "R10"] and cov["money_uncovered"] == ["R1", "R10"]
    assert cov["rules"]["R1"]["reason"].startswith("only waived") and "C7" in cov["rules"]["R9"]["reason"]
    assert "| R10 | yes | NONE |" in coverage.table(cov)


FLAKY = GOOD.replace("def handle(event, ctx):\n    p = event[\"payload\"]",
                     "N = [0]\ndef handle(event, ctx):\n    p = event[\"payload\"]\n    N[0] += event[\"kind\"] == \"cancel\"").replace(
    'amount=b["paid"])\n    return {"status": "handled", "summary": "refunded"}', 'amount=b["paid"] + (N[0] == 3))\n    return {"status": "handled", "summary": "refunded"}')


def test_a_money_check_passes_only_if_it_passes_every_run(tmp_path):
    assert FLAKY != GOOD
    (tmp_path / "app.py").write_text(FLAKY, encoding="utf-8")
    one = [CASES[0]]
    g = asyncio.run(gate.run_gate(tmp_path, one, TOOLS, Reader(None), {}, MOLD["tool_class"]))
    assert not g["ok"] and g["money_repeats"]["flaky"] == ["C1"] and "failed on run 2 of 3" in str(g["failed"][0]["fails"])
    once = asyncio.run(gate.run_gate(tmp_path, one, TOOLS, Reader(None), {}, MOLD["tool_class"], money_runs=1))
    assert once["ok"]  # what a single run would have let through
    (tmp_path / "app.py").write_text(GOOD, encoding="utf-8")
    g = asyncio.run(gate.run_gate(tmp_path, CASES, TOOLS, Reader(None), {}, MOLD["tool_class"]))
    assert g["ok"] and set(g["money_repeats"]["checks"]) >= {"C1", "C3"} and all(r.get("passed_every_run", True) for r in g["results"])


def test_a_waived_check_catches_no_planted_bug(tmp_path):
    ids = [c["id"] for c in CASES]
    m = asyncio.run(mutants.measure(GOOD, tmp_path, CASES, TOOLS, Reader(None), {}, MOLD["tool_class"], exclude=ids))
    assert m["caught"] == 0 and m["excluded_as_waived"] == sorted(ids)


# ------------------------------------------------------------ the mold: sources, defaults and reasons
def _d(qa=2):
    d = discovery.Discovery.__new__(discovery.Discovery)
    d.fw = type("FW", (), {"tools": {}})()
    d.qa = [{"person": "ann", "question": "q", "answer": "a"}] * qa
    return d


def test_a_corrected_rule_keeps_its_source_and_reason():
    d = _d()
    m = {"rules": [{"id": "R3", "text": "old", "source": "q2", "why": "ann said", "default": False}], "work": [{"kind": "k"}], "tool_class": {}}
    out = d._merged(m, {"rules": [{"id": "R3", "text": "new"}, {"id": "D1", "text": "added", "why": "a gap"}]}, "default")
    r3, d1 = out["rules"]
    assert (r3["source"], r3["why"], r3["default"]) == ("q2", "ann said", False) and (d1["source"], d1["default"]) == ("default", True)


def test_a_rule_without_a_source_or_a_reason_is_sent_back():
    d = _d()
    for bad, want in (({"id": "R1", "text": "x", "why": "y"}, "a source"), ({"id": "R1", "text": "x", "source": "q9", "why": "y"}, "a source"),
                      ({"id": "R1", "text": "x", "source": "q1"}, "a why")):
        try:
            d._check_mold({"rules": [bad], "work": [{"kind": "k"}]})
            raise AssertionError("accepted")
        except ValueError as e:
            assert want in str(e)


def test_every_review_finding_gets_a_decision_and_steps_name_their_source():
    gaps = ["the 7-day contact window is in no rule", "R3 should say 50 is free"]
    m = {"product": "p", "rules": [{"id": "R3", "text": "free from 50", "source": "q1", "why": "ann", "default": False}],
         "work": [{"kind": "approval.decided", "steps": ["Refund the plan [R3]", "If declined: set pending and tell a person [default: nobody said; moves no money]",
                                                         "Close the ticket"]}]}
    m["review"] = discovery._review_record(gaps, {"decisions": [{"problem": 2, "rule": "R3", "why": "ann said so"}]}, m)
    assert m["review"][0] == {"finding": gaps[0], "rule": None, "adopted": False, "why": "the mold writer gave no decision on it"}
    assert m["review"][1]["adopted"] and m["review"][1]["rule"] == "R3"
    md = discovery.mold_md(m, "1.0.0", "o1")
    assert "1. Refund the plan (source: R3)" in md and "(**DEFAULT** source: default: nobody said; moves no money)" in md
    assert "| 1 | the 7-day contact window is in no rule | not adopted |" in md and "1 work step(s) above carry no source" in md


def test_github_token_is_read_from_env_in_order(monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "b")
    monkeypatch.setenv("HARNESS_GITHUB_TOKEN", "a")
    assert GitHub()._token == "a"
    monkeypatch.delenv("HARNESS_GITHUB_TOKEN")
    assert GitHub()._token == "b"
    assert os.environ.get("HARNESS_GITHUB_TOKEN") is None


# ------------------------------------------------------------ importing a run
def _state(tmp_path, when="2026-12-19 12:00:00", sha="abc123def456"):
    import sqlite3
    s = tmp_path / "state-dir"
    rid = "01a28dfc-e488-723e-b419-2a2d820c7f60"
    (s / "ledger").mkdir(parents=True)
    (s / "ledger" / "p.jsonl").write_text(json.dumps({"stage": "deploy", "release_commit": sha + "0" * 28, "run_id": None, "seconds": 1}) + "\n"
                                          + json.dumps({"stage": "build", "note": "key " + "nvapi" + "-ABCDEFGHIJKLMNOP"}) + "\n", encoding="utf-8")
    (s / "conversations").mkdir()
    (s / "conversations" / "o1.jsonl").write_text('{"type": "qa", "answer": "secret ' + "whsec" + '_abcdefghijkl"}\n', encoding="utf-8")
    (s / "products" / "p").mkdir(parents=True)
    (s / "products" / "p" / "mold.md").write_text("# Mold\n", encoding="utf-8")
    (s / "deliveries" / rid).mkdir(parents=True)
    rows = [{"request_id": "r1", "status": "deferred", "served_by_version": "1.0.0", "at": "t1"},
            {"request_id": "r1", "status": "handled", "served_by_version": "1.0.0", "at": "t2", "note": "completed after deferred answer"},
            {"request_id": "r2", "status": "handled", "served_by_version": "1.1.0", "at": "t3"}]
    (s / "deliveries" / rid / "deliveries.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    (s / "RELEASES.md").write_text(f"# Releases\n\n| a | b | c | d | e | f | g |\n|---|\n| {when} | p | 1.0.0 | `{sha}` | {rid} | o1 | 3 of 3 checks pass |\n",
                                   encoding="utf-8")
    (s / "state").mkdir()
    con = sqlite3.connect(s / "state" / "harness.db")
    con.execute("create table orders (id text, data text)")
    con.execute("insert into orders values ('o1', '{\"api_token\": \"zzz\", \"n\": 1}')")
    con.commit()
    con.close()
    return s, rid


def test_import_run_copies_tags_redacts_and_checks(tmp_path):
    from scripts import import_run
    s, rid = _state(tmp_path)
    root = tmp_path / "repo"
    root.mkdir()
    assert import_run.main([str(s), "larkspur-2", "--root", str(root)]) == 0
    assert import_run.main([str(s), "larkspur-2", "--root", str(root)]) == 0  # a second import replaces, never doubles
    led = [json.loads(x) for x in (root / "ledger" / "p.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(led) == 2 and all(r["run_label"] == "larkspur-2" and r["run_id"] == rid for r in led)
    text = "".join(p.read_text(encoding="utf-8") for p in root.rglob("*") if p.is_file() and p.suffix in (".json", ".jsonl", ".md"))
    assert "nvapi-" not in text and "whsec_" not in text and "zzz" not in text
    summ = json.loads((root / "deliveries" / rid / "summary.json").read_text(encoding="utf-8"))
    assert summ["request_ids"] == 2 and summ["deliveries"][0]["answered_status"] == "deferred" and summ["deliveries"][0]["final_status"] == "handled"
    assert summ["by_version"] == {"1.0.0": 1, "1.1.0": 1}
    rel = (root / "RELEASES.md").read_text(encoding="utf-8")
    assert rel.count("[graded: larkspur-2]") == 1 and (root / "molds" / "p" / "larkspur-2" / "mold.md").exists()
    assert (root / "conversations" / "larkspur-2-o1.jsonl").exists()
    assert json.loads((root / "runs" / "larkspur-2" / "import-check.json").read_text())["releases"][0]["in_ledger"]


def test_import_run_refuses_an_early_friday_release_and_an_unmatched_commit(tmp_path):
    from scripts import import_run
    s, _ = _state(tmp_path, when="2026-12-18 05:59:00")
    (s / "ledger" / "p.jsonl").write_text(json.dumps({"stage": "deploy", "release_commit": "fff"}) + "\n", encoding="utf-8")
    root = tmp_path / "repo"
    root.mkdir()
    assert import_run.main([str(s), "x", "--root", str(root)]) == 1
    probs = json.loads((root / "runs" / "x" / "import-check.json").read_text())["problems"]
    assert any("before Friday" in p for p in probs) and any("matches no ledger" in p for p in probs)


def test_the_factory_creates_the_repo_once_and_writes_a_ledger_line(tmp_path, monkeypatch):
    from harness.factory.factory import Factory
    monkeypatch.delenv("SIMHOURS_GIT_REMOTE", raising=False)
    monkeypatch.delenv("PRODUCT_GIT_REMOTE", raising=False)
    f = Factory.__new__(Factory)
    f.data, f.repos, lines = tmp_path, {}, []
    api = FakeAPI()
    f.gh = GitHub(TOKEN, send=api)
    f.ledger = lambda product, order, stage, outcome, t0, **x: lines.append((stage, outcome, x))
    order = {"order_id": "o1", "run_id": "r1", "client_name": "Larkspur"}
    home = f._home("larkspur-pantry")
    asyncio.run(f._connect(order, "larkspur-pantry", home))
    asyncio.run(f._connect(order, "larkspur-pantry", f._home("larkspur-pantry")))  # known now: no second call
    assert [(s, o) for s, o, _ in lines] == [("create-repo", "created")] and lines[0][2]["repo_url"] == "https://github.com/bot/larkspur-pantry"
    assert f.repo_url("larkspur-pantry") == "https://github.com/bot/larkspur-pantry" and TOKEN not in json.dumps(lines)
    asyncio.run(f._open_rule_issues(order, "larkspur-pantry", f._home("larkspur-pantry"),
                                    {"rules": [{"id": "R1", "text": "x", "source": "q1", "why": "y", "default": False}]}, "1.0.0"))
    assert lines[-1][0] == "open-issues" and lines[-1][2]["issues"][0]["url"].endswith("/issues/1")
