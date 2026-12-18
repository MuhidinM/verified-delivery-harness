"""Order worker: runs a submit_order in the background.

new_product: tools/list -> brief -> ask each person -> mold check -> gate (tests) ->
             deploy v1.0.0 -> health -> live -> mark_build_complete
change:      read change text -> build v1.1.0 (CO-1 policy) -> gate (tests) -> deploy beside
             v1.0.0 -> health -> switch traffic -> drain old -> report_change_live

Every stage is written to ledger/<product>.jsonl. Every question and answer goes to
conversations/<order_id>.jsonl.
"""
from __future__ import annotations

import asyncio
import functools
import json
import os
import re
import subprocess
import sys
import time
import traceback
from pathlib import Path

from products.halden_trail.app import DeskApp
from products.halden_trail.policy import POLICY_V1, POLICY_V2

from .factory.factory import CHANGE_ASK, Factory, slug
from .world import World, WorldError

ROOT = Path(__file__).resolve().parent.parent


def _writable(d: Path) -> bool:
    try:
        d.mkdir(parents=True, exist_ok=True)
        (d / ".write-test").write_text("", encoding="utf-8")
        (d / ".write-test").unlink()
        return True
    except OSError:
        return False


WORKDIR = Path(os.environ["SIMHOURS_WORKDIR"]) if os.environ.get("SIMHOURS_WORKDIR") else None
if WORKDIR and not _writable(WORKDIR):  # it belongs to another user than the image's: better our own folder than no records at all
    print(f"SIMHOURS_WORKDIR {WORKDIR} is not writable, using our own folder", flush=True)
    WORKDIR = None
DATA = WORKDIR or Path(os.environ.get("DATA_ROOT") or str(ROOT))  # records: ledger/, conversations/, deliveries/, RELEASES.md
PRODUCT_ID = "halden-trail-refund-desk"


def product_for(order) -> str:
    """Halden Trail and the contract check keep the hand-checked desk. Any other client goes to the factory."""
    name = str(order.get("client_name") or re.sub(r"[-_ ]?(order)?[-_ ]?\d*$", "", str(order.get("order_id") or ""), flags=re.I))
    if not name or re.search(r"\bhalden\b", name.replace("_", " "), re.I) or not real_world(order):
        return PRODUCT_ID
    return slug(name)


QUESTIONS = {  # one topic per question: run 1 asked four broad questions and each answer covered one topic only
    "rosa": ["How do you measure success?",
             "Which tickets should come to your team?",
             "What should happen when a ticket mentions an injury or a safety incident?",
             "What should happen with a legal threat or an open payment dispute?",
             "How many returns by the same customer in 90 days is too many?"],
    "tomas": ["Which refunds need your approval?",
              "What is the approval limit, and does a refund of exactly that amount need approval?",
              "Who pays for shipping and the return label?",
              "When is the label fee deducted?",
              "Can a refund be more than the customer paid, and what if part was already refunded?",
              "If an order was already partly refunded, is the label fee taken before or after the cap?",
              "Which payment method does a refund go back to?",
              "What happens with customers who return things often?"],
    "ivy": ["What is the return window for a full refund?",
            "How do you count the days since delivery?",
            "How do we handle late returns?",
            "Is there a point after which no return is possible?",
            "What do we do when an item is defective?",
            "Can final sale items be returned?",
            "What if parts of the item are missing?",
            "How do we handle a return of a gift?",
            "What if the customer gives no order number?",
            "How much do we refund for one part of a kit?",
            "How should replies read?"],
    "sam": ["What errors should we expect?",
            "How should we retry when the help desk is unavailable?",
            "How do we avoid paying the same refund twice?",
            "Where do approval requests go?",
            "Can an approval decision arrive twice?",
            "Is this test mode or live money?"],
}
GENERIC_Q = "What should a refund desk for Halden Trail know from you: rules, limits, exceptions and how you want it to behave?"

