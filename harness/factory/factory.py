"""The stage loop for any client: discover -> mold -> build <-> gate -> release, and the same for a change while live."""
from __future__ import annotations

import asyncio
import datetime as dt
import inspect
import json
import os
import re
import shutil
import time
from pathlib import Path

from ..world import CURRENT_REQUEST
from . import builder, coverage, floor, mutants
from .floor import signature as reply_signature
from .desks import DESK_MARK, desk_code, desk_source  # _release has a parameter named floor
from .discovery import Discovery, _shape, mold_md
from .examiner import Examiner
from .gate import crashed, run_gate, verdicts
from .github import GitHub
from .home import Home
from .llm import LLM, BudgetSpent, LLMError
from .process import AppError
from .product import ProductApp, shapes
from .targets import Reader

EVENTS = """Events that come back from the services have these shapes (seen in an earlier run; other kinds are described by the client):
approval.decided: {"approval_id": "ap_1", "decision": "approved" | "rejected", "by": "tomas", "amount": 41200, "subject": "TK-102", "event_id": "..."}
refund.settled: {"refund_id": "rf_1", "order_id": "HO-131", "amount": 1600, "status": "settled", "event_id": "..."}: usually nothing to do."""

NEW_MINUTES = float(os.environ.get("BUILD_MINUTES", "90"))
# Larkspur run 1: LK-21 came 84 s after the change order and LK-25 at about 3.6 min, while rehearsals took 5.7-12 min to go live.
# So a change is gated on the checks we already hold, released, and checked with new ones afterwards (a x.y.1 if they fail).
CHANGE_MINUTES = float(os.environ.get("CHANGE_MINUTES", "4"))
CHANGE_CHECKS_S = float(os.environ.get("CHANGE_CHECKS_SECONDS", "150"))  # for writing new checks; they now run after the release
CHANGE_AGAIN_S = float(os.environ.get("CHANGE_AGAIN_SECONDS", "60"))  # for working out again the old checks on altered rules, before it
CHANGE_FIX_MINUTES = float(os.environ.get("CHANGE_FIX_MINUTES", "9"))  # for a x.y.1 when the new checks fail on the released x.y.0
EXPLORE_SHARE = float(os.environ.get("EXPLORE_SHARE", "0.1"))  # of the time before the first release, for practice calls
CHANGE_ASK = os.environ.get("CHANGE_ASK") == "1"  # no interview by default: the client is waiting, and run 1's world did not answer
SHIFT_MINUTES = float(os.environ.get("SHIFT_MINUTES", "50"))  # kept free between the first release and the end of the order's tokens
# when time is up and the only versions with nothing unsafe crash or fail the practice record: this long to repair one, past the deadline
REPAIR_S = float(os.environ.get("REPAIR_SECONDS", "300"))
REPAIR_CHANGE_S = float(os.environ.get("REPAIR_CHANGE_SECONDS", "90"))
# Larkspur run 2: the r3 fix began with 6 min left, thought for 763 s and put the build 6.5 min past its deadline. A fix call gets at most the
# time left minus one gate round; none starts with less than FIX_LEAST_S left, and none thinks with less than THINK_LEAST_S
GATE_S = float(os.environ.get("GATE_SECONDS", "120"))
FIX_LEAST_S = float(os.environ.get("FIX_LEAST_SECONDS", "150"))
THINK_LEAST_S = float(os.environ.get("THINK_LEAST_SECONDS", "480"))
# no model call of a first build may run past the deadline plus the repair and its gate: then the safe floor goes out in time
MODEL_GRACE_S = float(os.environ.get("MODEL_GRACE_SECONDS", "240"))


def slug(text) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(text or "client").lower()).strip("-")[:40] or "client"


# Real replies from earlier runs (scripts/seen_replies.py writes it). The image leaves runs/ and deliveries/ out, so they travel here.
# Larkspur run 1: practice never returned an order, the checks and the builder guessed a flat one, and live the app read 0 from {"order": {...}}
SEEN = Path(__file__).with_name("seen_replies.json")


def _sample_key(reply) -> str:
    """One sample of each shape; refusals by their text, without the replayed flag that differs between two of the same."""
    if isinstance(reply, dict) and "refused" in reply:
        return "refused:" + re.sub(r'"replayed": \w+, ', "", str(reply["refused"]))
    return _shape(reply)


def real_replies(files, per_tool=8, refused=True) -> dict:
    """Samples (args, reply) from world_calls.jsonl records, as discovery keeps its own: a call that worked gives its reply, one the world
    turned down for good gives {"refused": the error}; outages and timeouts give nothing. At most per_tool for a tool, one of each shape,
    those that worked first."""
    good: dict[str, list] = {}
    bad: dict[str, list] = {}
    for f in files:
        try:
            lines = Path(f).read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if not isinstance(r, dict) or r.get("op") != "call" or not r.get("tool"):
                continue
            args = {k: v for k, v in (r.get("args") or {}).items() if k != "idempotency_key"}
            if "result" in r:
                good.setdefault(r["tool"], []).append((args, r["result"]))
            elif refused and r.get("error") and r.get("transient") is False:
                bad.setdefault(r["tool"], []).append((args, {"refused": str(r["error"])[:400]}))
    out: dict[str, list] = {}
    for tool in sorted(set(good) | set(bad)):
        seen, keep = set(), []
        for args, reply in good.get(tool, []) + bad.get(tool, []):
            k = _sample_key(reply)
            if k not in seen and len(keep) < per_tool:
                seen.add(k)
                keep.append((args, reply))
        out[tool] = keep
    return out


def world_tools(f) -> list[str]:
    """The services of the world a world_calls.jsonl was written in (its tools/list record); else the tools it called."""
    called = []
    try:
        lines = Path(f).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    for line in lines:
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if isinstance(r, dict) and r.get("op") == "tools/list" and isinstance(r.get("names"), list):
            return sorted(r["names"])
        if isinstance(r, dict) and r.get("op") == "call" and r.get("tool") and r["tool"] not in called:
            called.append(r["tool"])
    return sorted(called)


def load_seen(tools=None, path=SEEN) -> dict:
    """The shipped samples of the worlds that are this one: 4 in 5 of a recorded world's services are among ours (tools None: all).
    Halden's world has a helpdesk_get_ticket and a payments_refund too, of other shapes, and its runs sit under runs/ next to Larkspur's:
    a Larkspur ticket is no example for Halden, nor the other way round."""
    try:
        got = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    # {"worlds": [{"tools", "samples"}]}; a plain {tool: samples} counts as one world made of the tools it holds
    worlds = got.get("worlds") if isinstance(got, dict) and "worlds" in got else [{"tools": list(got or {}), "samples": got}]
    mine = None if tools is None else set(tools)
    out: dict[str, list] = {}
    for w in worlds if isinstance(worlds, list) else []:
        try:
            names, samples = set(w["tools"]), {k: [tuple(x) for x in v] for k, v in w["samples"].items()}
        except (KeyError, TypeError, AttributeError, ValueError):
            continue
        if names and (mine is None or 5 * len(names & mine) >= 4 * len(names)):
            for k, v in samples.items():
                out.setdefault(k, []).extend(v)  # with_samples keeps one of each shape
    return out


def with_samples(samples, more, tools) -> dict:
    """samples, and behind them the samples in more of the tools this world has, each of a shape not yet among them."""
    out = {k: list(v) for k, v in (samples or {}).items()}
    for tool, got in (more or {}).items():
        if tool not in tools:
            continue
        have = out.setdefault(tool, [])
        seen = {_sample_key(r) for _, r in have}
        for args, reply in got:
            if _sample_key(reply) not in seen:
                seen.add(_sample_key(reply))
                have.append((args, reply))
    return out