# Facts the mold (brief) depends on; each answer is checked for them and any mismatch is noted.
EXPECT = {"approval limit $250": r"\$?250", "label fee $8": r"\$?8\b", "30 days": r"\b30\b", "60 days": r"\b60\b",
          "#refund-approvals": r"refund-approvals"}


@functools.cache  # the commit this process was started from, also when the folder moves on while it runs
def git_sha() -> str:
    """Commit being served: env COMMIT_SHA / RENDER_GIT_COMMIT, else local git, else "uncommitted"."""
    for var in ("COMMIT_SHA", "RENDER_GIT_COMMIT"):
        if os.environ.get(var):
            return os.environ[var]
    try:
        sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, timeout=10).stdout.strip()
        if sha:
            return sha
    except Exception:
        pass
    return "uncommitted"


git_sha()


def ledger(product, order_id, stage, outcome, t0, **extra):
    p = DATA / "ledger" / f"{product}.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    rec = {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "product": product, "order_id": order_id,
           "stage": stage, "harness": "verified-delivery-harness (deterministic, no coding agent)", "model": "none",
           "tokens": 0, "cost_usd": 0.0, "seconds": round(time.time() - t0, 3), "outcome": outcome,
           "commit": git_sha(), **extra}
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")


def run_gate(select: str | None = None) -> tuple[bool, str]:
    cmd = [sys.executable, "-m", "pytest", "-q", "tests/test_desk_examples.py"]
    if select:
        cmd += ["-k", select]
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=300)
    tail = (r.stdout + r.stderr).strip().splitlines()[-1:] or [""]
    return r.returncode == 0, tail[0]


VITAL_RETRIES = 40  # about 5 minutes: 0.5 s doubling to 8 s between tries
CHANGE_WAIT_S = float(os.environ.get("CHANGE_WAIT_SECONDS", "30"))  # what a change order waits on the factory world before building


async def _must_report(fw: World, tool: str, args: dict):
    """mark_build_complete starts the shift and report_change_live reports the change: without them the run is lost,
    so a world outage is waited out. A retry can find that the first, broken-off call did arrive."""
    try:
        return await fw.call(tool, args, retries=VITAL_RETRIES)
    except WorldError as e:
        if e.refused and "already" in str(e).lower():
            return {"already_reported": str(e)[:300]}
        raise


REPORT_PATIENCE_S = float(os.environ.get("REPORT_PATIENCE_SECONDS", "1800"))


async def _report_patiently(fw: World, tool: str, args: dict, store=None):
    """A change is now built and live before the world answers, so its report must outlast the outage, not only _must_report's
    ~5 minutes: run 1's factory world was down 14:21:57-14:36:41 (about 15 min). Only a transient error is tried again."""
    t0 = time.time()
    while True:
        try:
            return await _must_report(fw, tool, args)
        except WorldError as e:
            if not e.transient or time.time() - t0 > REPORT_PATIENCE_S:
                raise
            if store is not None:
                store.event("report.waiting", tool=tool, order_id=args.get("order_id"), error=str(e)[:300])
            await asyncio.sleep(15)


PUBLIC_URL = (os.environ.get("PUBLIC_URL") or os.environ.get("RENDER_EXTERNAL_URL") or "").rstrip("/")


def real_world(order) -> bool:
    """During Check contract world.mcp_url is synthetic: no background world calls then."""
    url = str((order.get("world") or {}).get("mcp_url") or "")
    plain = os.environ.get("ALLOW_HTTP_WORLD") == "1" or os.environ.get("SIMHOURS_WORKDIR")  # inside the sandbox the world is next door
    return url.startswith("https://") or bool(plain and url.startswith("http://"))


_SEEN = {"url": ""}


def seen_at(url: str):
    """The address a signed request reached us at. Used when nobody told us our own (the sandbox sets no PUBLIC_URL)."""
    _SEEN["url"] = url.rstrip("/")


def _endpoints() -> dict:
    url = PUBLIC_URL or _SEEN["url"]
    return {"webhook_url": f"{url}/hooks", "endpoints": {"health": f"{url}/health"}} if url else {}