class Factory:
    def __init__(self, store, router, ctx, data: Path, ledger, report):
        self.store, self.router, self.ctx, self.data = store, router, ctx, Path(data)
        self.ledger, self.report = ledger, report  # ledger(product, order, stage, outcome, t0, **x); report(fw, tool, args)
        self.llm = LLM(share=0.8)  # the last fifth of a budget is for customers' texts; a first build stops at 55%, so that a change can follow
        self.live_llm = LLM(record=self._traffic, meter=self.llm.meter)  # reading customers' text: counted per delivery, not per stage
        self.cache = {}
        self.crashes: dict[str, set] = {}  # version -> deliveries it crashed on since it last finished one
        self.one = asyncio.Lock()  # one order at a time: two changes at once would write the same files
        self.limits = {"max_effects": int(os.environ.get("MAX_EFFECTS", "2000"))}
        self.gh = GitHub()  # the harness's own GitHub identity; not ready (no token) means local git folders only
        self.repos: dict[str, dict] = {}  # product -> its GitHub repository, once found or created

    # ------------------------------------------------------------ paths and records
    def _checks_dir(self, product) -> Path:
        return self.data / "checks" / product

    def _log(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)

        def write(rec):
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **rec}, default=str) + "\n")
        return write

    def _traffic(self, rec):
        run = self.store.get("run_id") or "no-run"
        self._log(self.data / "deliveries" / run / "model_calls.jsonl")({"request_id": CURRENT_REQUEST.get(), **rec})

    def _stage(self, order, product, name, state):
        """One ledger line per stage run, with the model calls made during it."""
        f = self

        class Stage:
            async def __aenter__(s):
                s.t0, s.calls, s.extra, s.outcome = time.time(), [], {}, "ok"
                trace = f._log(f.data / "ledger" / "model-calls.jsonl")

                def note(rec):
                    s.calls.append(rec)
                    trace({"product": product, "order_id": order["order_id"], "stage": name, **rec})
                s.old, f.llm.record = f.llm.record, note
                # a live order stays live: after a change goes out, its new checks and any x.y.1 run as stages too, and order_status
                # must not fall back to "testing" while the change serves traffic
                live = (f.store.order(order["order_id"]) or {}).get("state") == "live"
                f.store.set_order(order["order_id"], state=None if live else state, stage=name)
                return s

            async def __aexit__(s, et, e, tb):
                f.llm.record = s.old
                used = {}
                for c in s.calls:
                    k = used.setdefault(c["model"], {"calls": 0, "failed": 0, "cancelled": 0, "tokens_in": 0, "tokens_out": 0, "seconds": 0.0})
                    k["calls"] += 1
                    k["failed"] += c["outcome"] == "error"
                    k["cancelled"] += c["outcome"] == "cancelled"
                    for x in ("tokens_in", "tokens_out"):
                        k[x] += c[x]
                    k["seconds"] = round(k["seconds"] + c["seconds"], 2)
                f.ledger(product, order["order_id"], name, s.outcome if et is None else f"error: {e}"[:300], s.t0,
                         harness="factory", model=", ".join(used) or "none", models=used,
                         tokens=sum(k["tokens_in"] + k["tokens_out"] for k in used.values()),
                         cost_usd=round(sum(c.get("usd") or 0 for c in s.calls), 6), run_id=order.get("run_id"), **s.extra)
                return False
        return Stage()

    def _home(self, product) -> Home:
        base = os.environ.get("SIMHOURS_GIT_REMOTE") or os.environ.get("PRODUCT_GIT_REMOTE")
        home = Home(self.data / "products" / product, f"{base.rstrip('/')}/{product}.git" if base else None,
                    gh=None if os.environ.get("SIMHOURS_GIT_REMOTE") else self.gh)  # a sandbox's own git remote wins
        if home.gh and self.repos.get(product, {}).get("clone_url"):
            home.repo, home.remote = self.repos[product], self.repos[product]["clone_url"]
        return home

    @staticmethod
    def repo_name(product) -> str:
        return f"{product}{os.environ.get('PRODUCT_REPO_SUFFIX', '')}"

    async def _connect(self, order, product, home: Home):
        """Create (or find) the product's repository under the harness's identity, once per product; one ledger line says which."""
        if not home.gh or home.repo:
            return
        t0 = time.time()
        got = await asyncio.to_thread(home.connect, self.repo_name(product),
                                      f"{product}: built and released by the verified delivery harness for {order.get('client_name') or 'its client'}")
        if home.repo:
            self.repos[product] = home.repo
        outcome = ("created" if got.get("created") else "found, already there") if home.repo else (got.get("error") or got.get("skipped"))
        self.ledger(product, order["order_id"], "create-repo", outcome, t0, harness="factory", run_id=order.get("run_id"),
                    repo_url=got.get("html_url"), created=got.get("created"), created_at=got.get("created_at"),
                    api_calls=[f"{c['method']} {c['path']} {c['status']}" for c in self.gh.calls[-3:]])

    async def _open_rule_issues(self, order, product, home: Home, mold, version):
        t0 = time.time()
        got = await asyncio.to_thread(home.rule_issues, mold, version)
        if got:
            self.ledger(product, order["order_id"], "open-issues", f"{sum(x['action'] == 'opened' for x in got)} opened, "
                        f"{sum(x['action'] == 'commented' for x in got)} commented", t0, harness="factory", run_id=order.get("run_id"),
                        version=version, issues=got, errors=home.gh_errors[-3:])

    def repo_url(self, product) -> str:
        if self.repos.get(product, {}).get("html_url"):
            return self.repos[product]["html_url"]
        base = os.environ.get("PRODUCT_REPO_URL") or os.environ.get("SIMHOURS_GIT_REMOTE")
        base = re.sub(r"//[^/@]*@", "//", base) if base else None  # never publish a credential
        return f"{base.rstrip('/')}/{product}" if base else self.ctx["repo_url"]

    # ------------------------------------------------------------ new product
    async def new_product(self, order, fw, view, people):
        """Never ends with nothing live: when no model-built version may go live (gate closed, repair failed, deadline passed, model
        service down), the safe floor is released instead (floor.py). Larkspur run 2 ended in order.failed and served nothing all shift."""
        oid = order.get("order_id")
        had, live = self.store.get(f"release:{oid}"), getattr(self.router, "live", None)
        try:
            return await self._new_product(order, fw, view, people)
        except Exception as e:
            if self.store.get(f"release:{oid}") != had or getattr(self.router, "live", None) != live:
                # the built version went live and what failed came after the switch (the report): never put the floor over it
                raise
            why = f"{type(e).__name__}: {e}"[:400]
            self.store.event("build.failed_floor_next", order_id=order.get("order_id"), error=why)
            return await self._release_floor(order, order["product_id"], fw, why, "1.0.0", "mark_build_complete")
        finally:
            self.llm.until = None

    def _fix_time(self, deadline) -> float | None:
        """Seconds a fix call may take: what is left before the deadline, less one gate round, at most 300. None: start none."""
        left = deadline - time.time()
        if left < FIX_LEAST_S:
            return None
        return max(60.0, min(300.0, left - GATE_S))

    async def _release_floor(self, order, product, fw, why, version, tell, request=None):
        """Releases the safe floor as `version`: a hand-over desk with no model behind it, marked as such in RELEASE.md, the ledger and the
        release notes (RELEASES.md)."""
        t0, oid = time.time(), order["order_id"]
        have = self._load(product)
        tools = dict(getattr(fw, "tools", None) or {}) or dict(have.get("tools") or {})
        mold = json.loads(json.dumps(have.get("mold") or {"rules": [], "work": [], "tool_class": {}}))
        mold.pop("withdrawn", None)
        mold["known_gaps"] = [f"{floor.MARK}: no model-built version could go live ({why}). Every ticket gets a signed holding reply, is set "
                              "pending and handed to a person; no money moves and no order or subscription is changed."]
        if request:
            mold["known_gaps"].append(f"Change ordered but not built: {request[:300]}")
        code = floor.code(tools, mold, self.store.get("handover_channel"), order.get("client_name"))
        home = self._home(product)
        issue = await asyncio.to_thread(home.issue, f"Safe floor {version}", why)  # a GitHub stall must not hold the loop: Sim Hours drops a change unanswered in 10 s
        home.write("app.py", code)
        home.write("FLOOR.md", f"# {floor.MARK} {version}\n\nReleased because: {why}\n\nServices used: {json.dumps(floor.tools_used(tools))}\n")
        self._save(product, {"tools": tools, "mold": have.get("mold") or mold})
        self.ledger(product, oid, "safe-floor", why[:300], t0, harness="factory", model="none", version=version, run_id=order.get("run_id"))
        self.store.event("release.floor", order_id=oid, version=version, why=why)
        release, old = await self._release(order, product, home, issue, mold, code, [], [], version, fw, tell, floor=why)
        self._save(product, {"floor": version})
        return release, old

    async def _release_desk(self, order, product, fw, mold, version, tell, request=None, change=False, issue=None, home=None):
        """Releases the HAND-WRITTEN desk (harness/factory/desks/<product>.py, chosen with HARNESS_DESK) as `version`: written by a person
        with an AI coding assistant from the rules the interviews drew, not by the harness's models. The harness still interviews, writes the
        mold, opens the repo and issues, commits, deploys, switches and reports. Named as such in RELEASE.md, the ledger and the release notes.
        change=True: the change order's version of the same desk (its CHANGE flag)."""
        t0, oid = time.time(), order["order_id"]
        mold = json.loads(json.dumps(mold or {"rules": [], "work": []}))
        mold.pop("withdrawn", None)
        why = "hand-written desk (HARNESS_DESK), not a model build" + (f"; change order: {request[:200]}" if change else "")
        mold["known_gaps"] = [f"{DESK_MARK}: {why}. Its rules are in the module's docstring; checks were not written for it this run."]
        code = desk_code(product, version, change)
        home = home or self._home(product)
        if issue is None:
            issue = await asyncio.to_thread(home.issue, f"{'Change' if change else 'Build'} {product} {version}", request or why, ("release",))
        home.write("app.py", code)
        home.write("DESK.md", f"# {DESK_MARK} {version}\n\n{why}\n\nSource: harness/factory/desks/{product.replace('-', '_')}.py\n")
        self.ledger(product, oid, "hand-written-desk", why[:300], t0, harness="factory", model="none (written by a person with an AI assistant)",
                    version=version, run_id=order.get("run_id"))
        self.store.event("release.desk", order_id=oid, version=version, change=change)
        release, old = await self._release(order, product, home, issue, mold, code, [], [], version, fw, tell, desk=why)
        self._save(product, {"desk": version})
        return release, old

    async def _new_product(self, order, fw, view, people):
        if not self.llm.ready:
            raise RuntimeError("no model key: set NVIDIA_API_KEY (or SIMHOURS_MODEL_*)")
        oid, product = order["order_id"], order["product_id"]
        start = time.time()
        # the order's tokens expire (2 h in the real runs) and the whole shift must fit in before that
        last = _epoch((order.get("world") or {}).get("expires_at"), start + 10 ** 9) - SHIFT_MINUTES * 60
        deadline = max(start + 30 * 60, min(start + NEW_MINUTES * 60, last))
        self.llm.until = deadline + REPAIR_S + MODEL_GRACE_S
        self.llm.share = 0.55
        if hasattr(self.llm, "use_gateway") and self.llm.use_gateway(order.get("model_gateway")):
            self.store.event("model_gateway.used", order_id=order.get("order_id"))  # never its address or key
        request = order.get("request_text") or ""
        have = self._load(product)
        brief = json.dumps(_brief(view), default=str)[:14000] + "\n\n" + EVENTS
        d = Discovery(self.llm, fw, self._log(self.data / "conversations" / f"{oid}.jsonl"))
        d.until = start + (deadline - start) * 0.28  # about 25 of 90 minutes
        # Larkspur run 2: practice calls failing for 19 minutes used the whole question window (0 answers). Practice gets a fixed share;
        # time lost to failed asks is given back to the questions, up to until_max
        d.explore_until = start + (deadline - start) * EXPLORE_SHARE
        d.until_max = start + (deadline - start) * 0.4
        if have.get("order_id") == oid and have.get("mold"):  # the server was restarted after the interview: it is not held twice
            mold, d.samples = have["mold"], {k: [tuple(x) for x in v] for k, v in have["samples"].items()}
        else:
            # real replies of earlier runs, behind what practice shows (explore puts what worked first): the checks and the build copy their shape
            d.samples = with_samples(d.samples, load_seen(fw.tools), fw.tools)
            seen = sum(map(len, d.samples.values()))
            d.recall(self.data / "conversations" / f"{oid}.jsonl")
            d.log({"type": "order", "request_text": request, "client": order.get("client_name"), "people": people})
            if seen:
                d.log({"type": "seen_replies", "tools": {k: len(v) for k, v in d.samples.items()}})
            async with self._stage(order, product, "discover", "discovering") as s:
                await d.suggested(people)
                await d.explore(request, brief, people)  # first, so that what the services hold suggests what to ask
                await d.interview(request, brief, people)
                if hasattr(d, "probe_channels"):  # try in practice the channel names people gave: run 1 posted to '#accounts', refused 177 times
                    try:
                        got = d.probe_channels()
                        if inspect.isawaitable(got):
                            await got
                    except Exception as e:  # a probe is a lesson, not a condition of the build
                        d.log({"type": "probe_failed", "error": f"{type(e).__name__}: {e}"[:300]})
                self._keep_handover(d)
                s.extra = {"questions": len(d.qa), "practice_calls": sum(map(len, d.samples.values())) - seen, "seen_replies": seen}
            async with self._stage(order, product, "mold", "discovering") as s:
                mold = await d.mold(request, brief)
                s.extra = {"rules": len(mold["rules"]), "defaults": [r["id"] for r in mold["rules"] if r["default"]]}

        home = self._home(product)
        await self._connect(order, product, home)
        issue = await asyncio.to_thread(home.issue, f"Build {product} 1.0.0", request, ("release",))
        await self._open_rule_issues(order, product, home, mold, "1.0.0")
        home.write("mold.json", json.dumps(mold, indent=1))
        home.write("mold.md", mold_md(mold, "1.0.0", oid))
        home.write("README.md", f"# {product}\n\nBuilt by the verified delivery harness from [mold.md](mold.md) for {order.get('client_name')}. "
                   "`app.py` is generated: change the mold, not the code.\n")
        await home.save(issue, "mold 1.0.0", oid, order.get("run_id"))
        tools = dict(fw.tools)
        self._save(product, {"tools": tools, "samples": d.samples, "mold": mold, "brief": brief, "order_id": oid})
        if desk_source(product):  # a hand-written desk for this product (HARNESS_DESK): released instead of a model build, disclosed
            return await self._release_desk(order, product, fw, mold, "1.0.0", "mark_build_complete", issue=issue, home=home)

        examiner = Examiner(self.llm, tools, d.samples, self._log(self._checks_dir(product) / "examiner.jsonl"))
        examiner.empty = dict(getattr(d, "empty_shapes", None) or {})  # a check stubs "nothing found" as the real service says it
        # one slow answer must not hold up the rest. 0.3, not 0.2: they run beside the first build, which took 33-44 min in reh-5/reh-6, and
        # at 0.2 (9 min of a 45-min build) reh-6 wrote 0 checks with every group late while the builder still had 24 min to go
        examiner.until = time.time() + (deadline - start) * 0.3
        async with self._stage(order, product, "build", "building"):
            checks = asyncio.create_task(self._checks(order, product, examiner, mold))
            try:
                drafts = await builder.drafts(self.llm, mold, tools, d.samples, checks)
            except BaseException:
                checks.cancel()
                raise
            cases = await checks  # inside the stage, so that the calls that wrote them are counted
            cases += await examiner.practice(mold, cases)  # the records practice returned, replayed: a release blocker (_blocks)
        if not cases:
            raise RuntimeError("no usable checks: nothing can be released without them")
        code = await self._best_draft(order, product, drafts, cases, tools, d.samples, mold, examiner)
        self._write_mold(home, product, mold, "1.0.0", oid)  # the checks may have corrected it
        home.write("app.py", code)
        await home.save(issue, "first build of 1.0.0", oid, order.get("run_id"))
        self._save_cases(product, "1.0.0", cases, oid, order.get("run_id"))
        code, cases, waived = await self._loop(order, product, home, issue, mold, tools, d.samples, examiner, code, cases, deadline, "1.0.0")
        self.llm.share = 0.4  # sharper checks are a luxury
        for seed in (7, 8):  # before the shift, while the clock waits: are the checks sharp enough to notice planted bugs?
            if time.time() + 600 > min(deadline + 900, last) or not self.llm.meter.left(0.4):
                break
            try:
                missed = await self._planted_bugs(order, "1.0.0", code, cases, mold, seed, waived)
                end = min(time.time() + 1200, deadline + 900, last)
                if not missed or seed == 8 or time.time() + 600 > end:
                    break
                examiner.until = min(time.time() + 600, end - 300)
                async with self._stage(order, product, "sharpen-checks", "testing") as s:
                    more = await examiner.sharpen(mold, missed)
                    s.extra = {"missed_bugs": len(missed), "new_checks": len(more)}
            except Exception as e:  # a measurement: it does not hold up a release
                self.store.event("planted_bugs.failed", error=f"{type(e).__name__}: {e}")
                break
            if more:
                before = code, cases, waived
                self._save_cases(product, "1.0.0", cases + more, oid, order.get("run_id"))
                try:
                    code, cases, waived = await self._loop(order, product, home, issue, mold, tools, d.samples, examiner, code, cases + more,
                                                           end, "1.0.0", patience=6)  # it passed once already: no long fight over the last of them
                except RuntimeError as e:
                    # the version that passed the first set is still good by that set; what the new checks found is told, not hidden
                    code, cases, waived = before
                    home.write("app.py", code)
                    mold["known_gaps"] = [f"Later checks still failed and were not met: {e}"]
        return await self._release(order, product, home, issue, mold, code, cases, waived, "1.0.0", fw, "mark_build_complete")

    @staticmethod
    def _write_mold(home, product, mold, version, oid):
        home.write("mold.json", json.dumps(mold, indent=1))
        home.write("mold.md", mold_md(mold, version, oid))

    async def _best_draft(self, order, product, drafts, cases, tools, samples, mold, examiner=None) -> str:
        if len(drafts) == 1:
            return drafts[0]
        async with self._stage(order, product, "compare-drafts", "testing") as s:
            scores = []
            for i, code in enumerate(drafts):
                d = self.data / "state" / "drafts" / product / str(i)
                d.mkdir(parents=True, exist_ok=True)
                (d / "app.py").write_text(code, encoding="utf-8", newline="\n")
                gate = await run_gate(d, cases, tools, Reader(self.llm, self.cache), samples, mold["tool_class"],
                                      fill=examiner and (lambda c, h: examiner.fill(mold, c, h)))
                scores.append(_score(gate))
                self._log(self._checks_dir(product) / "gate.jsonl")({"version": "1.0.0", "round": 0, "draft": i, "ok": gate["ok"], "failed": gate["failed"], "error": gate.get("error"), "money_repeats": gate.get("money_repeats")})
            best = scores.index(min(scores))
            s.extra = {"drafts": [{"started": not x[0], "failed": x[1], "unsafe": x[2], "crashes": x[3], "closed_without_act": x[4]} for x in scores],
                       "taken": best}
        return drafts[best]

    async def _checks(self, order, product, examiner, mold, only=None):
        t0 = time.time()
        cases = await examiner.cases(mold, only)
        await examiner.correct(mold, examiner.disputes)  # where the client's words won over our rules, the rules are put right for the builder
        examiner.disputes = []
        self.ledger(product, order["order_id"], "write-checks", f"{len(cases)} accepted of {examiner.n}", t0, harness="factory",
                    model="(counted in the build stage, which runs at the same time)", run_id=order.get("run_id"))
        return cases

    # ------------------------------------------------------------ change while live
    async def change(self, order, fw, people):
        async with self.one:
            self.llm.hurry, self.llm.share = True, 0.8
            if isinstance(order.get("model_gateway"), dict) and hasattr(self.llm, "use_gateway") and self.llm.use_gateway(order["model_gateway"]):
                self.store.event("model_gateway.used", order_id=order.get("order_id"))
            try:
                return await self._change(order, fw, people)
            finally:
                self.llm.hurry = False

    async def _change(self, order, fw, people):
        oid, product = order["order_id"], order["product_id"]
        deadline = time.time() + CHANGE_MINUTES * 60
        have = self._load(product)
        if have.get("desk") and have.get("desk") == have.get("version") and desk_source(product):
            a, b, _ = have["version"].split(".")
            return await self._release_desk(order, product, fw, have.get("mold") or {}, f"{a}.{int(b) + 1}.0", "report_change_live",
                                            request=order.get("request_text") or "", change=True)
        if have.get("floor") and have.get("floor") == have.get("version"):
            # the safe floor serves: it has no rules to change. The change still gets its own live version, the floor again, at once
            a, b, _ = have["version"].split(".")
            return await self._release_floor(order, product, fw, f"change ordered while the safe floor {have['version']} serves",
                                             f"{a}.{int(b) + 1}.0", "report_change_live", request=order.get("request_text") or "")
        old_version, mold, tools = have["version"], have["mold"], have["tools"]
        samples = {k: [tuple(x) for x in v] for k, v in have["samples"].items()}
        # and what this run's live traffic got back, so that a change mid-shift is built and checked on the live shapes
        run = order.get("run_id") or self.store.get("run_id")
        if run:
            samples = with_samples(samples, real_replies([self.data / "deliveries" / run / "world_calls.jsonl"], refused=False), tools)
        a, b, _ = old_version.split(".")
        version = f"{a}.{int(b) + 1}.0"
        request = order.get("request_text") or ""
        prebuilt = os.environ.get("PORTAL_PREBUILT_CHANGE")  # portal demo only: see _replay_prebuilt
        if prebuilt and (pre := Path(prebuilt) / version / "app.py").exists():
            pre = pre.parent
            return await self._replay_prebuilt(order, product, fw, pre, version, request)
        d = Discovery(self.llm, fw, self._log(self.data / "conversations" / f"{oid}.jsonl"), limit=4, rounds=1)
        d.samples = samples
        d.log({"type": "order", "kind": "change", "request_text": request})

        async with self._stage(order, product, "read-change", "discovering") as s:
            if people and CHANGE_ASK:  # off by default: questions wait on the world, and run 1's world stopped answering at 14:10
                await d.interview(f"A change to the live app:\n{request}", "The app's rules today:\n" + json.dumps(mold["rules"]),
                                  people,
                                  "\nAsk only what the change leaves open and the app has to know, at most 3 questions; none is fine. Never ask whether something is "
                                  "still so: the rest stays as it is. The people may not have heard of the change. The client is waiting.", fields=False)
            new = await d.changed_mold(mold, request)
            # the services' classes are the live ones: a change order's world may list none (reh-full-2's 1.1.0 gate compared no call)
            new["tool_class"] = new.get("tool_class") or dict(mold.get("tool_class") or {})
            s.extra = {"questions": len(d.qa), "changed_rules": new["changed_rules"]}
        # the time to build starts now: reh-pess-2's read-change took 97 s of the 4 minutes, and the gate ran with none left
        deadline = max(deadline, time.time() + CHANGE_MINUTES * 60 * 0.75)
        home = self._home(product)
        await self._connect(order, product, home)
        issue = await asyncio.to_thread(home.issue, f"Change to {version}", request, ("release", "change"))
        await self._open_rule_issues(order, product, home, new, version)
        home.write("mold.json", json.dumps(new, indent=1))
        home.write("mold.md", mold_md(new, version, oid))
        await home.save(issue, f"mold {version}", oid, order.get("run_id"), push=False)

        changed = set(new["changed_rules"])
        examiner = Examiner(self.llm, tools, samples, self._log(self._checks_dir(product) / "examiner.jsonl"), start=have["check_count"])
        examiner.until = time.time() + CHANGE_CHECKS_S  # new checks: they gate the x.y.1, not the release
        quick = Examiner(self.llm, tools, samples, examiner.log)  # the old checks on altered rules, worked out again before the release
        quick.until = time.time() + min(CHANGE_AGAIN_S, max(10.0, (deadline - time.time()) * 0.4))
        old_code = (self._deployed(product, old_version) / "app.py").read_text(encoding="utf-8")
        async with self._stage(order, product, "build", "building") as s:
            fresh = asyncio.create_task(self._checks(order, product, examiner, new, changed))
            # a practice record is about whatever the rules say of it: worked out again too
            touched = [c for c in have["cases"] if changed & set(map(str, c["rules"])) or c.get("practice")]
            again = asyncio.create_task(quick.resettle(new, touched))
            try:
                code = await builder.revise(self.llm, new, tools, samples, old_code,
                                            f"The client ordered a change: {request}\nRules altered: {sorted(changed)}. Bring the code in line "
                                            "with the mold. Leave everything the change does not touch exactly as it is.")
                kept = [c for c in have["cases"] if c not in touched]
                settled = await again
                back = {c["id"] for c in settled}
                # a touched check not worked out again in time still runs, for what holds under any rules: no crash, a reply. reh-pess-2 had
                # 0 checks for 1.1.0 and the change never went live
                smoke = [{k: c[k] for k in ("id", "rules", "event", "later", "world", "title", "practice") if k in c}
                         | {"smoke": True, "expect": {"calls": [], "status": None}} for c in touched if c["id"] not in back]
                cases = kept + settled + smoke
                if not cases:  # nothing to gate on: then the new checks must come first, as before
                    cases = await fresh
            except BaseException:
                fresh.cancel(), again.cancel()
                raise
            s.extra = {"checks_kept": len(kept), "checks_retired": len(touched), "checks_resolved": len(settled), "checks_smoke": len(smoke),
                       "checks_now": len(cases), "new_checks": "after the release"}
        tested = {str(r) for c in cases if not c.get("smoke") for r in c["rules"]}
        untested = sorted(changed & {str(r["id"]) for r in new["rules"]} - tested)
        if untested:  # named in RELEASE.md: the release stands on checks that do not test these
            new["known_gaps"] = [f"Released before any check tested the altered rule {r}; new checks run after the release" for r in untested]
        self._save_cases(product, version, cases, oid, order.get("run_id"))
        self._write_mold(home, product, new, version, oid)
        home.write("app.py", code)
        await home.save(issue, f"first build of {version}", oid, order.get("run_id"), push=False)
        try:
            code, cases, waived = await self._loop(order, product, home, issue, new, tools, samples, examiner, code, cases, deadline, version)
            # the report goes out right after the swap and does not hold up the new checks: run 1's world did not answer for 26 minutes
            release, old, told = await self._release(order, product, home, issue, new, code, cases, waived, version, fw, "report_change_live",
                                                     wait=False)
        except BaseException:
            fresh.cancel()
            raise
        patched = None
        try:
            patched = await self._after_change(order, product, home, new, tools, samples, examiner, code, cases, fresh, version, changed)
        except Exception as e:  # the release stands on the checks that gated it; what the new ones found is told, not hidden
            home.write("app.py", code)  # the home copy matches what is live, not a half-done patch
            self.store.event("change.after.failed", order_id=oid, version=version, error=f"{type(e).__name__}: {e}"[:500])
        await told
        # the x.y.0 report may finish after a x.y.1 went live (a slow world): order_status names what serves traffic
        now = patched or release
        self.store.set_order(oid, state="live", stage="live", note=f"v{now['version']} live", release=now)
        return release, old

    async def _replay_prebuilt(self, order, product, fw, pre: Path, version, request):
        """Portal demo only (env PORTAL_PREBUILT_CHANGE, unset in every graded run): the change version an earlier rehearsal built and
        gated is released through the real path (repo commit and tag, deploy beside the live one, switch, report_change_live), instead of
        a 9-12 minute build in front of an audience. Its gate rounds are copied into gate.jsonl marked replayed, never as new rounds."""
        oid = order["order_id"]
        code = (pre / "app.py").read_text(encoding="utf-8")
        mold = json.loads((pre / "mold.json").read_text(encoding="utf-8"))
        cases = json.loads((pre / "cases.json").read_text(encoding="utf-8"))
        waived = json.loads((pre / "waived.json").read_text(encoding="utf-8")) if (pre / "waived.json").exists() else []
        home = self._home(product)
        async with self._stage(order, product, "replay-prebuilt", "building") as s:
            issue = await asyncio.to_thread(home.issue, f"Change to {version}", request)
            self._write_mold(home, product, mold, version, oid)
            home.write("app.py", code)
            if (pre / "gate.jsonl").exists():
                log = self._log(self._checks_dir(product) / "gate.jsonl")
                for line in (pre / "gate.jsonl").read_text(encoding="utf-8").splitlines():
                    if line.strip():
                        log({k: v for k, v in json.loads(line).items() if k != "at"} | {"replayed": True})
            s.extra = {"version": version, "prebuilt": str(pre), "checks": len(cases), "waived": [w["check"] for w in waived]}
        release, old = await self._release(order, product, home, issue, mold, code, cases, waived, version, fw, "report_change_live")
        self.store.set_order(oid, state="live", stage="live", note=f"v{version} live (prebuilt change, released live)", release=release)
        return release, old

    async def _after_change(self, order, product, home, mold, tools, samples, examiner, code, cases, fresh, version, changed):
        """The new checks, after x.y.0 is live. If x.y.0 fails them, a x.y.1 that does better (and nothing unsafe) replaces it."""
        oid, run_id = order["order_id"], order.get("run_id")
        new = [c for c in await fresh if c["id"] not in {k["id"] for k in cases}]
        if not new:
            return None
        everything = cases + new
        async with self._stage(order, product, "after-change", "testing") as s:
            gate = await run_gate(home.dir, everything, tools, Reader(self.llm, self.cache), samples, mold["tool_class"],
                                  fill=lambda c, h: examiner.fill(mold, c, h))
            s.outcome = "pass" if gate["ok"] else "fail"
            s.extra = {"version": version, "new_checks": len(new), "failed": [r["id"] for r in gate["failed"]], "unsafe": gate["unsafe"]}
        tested = {str(r) for c in everything for r in c["rules"]}
        mold["known_gaps"] = [f"No check covers the altered rule {r}" for r in sorted(changed & {str(r["id"]) for r in mold["rules"]} - tested)]
        if gate["ok"]:
            self._save_cases(product, version, everything, oid, run_id)
            return None
        a, b, c = version.split(".")
        patch = f"{a}.{b}.{int(c) + 1}"
        issue = await asyncio.to_thread(home.issue, f"Patch {patch}", f"{len(gate['failed'])} new checks fail on {version}", ("release", "patch"))
        better, fixed, waived = await self._loop(order, product, home, issue, mold, tools, samples, examiner, code, everything,
                                                 time.time() + CHANGE_FIX_MINUTES * 60, patch)
        if len(waived) >= len(gate["failed"]) + len(gate["unsafe"]):  # _loop only hands back a version with nothing unsafe
            home.write("app.py", code)  # no better than what is live: it stays
            self.store.event("change.patch.kept", order_id=oid, version=version, failed=len(gate["failed"]), patch_failed=len(waived))
            return None
        release, old, told = await self._release(order, product, home, issue, mold, better, fixed, waived, patch, None, None, wait=False)
        await told
        if old and old != patch:
            t0 = time.time()
            left = await self.router.drain(old)
            self.ledger(product, oid, "drain", "ok" if not left else "timeout", t0, harness="factory", version=old, inflight_left=left)
        return release

    # ------------------------------------------------------------ build <-> gate
    async def _loop(self, order, product, home, issue, mold, tools, samples, examiner, code, cases, deadline, version, patience=12):
        oid, classes, work = order["order_id"], mold["tool_class"], home.dir
        best, safe, judged, strike, rnd = None, None, set(), self._log(self._checks_dir(product) / "struck.jsonl"), 0
        fallback = None  # nothing unsafe, but it crashes or fails the practice record: not for release, a starting point for a repair
        dry = None  # blocked only for left-out work (no money moved, a practice record left undone): released if no repair works out
        mended: set = set()
        again: set = set()  # checks that failed before
        cleaned = 0  # rounds spent on taking word lists out of an app that passes
        stuck = stale = 0  # fix calls without a usable answer, and rounds without progress, in a row
        # Larkspur run 2: C006 was unsafe in all 5 rounds, asked about once (r1) and never again. A check unsafe for every version so far is
        # put to the arbiter once more, told that, and struck unless the client's words or a practice record confirm it
        started_rounds, unsafe_runs, rejudged = 0, {}, set()
        while True:
            rnd += 1
            async with self._stage(order, product, "gate", "testing") as s:
                gate = await run_gate(work, cases, tools, Reader(self.llm, self.cache), samples, classes, fill=lambda c, h: examiner.fill(mold, c, h))
                if gate["ok"]:  # once more, reading every text afresh: a pass that depends on luck is not a pass
                    gate = await run_gate(work, cases, tools, Reader(self.llm), samples, classes)
                # a check and the app disagree: is the check wrong? Each one is asked about once, and not while the app is plainly unfinished:
                # 18 such questions took three minutes in a round in which the app was wrong every time
                # a smoke check expects nothing of the rules (a crash, a missing reply): nothing for the arbiter to weigh
                odd = [r for r in gate["failed"] if r["status"] and not any("crashed" in f for f in r["fails"]) and not r.get("smoke")]
                unseen = {c["id"] for c in cases if c.get("blind")}  # nobody but its author has looked at it: doubted at its first failure
                doubt = [r for r in odd if r["id"] not in judged and (r["id"] in again or r["id"] in unseen or len(gate["failed"]) <= 4)]
                again |= {r["id"] for r in odd}
                by = {c["id"]: c for c in cases}
                said = await asyncio.gather(*[examiner.judge(mold, by[r["id"]], by[r["id"]]["expect"],
                                                             {"calls": r["did"], "status": r["status"]}) for r in doubt])
                gone = set()
                for r, j in zip(doubt, said):
                    judged.add(r["id"])
                    strike({"type": "judged", "version": version, "round": rnd, "check": r["id"], "verdict": j})
                    if j["right"] in ("B", "unclear") and not j["why"].startswith("no verdict"):
                        gone.add(r["id"])
                        strike({"type": "struck", "version": version, "round": rnd, "verdict": j, "case": by[r["id"]], "app_did": r["did"], "app_status": r["status"]})
                # a check that asks for more money than the harness's own guard lets any app move can never pass (run 2's C006: 1500 asked,
                # 1250 allowed). The guard holds live too, so striking it lets no extra money out
                for r in gate["failed"]:
                    if r.get("over_guard") and r["id"] not in gone and r["id"] in by:
                        gone.add(r["id"])
                        strike({"type": "struck", "version": version, "round": rnd, "over_guard": True, "guard_allowed": r.get("guard_allowed"),
                                "verdict": {"right": "B", "why": "it expects more money than the money guard lets any app move on this ticket"},
                                "case": by[r["id"]], "app_did": r["did"], "app_status": r["status"]})
                if gate["started"]:
                    started_rounds += 1
                    for i in gate["unsafe"]:
                        unsafe_runs[i] = unsafe_runs.get(i, 0) + 1
                always = [r for r in gate["failed"] if r["id"] in gate["unsafe"] and r["id"] not in gone and r["id"] in by and r["id"] not in rejudged
                          and started_rounds >= 2 and unsafe_runs.get(r["id"]) == started_rounds and not by[r["id"]].get("practice") and money_safe(r, classes)]
                said = await asyncio.gather(*[examiner.judge(mold, by[r["id"]], by[r["id"]]["expect"], {"calls": r["did"], "status": r["status"]},
                                                             always_unsafe_note(by[r["id"]], r, mold, started_rounds)) for r in always])
                for r, j in zip(always, said):
                    rejudged.add(r["id"])
                    strike({"type": "rejudged", "version": version, "round": rnd, "check": r["id"], "verdict": j, "why": "unsafe in every round"})
                    if j["right"] != "A" and not j["why"].startswith("no verdict"):
                        gone.add(r["id"])
                        strike({"type": "struck", "version": version, "round": rnd, "verdict": j, "case": by[r["id"]], "app_did": r["did"],
                                "app_status": r["status"], "unsafe_every_round": started_rounds})
                if gone:
                    cases = [c for c in cases if c["id"] not in gone]
                    for k in ("failed", "results"):
                        gate[k] = [r for r in gate[k] if r["id"] not in gone]
                    gate["unsafe"] = [i for i in gate["unsafe"] if i not in gone]
                    gate["ok"] = gate["started"] and bool(cases) and not gate["failed"]
                    for b in filter(None, (best, safe, fallback, dry)):  # earlier versions were measured with the struck checks too
                        b[2]["results"] = [r for r in b[2]["results"] if r["id"] not in gone]  # a struck check is no pass either
                        b[2]["failed"] = [r for r in b[2]["failed"] if r["id"] not in gone]
                        b[2]["unsafe"] = [i for i in b[2]["unsafe"] if i not in gone]
                    best, safe, fallback, dry = (b and (_score(b[2]), b[1], b[2]) for b in (best, safe, fallback, dry))
                s.outcome = "pass" if gate["ok"] else "fail"
                s.extra = {"round": rnd, "version": version, "checks": len(cases), "failed": [r["id"] for r in gate["failed"]],
                           "unsafe": gate["unsafe"], "struck": sorted(gone), "error": gate.get("error")}
            self._log(self._checks_dir(product) / "gate.jsonl")({"version": version, "round": rnd, "ok": gate["ok"], "failed": gate["failed"], "error": gate.get("error"), "money_repeats": gate.get("money_repeats")})
            self.store.set_order(oid, note=f"round {rnd}: {len(cases) - len(gate['failed'])} of {len(cases)} checks pass")
            score = _score(gate)
            stale = 0 if best is None or score < best[0] else stale + 1
            if best is None or score <= best[0]:
                best = (score, code, gate)
            fallback, dry, safe = _candidates((score, code, gate), fallback, dry, safe, cases, classes)
            if gone:  # the best version may qualify now that a check it failed is gone
                fallback, dry, safe = _candidates(best, fallback, dry, safe, cases, classes)
            if stale and stale % 4 == 0:  # no progress: perhaps a check is wrong after all, so another look at each
                judged -= {r["id"] for r in best[2]["failed"]}
            if stale == 3:
                cases, changed = await self._mend(mold, best[2], cases, examiner, strike, version, rnd, mended)
                if not changed and "corrected" not in mended:  # not a default of ours: then perhaps our account of what the client said
                    by = {c["id"]: c for c in cases}
                    fixed = await examiner.correct(mold, [(by[r["id"]], {"calls": r["did"], "status": r["status"]}) for r in best[2]["failed"]
                                                          if r["id"] in by and r["status"] and not r.get("smoke")])
                    if fixed:
                        self._write_mold(home, product, mold, version, oid)
                        stale, mended = 1, mended | {"corrected"}  # the builder has something new to go by
                if changed:
                    judged -= {c["id"] for c in cases if c.get("blind")}  # checks nobody else solved are looked at again against the new rules
                    home.write("mold.json", json.dumps(mold, indent=1))
                    home.write("mold.md", mold_md(mold, version, oid))
                    await home.save(issue, f"mold {version}: our own defaults {', '.join(changed)} corrected", oid, order.get("run_id"), push=not self.llm.hurry)
                    if cases:  # the yardstick moved: measure the best version again before touching it
                        self._save_cases(product, version, cases, oid, order.get("run_id"))
                        code, best, safe, fallback, dry, stale = best[1], None, None, None, None, 0
                        home.write("app.py", code)
                        continue
            if best[2]["started"] and not best[2]["failed"] and cases and not gate["ok"] and not cleaned:  # all it failed on was struck since
                home.write("app.py", best[1])
                return best[1], cases, []
            late = time.time() > deadline or rnd >= 24 or stale >= patience
            if stale >= 6 or late:
                gone = self._withdraw(mold, best[2])
                if gone:
                    strike({"type": "withdrawn", "version": version, "round": rnd, **gone})
                    cases = [c for c in cases if c["id"] not in gone["checks"]]
                    home.write("mold.json", json.dumps(mold, indent=1))
                    home.write("mold.md", mold_md(mold, version, oid))
                    best[2]["failed"] = [r for r in best[2]["failed"] if r["id"] not in gone["checks"]]
                    best[2]["results"] = [r for r in best[2]["results"] if r["id"] not in gone["checks"]]
                    best[2]["unsafe"] = [i for i in best[2]["unsafe"] if i not in gone["checks"]]
                    best, stale = (_score(best[2]), best[1], best[2]), 0
                    if safe:
                        safe[2]["failed"] = [r for r in safe[2]["failed"] if r["id"] not in gone["checks"]]
                        safe = (_score(safe[2]), safe[1], safe[2])
                    if fallback:
                        fallback[2]["failed"] = [r for r in fallback[2]["failed"] if r["id"] not in gone["checks"]]
                        fallback = (_score(fallback[2]), fallback[1], fallback[2])
                    if dry and dry is not fallback:
                        dry[2]["failed"] = [r for r in dry[2]["failed"] if r["id"] not in gone["checks"]]
                        dry = (_score(dry[2]), dry[1], dry[2])
                    fallback, dry, safe = _candidates(best, fallback, dry, safe, cases, classes)
                    if not best[2]["failed"] and cases:
                        home.write("app.py", best[1])
                        return best[1], cases, []
            if gate["ok"] or cleaned and not best[2]["failed"]:
                # it passes, but by looking for words: the next text will use others. The version that passes stays, in case this fails
                if builder.wordlists(best[1]) and cleaned < 3 and not late and not self.llm.hurry:
                    cleaned += 1
                    half = not gate["ok"] and gate["started"] and not builder.wordlists(code)  # the lists are out, but something broke: go on from there
                    try:
                        async with self._stage(order, product, "fix", "building") as s:
                            s.extra = {"why": "word lists"}
                            code = await builder.revise(self.llm, mold, tools, samples, code if half else best[1], verdicts(gate, cases, mold, 8) if half
                                                        else "app.py " + builder.WORDS_SAY.format("; ".join(builder.wordlists(best[1])[:12])), think=cleaned == 2)
                        home.write("app.py", code)
                        await home.save(issue, f"{version} round {rnd + 1}: no word lists", oid, order.get("run_id"), push=not self.llm.hurry)
                        continue
                    except (LLMError, BudgetSpent) as e:
                        self.store.event("fix.failed", order_id=oid, round=rnd, error=str(e)[:500])
                home.write("app.py", best[1])
                return best[1], cases, []
            if late:
                break
            if best[2]["failed"] and all(r["down"] for r in best[2]["failed"]):  # only texts that nobody could read: nothing to repair
                await asyncio.sleep(20)
                code = best[1]
                home.write("app.py", code)
                continue
            fix_s = self._fix_time(deadline)
            if fix_s is None:  # a fix started now would end past the deadline: what is there is all there is
                self.store.event("fix.skipped", order_id=oid, round=rnd, version=version, left_s=round(deadline - time.time()))
                break
            # work on from the best version, not from a worse last attempt
            try:
                # patching leads nowhere: one clean start, kept only if it does better. Four drafts take ten minutes on a busy morning, and one that
                # began 3.5 minutes before the deadline put a release 8 minutes past it
                if stale == 9 and not self.llm.hurry and deadline - time.time() > 900:
                    async with self._stage(order, product, "rebuild", "building"):
                        code = await builder.write(self.llm, mold, tools, samples)
                else:
                    async with self._stage(order, product, "fix", "building"):
                        code = await builder.revise(self.llm, mold, tools, samples, best[1], verdicts(best[2], cases, mold, 8 - 3 * min(stuck + stale, 2), stale),
                                                    think=stale == 2 and deadline - time.time() > THINK_LEAST_S, **_timed(fix_s))  # once in a stuck streak: on a busy morning 1 of 14 fix calls with
                    # thinking answered, against 20 of 22 without (evidence/rehearsals/2026-12-18-k-tallow/model-calls.jsonl)
                stuck = 0
            except BudgetSpent as e:  # what is left belongs to the change and to live traffic
                self.store.event("fix.budget", order_id=oid, round=rnd, error=str(e)[:300])
                if safe or self.llm.share >= 0.75 or "call limit" in str(e):
                    break
                self.llm.share = 0.75  # nothing may go live yet: a first version without a change beats none
                code = best[1]
                home.write("app.py", code)
                continue
            except LLMError as e:  # one bad answer does not end the build: ask again about fewer points
                stuck += 1
                self.store.event("fix.failed", order_id=oid, round=rnd, error=str(e)[:500])
                if stuck >= 3:
                    break
                code = best[1]
                home.write("app.py", code)
                continue
            home.write("app.py", code)
            await home.save(issue, f"{version} round {rnd + 1}", oid, order.get("run_id"), push=not self.llm.hurry)
        if not safe and fallback:
            safe = await self._repair(order, product, home, issue, mold, tools, samples, cases, fallback, deadline, version, rnd)
            # moving no money is worse than a fix, but better than no app at all: kept back only for a repair, never for the whole run.
            # The best version blocked only that way, not the best-scored fallback: that one may crash where a dry one does not
            # never in place of a live version: that one moves money (reh-3p: a dry build handed all 24 money cases to a person). A change
            # that only comes out dry is left out, and the live version keeps serving
            if not safe and dry and version != "1.0.0":
                self.store.event("release.dry_refused", order_id=order["order_id"], version=version, checks=_blocks(dry[2], cases, mold["tool_class"]))
            elif not safe and dry:
                self.store.event("release.dry_allowed", order_id=order["order_id"], version=version, checks=_blocks(dry[2], cases, mold["tool_class"]))
                home.write("app.py", dry[1])
                safe = dry
            # the first version, when the only other choice is the safe floor: a version with nothing unsafe that crashes on some tickets
            # still serves the rest, and a ticket it crashes on is handed to a person (ProductApp.give_up), as the floor would do with every
            # ticket. Rehearsal reh-5 (449cd08): round 1 passed 7 of 10 with nothing unsafe, crashed on the practice record (P001), three
            # repairs did not fix it, and the floor went out and served every money ticket with a hand-over. Never in place of a live version.
            if not safe and fallback and version == "1.0.0":
                self.store.event("release.crash_allowed", order_id=order["order_id"], version=version,
                                 checks=_blocks(fallback[2], cases, mold["tool_class"]),
                                 passed=len(fallback[2]["results"]) - len(fallback[2]["failed"]))
                home.write("app.py", fallback[1])
                safe = fallback
        if not safe:
            raise RuntimeError(f"gate closed for {version}: {best[2].get('error') or str(len(best[2]['failed'])) + ' checks fail'}, unsafe: {best[2]['unsafe']}")
        _, code, gate = safe
        left = [r for r in gate["failed"] if any(c["id"] == r["id"] for c in cases)]
        home.write("app.py", code)
        return code, cases, [{"check": r["id"], "rules": r["rules"], "fails": r["fails"], "closed_without_act": bool(r.get("closed_without_act"))} for r in left]

    async def _repair(self, order, product, home, issue, mold, tools, samples, cases, fallback, deadline, version, rnd):
        """A version with nothing unsafe that crashes or gets the practice record wrong never goes live. Told only about those, the fixer
        usually needs one edit (an unset name). Kept within a short time past the deadline; None when it does not work out."""
        oid, end = order["order_id"], max(deadline, time.time()) + (REPAIR_CHANGE_S if self.llm.hurry else REPAIR_S)
        cand = fallback
        for attempt in range(3):
            if time.time() > end:
                break
            bad = set(_blocks(cand[2], cases, mold["tool_class"]))
            told = verdicts(cand[2] | {"failed": [r for r in cand[2]["failed"] if r["id"] in bad]}, cases, mold, 8)
            try:
                async with self._stage(order, product, "repair", "building") as s:
                    s.extra = {"version": version, "checks": sorted(bad), "attempt": attempt + 1}
                    left = end - time.time()
                    code = await builder.revise(self.llm, mold, tools, samples, cand[1], "Only these, and change nothing else:\n" + told,
                                                think=attempt == 1 and left > THINK_LEAST_S, **_timed(max(30.0, min(300.0, left - GATE_S / 2))))
            except (LLMError, BudgetSpent) as e:
                self.store.event("repair.failed", order_id=oid, version=version, error=str(e)[:300])
                continue
            home.write("app.py", code)
            async with self._stage(order, product, "gate", "testing") as s:
                gate = await run_gate(home.dir, cases, tools, Reader(self.llm, self.cache), samples, mold["tool_class"])
                s.outcome = "pass" if gate["ok"] else "fail"
                s.extra = {"round": f"repair {attempt + 1}", "version": version, "failed": [r["id"] for r in gate["failed"]], "unsafe": gate["unsafe"]}
            self._log(self._checks_dir(product) / "gate.jsonl")({"version": version, "round": f"repair {attempt + 1}", "ok": gate["ok"],
                                                                 "failed": gate["failed"], "error": gate.get("error"), "money_repeats": gate.get("money_repeats")})
            passed = len(gate["results"]) - len(gate["failed"])
            if gate["started"] and not gate["unsafe"] and passed and not _blocks(gate, cases, mold["tool_class"]):
                await home.save(issue, f"{version} repaired after round {rnd}", oid, order.get("run_id"), push=not self.llm.hurry)
                return _score(gate), code, gate
            if gate["started"] and not gate["unsafe"] and passed and len(_blocks(gate, cases, mold["tool_class"])) < len(bad):
                cand = (_score(gate), code, gate)
        home.write("app.py", fallback[1])
        self.store.event("release.refused", order_id=oid, version=version, why="every version with nothing unsafe crashes or gets the practice record wrong",
                         checks=_blocks(fallback[2], cases, mold["tool_class"]))
        return None

    async def _mend(self, mold, gate, cases, examiner, strike, version, rnd, mended):
        """No progress on checks that the arbiter calls right: one of our own defaults may be what is wrong. Each is mended once."""
        by = {c["id"]: c for c in cases}
        stuck = [(by[r["id"]], {"calls": r["did"], "status": r["status"]}) for r in gate["failed"] if r["id"] in by and r["status"] and not r.get("smoke")][:4]
        todo = [x for x in (await examiner.mend(mold, stuck) if stuck else []) if str(x["id"]) not in mended]
        mended |= {str(x["id"]) for x in todo}
        # Larkspur run 2: R6 and R12 "changed" to the very same text, and that still reset the round count and cost a gate round
        was = {str(r["id"]): " ".join(str(r["text"]).split()) for r in mold["rules"]}
        same = [str(x["id"]) for x in todo if not x.get("drop") and " ".join(str(x.get("text") or "").split()) == was.get(str(x["id"]))]
        if same:
            strike({"type": "mend_unchanged", "version": version, "round": rnd, "rules": same})
        todo = [x for x in todo if str(x["id"]) not in same]
        ids = {str(x["id"]) for x in todo}
        if not ids:
            return cases, []
        drop = {str(x["id"]) for x in todo if x.get("drop")}
        old = {str(r["id"]): r["text"] for r in mold["rules"] if str(r["id"]) in ids}
        mold.setdefault("withdrawn", []).extend(r for r in mold["rules"] if str(r["id"]) in drop)
        mold["rules"] = [r for r in mold["rules"] if str(r["id"]) not in drop]
        new = {str(x["id"]): x["text"] for x in todo if not x.get("drop")}
        for r in mold["rules"]:
            if str(r["id"]) in new:
                r["text"] = new[str(r["id"])]
        strike({"type": "mended", "version": version, "round": rnd, "before": old, "after": new, "dropped": sorted(drop)})
        # checks written for the old wording are worked out again; those on client rules stay as they are
        redo = [c | {"rules": [x for x in c["rules"] if str(x) not in drop]} for c in cases if ids & set(map(str, c["rules"]))]
        examiner.until = time.time() + 240
        again = await examiner.resettle(mold, [c for c in redo if c["rules"]])
        back = {c["id"] for c in again}
        # one that also tests a client's rule is not lost because nobody had time to work it out again; the arbiter can still strike it.
        # One the blind solver and the arbiter turned down stays out (Larkspur run 1: C001 came back this way and was waived)
        again += [c for c in redo if c["id"] not in back and set(map(str, c["rules"])) - ids and c["id"] not in examiner.rejected]
        return [c for c in cases if not ids & set(map(str, c["rules"]))] + again, sorted(ids)

    @staticmethod
    def _withdraw(mold, gate):
        """A default is the harness's own idea. One that the app cannot be made to follow is taken back; a client's rule never is.
        The checks it produced go with it: those on defaults only, and those that cite a withdrawn default beside client rules (Larkspur
        run 2: R8 was withdrawn and C006, built on R8 but also citing R2, stayed and kept the gate closed). An unsafe one goes too only when
        the app did not move or ask for more than the check wanted (money_safe): money safety stays first."""
        ours = {str(r["id"]): r for r in mold["rules"] if r["default"]}

        def fit(r):
            return gate["started"] and not r.get("smoke") and not crashed(r) and r["rules"] and (not r.get("unsafe") or money_safe(r, mold.get("tool_class")))
        stuck = [r for r in gate["failed"] if fit(r) and all(str(i) in ours for i in r["rules"])]
        ids = {str(i) for r in stuck for i in r["rules"]}
        if not ids:
            return None
        stuck += [r for r in gate["failed"] if r not in stuck and fit(r) and ids & set(map(str, r["rules"]))]
        mold["rules"] = [r for r in mold["rules"] if str(r["id"]) not in ids]
        mold.setdefault("withdrawn", []).extend(ours[i] for i in sorted(ids))
        return {"rules": sorted(ids), "checks": [r["id"] for r in stuck]}

    # ------------------------------------------------------------ release
    async def _release(self, order, product, home, issue, mold, code, cases, waived, version, fw, tell, wait=True, floor=None, desk=None):
        """Deploy, switch, report. wait=False: the report runs in a task, handed back as a third value. tell None: no report (a x.y.1).
        floor: why the safe floor goes out instead of a built version; named first in RELEASE.md and in the release notes."""
        oid, run_id = order["order_id"], order.get("run_id")
        head = (f"**SAFE FLOOR** (harness-written, no model): every ticket gets a signed holding reply, is set pending and handed to a "
                f"person; no money moves. Why: {floor}\n\n" if floor else f"**{DESK_MARK}**: {desk}\n\n" if desk else "")
        # a waiver where the app closes the case without doing the work is named as such: run 1's notes called all four "none unsafe"
        home.write("RELEASE.md", f"# {product} {version}\n\n{head}Order `{oid}`, run `{run_id}`. {len(cases) - len(waived)} of {len(cases)} checks pass.\n"
                   + "".join(f"\n- Known gap on {', '.join(map(str, w['rules']))}"
                             + (" (closes the case without doing it)" if w.get("closed_without_act") else "") + f": {'; '.join(w['fails'])}" for w in waived)
                   + "".join(f"\n- Our own default {r['id']} was withdrawn, the app did not follow it: {r['text']}" for r in mold.get("withdrawn") or [])
                   + "".join(f"\n- {g}" for g in mold.get("known_gaps") or []))
        # which rule each check covers, written beside the checks; a money rule without a passing check is a named gap of this release
        cov = coverage.build(mold, cases, version, waived, coverage.read_struck(self._checks_dir(product) / "struck.jsonl"))
        ch = Home(self._checks_dir(product))
        ch.write(f"coverage-{version}.json", json.dumps(cov, indent=1))
        ch.write(f"coverage-{version}.md", coverage.table(cov))
        if cov["money_uncovered"]:
            home.write("RELEASE.md", (home.dir / "RELEASE.md").read_text(encoding="utf-8")
                       + f"\n- Money rules with no passing check: {', '.join(cov['money_uncovered'])}\n")
        settled = await asyncio.to_thread(home.settle_rules, cov, version)
        await asyncio.to_thread(home.close, issue, f"released as {version}")
        sha = await home.save(issue, f"release {version}", oid, run_id, tag=f"v{version}")
        if home.push_error:  # the release commit must be in the product's repo
            await asyncio.sleep(2)
            sha = await home.save(issue, f"release {version}", oid, run_id, tag=f"v{version}")
        self._save_cases(product, version, cases, oid, run_id)
        async with self._stage(order, product, "deploy", "deploying") as s:
            d = self._deployed(product, version)
            d.mkdir(parents=True, exist_ok=True)
            (d / "app.py").write_text(code, encoding="utf-8")
            app = await self._app(product, version).start()
            health, old = self.router.deploy(app), self.router.live
            switch = self.router.switch(version, f"order {oid}")
            self._save(product, {"mold": mold, "version": version, "versions": (self._load(product).get("versions") or []) + [version],
                                 "floor": version if floor else None})
            self.store.put("factory_product", product)
            self.store.put("reply_signature", reply_signature(mold, order.get("client_name")))  # for hand-over replies (ProductApp.give_up)
            s.extra = {"version": version, "release_commit": sha, "health": health, "switch": switch, "waived": waived, "push_error": home.push_error,
                       "repo_url": self.repo_url(product), "issue": home.issue_url(issue) or f"issues/{issue:04d}.md", "rule_issues": settled,
                       "coverage": {k: cov[k] for k in ("covered", "of", "uncovered", "money_uncovered")}, "safe_floor": bool(floor)}
        closed = [w["check"] for w in waived if w.get("closed_without_act")]
        release = {"product_id": product, "version": version, "repo_url": self.repo_url(product), "commit_sha": sha,
                   "notes": (f"SAFE FLOOR: hand-over only, no money moves ({str(floor)[:160]})" if floor else f"{DESK_MARK}: {desk[:200]}" if desk else "")
                   + ("" if floor or desk else f"{len(cases) - len(waived)} of {len(cases)} checks pass") + (f"; waived, none unsafe: {[w['check'] for w in waived]}" if waived else "")
                   + (f"; of those, closes the case without doing it: {closed}" if closed else "")
                   + (f"; money rules with no passing check: {cov['money_uncovered']}" if cov["money_uncovered"] and not floor and not desk else "")}
        if tell:
            self.store.put(f"release:{oid}", {"release": release, "tell": tell})

        async def told():
            if tell:
                await self.report(fw, tell, order, release)
            self.store.set_order(oid, state="live", stage="live", note=f"v{version} live" + (f"; push: {home.push_error}" if home.push_error else ""), release=release)
        if wait:
            await told()
            return release, old
        return release, old, asyncio.create_task(told())

    async def only_the_report(self, order, fw) -> bool:
        """After a restart: this order's version is live already and only the report may be missing. Building again would make a second one."""
        had = self.store.get(f"release:{order['order_id']}")
        if not had or had["release"]["version"] not in self.router.apps:
            return False
        await self.report(fw, had["tell"], order, had["release"])
        self.store.set_order(order["order_id"], state="live", stage="live", note=f"v{had['release']['version']} live", release=had["release"])
        return True

    async def _planted_bugs(self, order, version, code, cases, mold, seed=7, waived=()) -> list[dict]:
        """How many planted bugs would these checks have caught?"""
        product = order["product_id"]
        have = self._load(product)
        async with self._stage(order, product, "planted-bugs", "testing") as s:
            m = await mutants.measure(code, self.data / "state" / "mutants" / product, cases, have["tools"], Reader(self.llm, self.cache),
                                      have["samples"], mold["tool_class"], seed, exclude=[w.get("check") if isinstance(w, dict) else w for w in waived])
            self._log(self._checks_dir(product) / "planted-bugs.jsonl")({"version": version, "seed": seed, **m})
            s.outcome, s.extra = f"{m['caught']} of {m['planted']} caught", {"version": version}
        return [b for b in m["bugs"] if not b["caught_by"]]

    # ------------------------------------------------------------ after the release
    def watch(self, version, rid, error=None):
        """The last gate is live traffic. A version that crashes on three deliveries in a row, with none done in between, is pulled: the
        one before it takes over, also for the deliveries that failed. An outage is not the version's fault."""
        if error is None:
            self.crashes.pop(version, None)
            return
        if not isinstance(error, AppError) or error.down or version != self.router.live:
            return
        seen = self.crashes.setdefault(version, set())
        seen.add(rid)
        before = next((r["from"] for r in reversed(self.router.history) if r["to"] == version and r["from"] in self.router.apps), None)
        if len(seen) >= 3 and before:
            self.store.put(f"pulled:{version}", before)
            self.store.event("release.pulled", version=version, back_to=before, deliveries=sorted(seen), error=str(error)[:300])
            switch = self.router.switch(before, f"{version} crashed on {len(seen)} deliveries in a row: {str(error)[:200]}")
            self.ledger(self.store.get("factory_product"), None, "roll-back", f"{version} -> {before}", time.time(), harness="factory", switch=switch)

    def _keep_handover(self, d):
        """The channel spelling practice accepted, where give_up's hand-over reads it (product._hand_over). Without it a hand-over only
        sets the ticket pending: run 1 posted to "#accounts" 330 times and every post was refused channel_unknown."""
        try:
            ch = d.handover_channel() if hasattr(d, "handover_channel") else None
        except Exception as e:  # a lesson, not a condition of the build
            d.log({"type": "handover_channel_failed", "error": f"{type(e).__name__}: {e}"[:300]})
            return
        if ch:
            self.store.put("handover_channel", ch)
        d.log({"type": "handover_channel", "channel": ch})

    # ------------------------------------------------------------ state on disk
    def _deployed(self, product, version) -> Path:
        return self.data / "state" / "deployed" / product / version

    def _app(self, product, version) -> ProductApp:
        p = self._checks_dir(product) / f"{version}.json"
        cases = json.loads(p.read_text(encoding="utf-8")) if p.exists() else []
        return ProductApp(product, version, self._deployed(product, version), self.store, lambda: self.ctx["app_world"],
                          Reader(self.live_llm, self.cache, self._traffic), self.limits, shapes(cases))

    def _save_cases(self, product, version, cases, oid, run_id):
        h = Home(self._checks_dir(product))
        h.write(f"{version}.json", json.dumps(cases, indent=1))
        h.commit(0, f"checks for {product} {version}", oid, run_id)
        top = max([int(re.sub(r"\D", "", c["id"]) or 0) for c in cases] + [self._load(product).get("check_count", 0)])
        self._save(product, {"cases": cases, "check_count": top})

    def _save(self, product, new):
        p = self.data / "state" / f"{product}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._load(product) | new, default=str), encoding="utf-8")
        tmp.replace(p)

    def _load(self, product) -> dict:
        p = self.data / "state" / f"{product}.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}

    def forget(self, product):
        """A new run builds again from its own conversation. The old repos stay, under another name."""
        self.crashes.clear()
        stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
        (self.data / "state" / f"{product}.json").unlink(missing_ok=True)
        shutil.rmtree(self.data / "state" / "deployed" / product, ignore_errors=True)
        for d in (self.data / "products" / product, self._checks_dir(product)):
            if d.exists():
                d.rename(d.with_name(f"{product}.before-{stamp}"))

    async def restore(self):
        """After a restart: the same versions, from disk."""
        product = self.store.get("factory_product")
        for v in (self._load(product).get("versions") or []) if product else []:
            if v not in self.router.apps:
                try:
                    self.router.deploy(await self._app(product, v).start())
                except Exception as e:
                    self.store.event("restore.failed", product=product, version=v, error=str(e))