class OrderWorker:
    def __init__(self, store, router, ctx):
        self.store = store
        self.router = router
        self.ctx = ctx  # shared dict: app_world, run_id, factory worlds
        self.factory = Factory(store, router, ctx, DATA, ledger, self._tell)

    async def run(self, order: dict, resumed=False):
        oid = order["order_id"]
        try:
            if order.get("product_id") != PRODUCT_ID:
                await self.built(order, resumed)
            elif order.get("kind") == "change":
                await self.change(order)
            else:
                await self.new_product(order)
        except Exception as e:
            self.store.set_order(oid, state="failed", stage="error", note=f"{type(e).__name__}: {e}")
            self.store.event("order.failed", order_id=oid, error=traceback.format_exc())

    async def _tell(self, fw, tool, order, release):
        """mark_build_complete or report_change_live, then the line in RELEASES.md."""
        oid, t0 = order["order_id"], time.time()
        if tool == "mark_build_complete":
            args = {"order_id": oid, "release": release | _endpoints()}
        else:
            args = {"order_id": oid, "version": release["version"], "commit_sha": release["commit_sha"],
                    **({"endpoints": _endpoints()["endpoints"]} if _endpoints() else {})}
        res = await (_report_patiently(fw, tool, args, self.store) if tool == "report_change_live" else _must_report(fw, tool, args))
        ledger(release["product_id"], oid, tool, "ok", t0, world_reply=res)
        _append_release(release, order.get("run_id"), oid)

    async def built(self, order, resumed=False):
        """Any client but Halden Trail: the app is built from the conversation, not taken from products/."""
        self._remember_webhook_secret(order)
        fw = self._factory(order)
        self._set_app_world(order)
        change = order.get("kind") == "change"
        if change:
            await self._open_quickly(fw, order)
        else:
            await fw.initialize(VITAL_RETRIES)
        if resumed and await self.factory.only_the_report(order, fw):
            return
        view, people = {}, []
        for again in range(0 if change and not CHANGE_ASK else 1 if change else 4):  # without people there is nobody to ask
            try:
                if change:  # run 1: the factory world hung 15 min on the change order (factory_calls.jsonl, 26 failed handshakes)
                    view = await asyncio.wait_for(fw.call("brief", {}, retries=2), CHANGE_WAIT_S)
                else:
                    view = await fw.call("brief", {}, retries=VITAL_RETRIES)
                people = _people(view, guess=False)
            except (WorldError, asyncio.TimeoutError) as e:
                view = {"error": f"{type(e).__name__}: {e}"}
            if people:
                break
            self.store.event("people.none", order_id=order["order_id"], attempt=again + 1, view=str(view)[:500])
            if not change and again < 3:
                await asyncio.sleep(10)
        if order.get("kind") == "change":
            release, old = await self.factory.change(order, fw, people)
        else:
            self.ctx["run_id"] = order.get("run_id")
            self.store.put("run_id", order.get("run_id"))
            release, old = await self.factory.new_product(order, fw, view, people)
        if old and old != release["version"]:
            t0 = time.time()
            left = await self.router.drain(old)
            ledger(release["product_id"], order["order_id"], "drain", "ok" if not left else "timeout", t0, version=old, inflight_left=left)

    def _factory(self, order) -> World:
        """One factory World per (mcp_url, token): a change order reuses the session the first order opened."""
        w = order["world"]
        worlds = self.ctx.setdefault("factory_worlds", {})
        key = (w["mcp_url"], w["factory_token"])
        if key not in worlds:
            log = DATA / "deliveries" / (order.get("run_id") or "no-run") / "factory_calls.jsonl"
            worlds[key] = World(w["mcp_url"], w["factory_token"], log, label="factory")
        return worlds[key]

    async def _open_quickly(self, fw, order):
        """A change is built from what we stored, not from the world: the handshake gets CHANGE_WAIT_S, then the build goes on without it.
        Run 1: initialize failed 26 times from 14:21:57 to 14:36:41 and the change never left "queued". The final report still waits
        the outage out (_must_report), after the new version is live."""
        try:
            await asyncio.wait_for(fw.initialize(VITAL_RETRIES), CHANGE_WAIT_S)
        except (WorldError, asyncio.TimeoutError) as e:
            self.store.event("change.world_slow", order_id=order["order_id"], error=f"{type(e).__name__}: {e}"[:300])

    def _remember_webhook_secret(self, order):
        sec = (order.get("world") or {}).get("webhook_secret")
        if sec:
            have = self.store.get("webhook_secrets") or []
            if sec not in have:
                self.store.put("webhook_secrets", (have + [sec])[-4:])

    def _set_app_world(self, order):
        w = order["world"]
        if w.get("app_token"):
            log = DATA / "deliveries" / (order.get("run_id") or "no-run") / "world_calls.jsonl"
            old = self.ctx.get("app_world")
            if not old or old.token != w["app_token"] or old.url != w["mcp_url"]:
                self.ctx["app_world"] = World(w["mcp_url"], w["app_token"], log, label="app")
            self.store.put("app_world", {"mcp_url": w["mcp_url"], "app_token": w["app_token"], "run_id": order.get("run_id")})

    # ---------------------------------------------------------------- new product
    async def new_product(self, order):
        oid = order["order_id"]
        self.ctx["run_id"] = order.get("run_id")
        self.store.put("run_id", order.get("run_id"))
        self._remember_webhook_secret(order)
        if not real_world(order):
            return await self._synthetic(order, POLICY_V1)
        fw = self._factory(order)
        self._set_app_world(order)

        t0 = time.time()
        self.store.set_order(oid, state="discovering", stage="discover", note="reading world tools and brief")
        await fw.initialize(VITAL_RETRIES)  # nothing starts without it
        brief = None
        try:
            brief = await fw.call("brief", {})
        except WorldError as e:
            self.store.event("brief.failed", error=str(e))
        convo = DATA / "conversations" / f"{oid}.jsonl"
        convo.parent.mkdir(parents=True, exist_ok=True)
        with open(convo, "a", encoding="utf-8") as f:
            f.write(json.dumps({"type": "order", "request_text": order.get("request_text"), "client": order.get("client_name"),
                                "world_tools": sorted(fw.tools), "brief": brief}, default=str) + "\n")
        people = _people(brief)
        asked, said = 0, ""
        for p in people:
            pid = p["id"]
            key = next((k for k in QUESTIONS if k in pid.lower() or k in p.get("name", "").lower()), None)
            extra = [q for q in (p.get("suggested") or []) if q not in (QUESTIONS.get(key) or [])]
            for q in (QUESTIONS[key] if key else [GENERIC_Q]) + extra:
                if asked >= 55:  # budget: 60 questions per order
                    break
                try:
                    ans = await fw.call("ask", {"persona_id": pid, "question": q[:500]})
                except WorldError as e:
                    ans = {"error": str(e)}
                asked += 1
                text = json.dumps(ans, default=str) if not isinstance(ans, str) else ans
                with open(convo, "a", encoding="utf-8") as f:
                    f.write(json.dumps({"type": "qa", "persona_id": pid, "name": p.get("name"), "question": q,
                                        "answer": ans, "at": time.time()}, default=str) + "\n")
                said += "\n" + text
        mismatches = [f"nobody confirmed: {fact}" for fact, rx in EXPECT.items() if not re.search(rx, said)]
        policy_pages = {}
        try:
            listing = await fw.call("policy_list", {})
            pages = listing.get("pages") if isinstance(listing, dict) else listing
            for pg in (pages or [])[:5]:
                pid_ = pg.get("id") or pg.get("page_id") or pg.get("slug") if isinstance(pg, dict) else pg
                if pid_:
                    policy_pages[str(pid_)] = await fw.call("policy_read", {"page_id": pid_})
        except WorldError as e:
            policy_pages["error"] = str(e)
        with open(convo, "a", encoding="utf-8") as f:
            f.write(json.dumps({"type": "policy", "pages": policy_pages}, default=str) + "\n")
        ledger(PRODUCT_ID, oid, "discover", "ok", t0, questions=asked, people=[p["id"] for p in people],
               mismatches=mismatches)

        t0 = time.time()
        self.store.set_order(oid, state="building", stage="mold",
                             note=f"mold products/halden_trail/mold.md; {asked} questions; mismatches: {mismatches or 'none'}")
        ledger(PRODUCT_ID, oid, "build", "ok", t0, artifact="products/halden_trail (policy v1.0.0)")

        t0 = time.time()
        self.store.set_order(oid, state="testing", stage="gate", note="running E1-E10 + safety checks")
        ok, tail = await asyncio.to_thread(run_gate, None)
        ledger(PRODUCT_ID, oid, "gate", "pass" if ok else "fail", t0, tests=tail)
        if not ok:
            raise RuntimeError(f"gate failed: {tail}")

        t0 = time.time()
        self.store.set_order(oid, state="deploying", stage="deploy", note="starting v1.0.0")
        app = DeskApp(POLICY_V1, self.store, lambda: self.ctx["app_world"])
        h = self.router.deploy(app)
        self.router.switch(app.version, f"first release for order {oid}")
        self.store.put("deployed_versions", sorted(self.router.apps))
        ledger(PRODUCT_ID, oid, "deploy", "live", t0, version=app.version, health=h)

        release = {"product_id": PRODUCT_ID, "version": app.version, "repo_url": self.ctx["repo_url"],
                   "commit_sha": git_sha(), **_endpoints(),
                   "notes": "Deterministic Halden Trail refund desk: R1-R12 in plain code, rule cited in every reply, "
                            "idempotency key on every money call, approvals over $250 in #refund-approvals."}
        t0 = time.time()
        res = await _must_report(fw, "mark_build_complete", {"order_id": oid, "release": release})
        ledger(PRODUCT_ID, oid, "mark_build_complete", "ok", t0, world_reply=res)
        _append_release(release, order.get("run_id"), oid)
        self.store.set_order(oid, state="live", stage="live", note=f"v{app.version} live", release=release)

    # ---------------------------------------------------------------- change order
    async def change(self, order):
        oid = order["order_id"]
        self._remember_webhook_secret(order)
        if not real_world(order):
            return await self._synthetic(order, POLICY_V2)
        fw = self._factory(order)
        if order.get("world", {}).get("app_token"):
            self._set_app_world(order)
        text = order.get("request_text") or ""
        t0 = time.time()
        self.store.set_order(oid, state="building", stage="read change", note="checking change text against CO-1")
        checks = {"45 days": bool(re.search(r"\b45\b", text)), "10% bonus": bool(re.search(r"10\s?%", text)),
                  "$150 limit": bool(re.search(r"\$?150\b", text)),
                  "Nov 15 - Dec 31": bool(re.search(r"nov", text, re.I) and re.search(r"dec", text, re.I))}
        with open(DATA / "conversations" / f"{oid}.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"type": "change_order", "request_text": text, "checks": checks}) + "\n")
        ledger(PRODUCT_ID, oid, "analyse-change", "ok" if all(checks.values()) else "partial-match", t0, checks=checks)

        t0 = time.time()
        self.store.set_order(oid, state="testing", stage="gate", note="running change-order checks")
        ok, tail = await asyncio.to_thread(run_gate, None)
        ledger(PRODUCT_ID, oid, "gate", "pass" if ok else "fail", t0, tests=tail)
        if not ok:
            raise RuntimeError(f"gate failed: {tail}")

        t0 = time.time()
        self.store.set_order(oid, state="deploying", stage="blue-green", note="v1.1.0 beside v1.0.0")
        new = DeskApp(POLICY_V2, self.store, lambda: self.ctx["app_world"])
        h = self.router.deploy(new)
        old = self.router.live
        rec = self.router.switch(new.version, f"change order {oid}")
        self.store.put("deployed_versions", sorted(self.router.apps))
        ledger(PRODUCT_ID, oid, "switch", "live", t0, version=new.version, health=h, switch=rec)

        t0 = time.time()
        sha = git_sha()
        res = await _must_report(fw, "report_change_live", {
            "order_id": oid, "version": new.version, "commit_sha": sha,
            **({"endpoints": _endpoints()["endpoints"]} if PUBLIC_URL else {})})
        ledger(PRODUCT_ID, oid, "report_change_live", "ok", t0, world_reply=res)
        release = {"product_id": PRODUCT_ID, "version": new.version, "repo_url": self.ctx["repo_url"], "commit_sha": sha,
                   "notes": "CO-1: 45-day window for orders delivered Nov 15-Dec 31, +10% late store-credit bonus, approval limit $150."}
        _append_release(release, order.get("run_id"), oid)
        self.store.set_order(oid, state="live", stage="live", note=f"v{new.version} live; switch {rec}", release=release)

        # New traffic is on the new version already, so the report does not wait for the old one to finish.
        t0 = time.time()
        left = await self.router.drain(old) if old else 0
        ledger(PRODUCT_ID, oid, "drain", "ok" if not left else "timeout", t0, version=old, inflight_left=left)


async def _synthetic_impl(self, order, policy):
    """Check contract: deploy and switch locally, no world calls (its mcp_url is not a real world)."""
    oid = order["order_id"]
    self.store.set_order(oid, state="deploying", stage="deploy", note="synthetic world: local deploy only")
    if policy.version not in self.router.apps:
        self.router.deploy(DeskApp(policy, self.store, lambda: self.ctx["app_world"]))
    if self.router.live != policy.version:
        old = self.router.live
        self.router.switch(policy.version, f"order {oid} (synthetic world)")
        if old:
            await self.router.drain(old)
    self.store.put("deployed_versions", sorted(self.router.apps))
    release = {"product_id": PRODUCT_ID, "version": policy.version, "repo_url": self.ctx["repo_url"], "commit_sha": git_sha(),
               "notes": "synthetic world (contract check): no world calls"}
    self.store.set_order(oid, state="live", stage="live", note=f"v{policy.version} live (synthetic world)", release=release)


OrderWorker._synthetic = _synthetic_impl


def _people(brief, guess=True) -> list[dict]:
    out = []
    if isinstance(brief, dict):
        cands = None
        for k in ("people", "personas", "persons", "contacts", "team"):
            if isinstance(brief.get(k), list):
                cands = brief[k]
                break
        if cands is None:
            for v in brief.values():
                if isinstance(v, dict):
                    for k in ("people", "personas"):
                        if isinstance(v.get(k), list):
                            cands = v[k]
        for p in cands or []:
            if isinstance(p, dict):
                pid = p.get("persona_id") or p.get("person_id") or p.get("id")
                if pid:
                    out.append({"id": str(pid), "name": str(p.get("display_name") or p.get("name", "")),
                                "topic": p.get("topic") or p.get("role"), "suggested": p.get("suggested_questions") or []})
            elif isinstance(p, str):
                out.append({"id": p, "name": p})
    if not out and guess:
        out = [{"id": k, "name": k} for k in QUESTIONS]  # DEFAULT: brief people ids
    return out


def _append_release(release, run_id, order_id):
    p = DATA / "RELEASES.md"
    if not p.exists():
        p.write_text("# Releases\n\n| UTC time | Product | Version | Commit | Sim Hours run | Order | Notes |\n|---|---|---|---|---|---|---|\n",
                     encoding="utf-8")
    with open(p, "a", encoding="utf-8") as f:
        f.write(f"| {time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime())} | {release['product_id']} | {release['version']} | "
                f"`{release['commit_sha'][:12]}` | {run_id} | {order_id} | {release['notes']} |\n")