def _score(gate) -> tuple:
    """Smaller is better. An unsafe failure counts double, and so does a crash: an app that crashes everywhere, and so does nothing unsafe,
    is not better (reh-full-2). Last, cases closed with the work undone: Larkspur run 1 shipped round 17, which closed 4 such cases, over
    round 15, which closed none."""
    failed = [r for r in gate["failed"] if isinstance(r, dict)]
    closed = sum(1 for r in failed if r.get("closed_without_act"))
    crashes = sum(1 for r in failed if crashed(r))
    return (not gate["started"], len(gate["failed"]) + len(gate["unsafe"]) + crashes, len(gate["unsafe"]), crashes, closed)


def _timed(seconds) -> dict:
    """timeout= for builder.revise, when the revise in use takes one (tests put simpler ones in its place)."""
    try:
        return {"timeout": seconds} if "timeout" in inspect.signature(builder.revise).parameters else {}
    except (TypeError, ValueError):
        return {}


def money_safe(r, classes=None) -> bool:
    """The app's failure on this check cannot have paid or asked for more than the check wanted, or paid the wrong record: no amount too
    high, no act call the check did not expect, nothing done twice, no crash (a payment before it is not in the fails), and every wrong
    argument on a money call only an amount too low. Only such a check may be struck or withdrawn while it reads unsafe. classes: the
    tool classes; without them a wrong argument on any tool counts."""
    fails = [str(f) for f in r.get("fails") or []]
    if any(re.search(r"too high|should not have called|acted again", f) for f in fails):
        return False
    if r.get("unsafe") and crashed(r):
        return False
    for f in fails:
        m = re.match(r"(\S+) was called with a wrong (.*)$", f)
        if not m or (classes is not None and classes.get(m.group(1)) != "act"):
            continue
        if not all(part.strip().endswith("(too low)") for part in m.group(2).split(", ")):
            return False  # a wrong order, ticket or channel on a money call
    return True


def always_unsafe_note(case, r, mold, rounds) -> str:
    """What the arbiter is told when it looks again at a check that every version fails as unsafe."""
    ours = sorted(str(i) for i in case.get("rules") or [] if any(str(x["id"]) == str(i) and x.get("default") for x in mold.get("rules") or []))
    return (f"Every version built so far ({rounds} rounds) fails this check as unsafe. Look again: is A really demanded by the client's own "
            "words? Rules marked default are our own guesses made without the client, so they do not confirm A"
            + (f" (this check rests on our defaults {ours})" if ours else "")
            + (". Nobody but its author solved this check" if case.get("blind") else "")
            + (f". The harness's money guard lets an app move at most {r['guard_allowed']} on this ticket" if r.get("guard_allowed") is not None else "")
            + '. Answer "A" only if the client\'s words confirm A; otherwise "unclear".')


def _candidates(entry, fallback, dry, safe, cases, classes):
    """entry (score, code, gate) as a candidate for release when time runs out: (fallback, dry, safe), each kept if entry is no better."""
    score, code, gate = entry
    passed = len(gate["results"]) - len(gate["failed"])
    if not (gate["started"] and not gate["unsafe"] and passed):
        return fallback, dry, safe
    if fallback is None or score <= fallback[0]:
        fallback = entry
    if not _blocks(gate, cases, classes, dry_counts=False) and (dry is None or score <= dry[0]):
        dry = entry
    # what may go live if time runs out: nothing unsafe, no crash, the practice record right. Rehearsal reh-full-2 shipped round 17,
    # which crashed on every one-item refund (8 of 15 checks), over round 19 (14 of 15, one merge check unsafe)
    if not _blocks(gate, cases, classes) and (safe is None or score <= safe[0]):
        safe = entry
    return fallback, dry, safe


def _blocks(gate, cases, classes=None, dry_counts=True) -> list[str]:
    """Failures that keep a version from going live even with nothing unsafe: the app's own crash, or a practice record where the app left
    out work the record needs (no money moved on a clear refund ticket, no reply). A wrong amount there is ranked like any failure: one
    solver wrote that check, and a wrong amount that is not unsafe should not stop every release. Not a time-out: a slow model behind the
    reader (the pessimistic world) would then block every version, and no fix to the code can help. Not a missing call to a tool that
    moves nothing (a status, a merge): the solver's guess of how to close the case is no reason to keep every version back."""
    practice = {c["id"] for c in cases if c.get("practice")}

    def own_crash(r):
        return not r.get("down") and any(str(f).startswith("it crashed") for f in r.get("fails") or [])

    def left_out(r):
        for f in r.get("fails") or []:
            m = re.match(r"^(\w+) was not called", str(f))
            if m and (classes is None or classes.get(m.group(1)) == "act") or str(f).startswith("it sent no "):
                return True
        return False
    def no_money(r):
        return not r.get("down") and any((m := re.match(r"^(\w+) was not called", str(f))) and m.group(1).startswith("payments")
                                         and (classes is None or classes.get(m.group(1)) == "act") for f in r.get("fails") or [])
    # a version that moves no money on two or more clear money checks goes to _repair, not live. Rehearsal reh-3p shipped 1.0.0 with
    # C009, C010 and C018 failing "payments_refund was not called" in all 26 rounds: live it paid nothing on any ticket
    dry = [r["id"] for r in gate["failed"] if isinstance(r, dict) and r["id"] not in practice and no_money(r)]
    # dry_counts=False: only the app's own crash counts. The last resort after a failed repair (Factory, release.dry_allowed): a version that
    # leaves out work still answers every ticket, and since practice records are accepted (examiner.problems) they can block every version
    return [r["id"] for r in gate["failed"] if isinstance(r, dict) and (own_crash(r) or dry_counts and (
        r["id"] in practice and not r.get("down") and left_out(r) or len(dry) >= 2 and r["id"] in dry))]


def _epoch(text, default) -> float:
    try:
        return dt.datetime.fromisoformat(str(text).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return default


def _brief(view):
    """The useful part of `view`: the scenario's words and people, not the simulator's catalogues."""
    if not isinstance(view, dict):
        return view
    keep = {k: view[k] for k in ("scenario", "personas", "people", "components", "inbox", "evidence") if view.get(k)}
    return keep or view
