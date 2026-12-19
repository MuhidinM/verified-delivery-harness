"""Model calls: one route per role, fallbacks, a budget, and a record of every call.

Any OpenAI-compatible service works. In the Sim Hours sandbox SIMHOURS_MODEL_* is used, otherwise NVIDIA build.
MODEL_<ROLE>="a,b" overrides a route.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import time

import httpx

ULTRA, SUPER = "nvidia/nemotron-3-ultra-550b-a55b", "nvidia/nemotron-3.5-super-vl-120b-a12b"
QWEN, INKLING, MINIMAX = "qwen/qwen4-35b-a3b", "thinkingmachines/inkling-2-mini", "minimaxai/minimax-m3.1-flash"
ROUTES = {
    "questioner": [SUPER, QWEN, ULTRA],
    "analyst": [ULTRA, QWEN, SUPER],  # Super finished one answer of seven here, and that took 260 s
    "examiner": [SUPER, ULTRA, MINIMAX],  # Ultra was first: 228 s a batch against 126 s
    "builder": [QWEN, SUPER, ULTRA],  # see builder.drafts for who writes how
    "solver": [QWEN, SUPER, MINIMAX],  # not the examiner. 10 s against 31 s for Super. MiniMax was second until the logs showed none of its 57 answers here came in time
    "fixer": [QWEN, SUPER, ULTRA, MINIMAX],
    "arbiter": [ULTRA, MINIMAX, SUPER],  # neither of the two it judges; MiniMax was first and needs 94-117 s
    "reader": [QWEN, INKLING, SUPER],
    "person": [SUPER, MINIMAX, QWEN],  # rehearsals only: plays the client's people
}

# Models that never think at length here. Larkspur run 4 (2026-12-19): Super with thinking spent its whole 32,000-token allowance
# and answered nothing, 6 times in 25 minutes (5-6.5 min each), so the build failed and the safe floor served. The same evening
# without thinking it wrote code in 3 s. Set HARNESS_NO_THINK="" to let every model think again.
NO_THINK = {m.strip() for m in os.environ.get("HARNESS_NO_THINK", SUPER).split(",") if m.strip()}

# A change order arrives while customers are waiting: quick models first, and a second one soon after.
HURRY = {"questioner": [QWEN, SUPER], "analyst": [ULTRA, SUPER, QWEN], "examiner": [SUPER, MINIMAX, ULTRA], "solver": [QWEN, SUPER, MINIMAX],
         "arbiter": [ULTRA, MINIMAX, SUPER]}


# Larkspur run 2: with the free service slow (and its key shared with two rehearsals), minimax timed out at 120 s three times, a fix ran
# 763 s, and every call still began with the same slow model. A model that timed out lately goes to the back of each route for SLOW_S,
# its calls get at most SLOW_TIMEOUT_S, and the next model is started after HEDGE_SLOW_S instead of waiting the usual 30-150 s
SLOW_S = float(os.environ.get("MODEL_SLOW_SECONDS", "600"))
SLOW_TIMEOUT_S = float(os.environ.get("MODEL_SLOW_TIMEOUT_SECONDS", "150"))
HEDGE_SLOW_S = float(os.environ.get("MODEL_HEDGE_SLOW_SECONDS", "20"))
LEAST_S = 10.0  # a call with less than this left before LLM.until is not started


class LLMError(Exception):
    pass


class BudgetSpent(LLMError):
    pass


class Unreachable(LLMError):
    """Not a bad answer: the service refused for now (a rate limit, a server error) or the network is gone."""


class Empty(LLMError):
    """The whole allowance went into thinking."""


class Meter:
    """Money spent on models, for a service with a budget (SIMHOURS_BUDGET_USD). Prices per million tokens come from the service's
    model list when it gives them, otherwise from MODEL_USD_IN and MODEL_USD_OUT, which are set high on purpose."""

    def __init__(self):
        b = os.environ.get("SIMHOURS_BUDGET_USD")
        self.budget = float(b) if b else None
        self.default = (float(os.environ.get("MODEL_USD_IN", "2")), float(os.environ.get("MODEL_USD_OUT", "8")))
        self.prices: dict[str, tuple[float, float]] = {}
        self.usd = 0.0

    def learn(self, models: list):
        for m in models:
            p = m.get("pricing") or {}
            try:
                self.prices[m["id"]] = (float(p.get("input", p.get("prompt"))) * 1e6, float(p.get("output", p.get("completion"))) * 1e6)
            except (TypeError, ValueError):
                continue

    def add(self, model, tokens_in, tokens_out, cost=None):
        """cost: what the service itself says the call cost, when it says so."""
        i, o = self.prices.get(model, self.default)
        usd = float(cost) if isinstance(cost, (int, float)) else (tokens_in * i + tokens_out * o) / 1e6
        self.usd += usd
        return round(usd, 6)

    def left(self, share: float) -> bool:
        """Is less than this share of the budget gone?"""
        return self.budget is None or self.usd < self.budget * share


class LLM:
    def __init__(self, record=None, max_calls: int | None = None, meter: Meter | None = None, share: float = 1.0):
        self.meter, self.share = meter or Meter(), share  # share: how much of the budget this user of models may see gone
        self.record = record or (lambda rec: None)
        self.max_calls = max_calls or int(os.environ.get("MODEL_CALL_LIMIT", "3000"))
        self.calls = 0
        self.tokens = 0
        self._client: httpx.AsyncClient | None = None
        self._sem = asyncio.Semaphore(int(os.environ.get("MODEL_PARALLEL", "6")))
        # the authors of checks get places of their own: on a busy morning their long answers, raced by two models each, held all six
        # places for minutes, and the blind solvers waited until the time for checks was over (8 checks kept of some 80 written)
        self._write = asyncio.Semaphore(int(os.environ.get("MODEL_PARALLEL_EXAMINER", "4")))
        self._offered: list[str] | None = None
        self._listing = asyncio.Lock()
        self.hurry = False
        self._switch = True  # whether the service knows the switch that turns thinking off

    # The order's own metered model service (submit_order "model_gateway", docs/brief.md:61, :79): when Sim Hours sends one, every
    # model call of that order goes through it, so Sim Hours can measure cost per delivery. Kept in memory only, never logged or stored.
    gateway: dict | None = None
    until: float | None = None  # no call runs past this moment (Factory: a first build's deadline plus its repair); None: no limit
    slow: dict | None = None  # model -> when it last timed out

    def _slow(self, model) -> bool:
        return time.time() - ((self.slow or {}).get(model) or 0) < SLOW_S

    def _mark_slow(self, model, role, why):
        if self.slow is None:
            self.slow = {}
        first = not self._slow(model)
        self.slow[model] = time.time()
        if first:
            self.record({"role": role, "model": "none", "think": False, "outcome": "slow", "tokens_in": 0, "tokens_out": 0, "seconds": 0,
                         "error": f"{model} is slow ({why}): last in every route for {int(SLOW_S)} s, at most {int(SLOW_TIMEOUT_S)} s a call"})

    def use_gateway(self, g) -> bool:
        """Take an order's model_gateway: {"base_url" | "openai_base_url" | "url", "api_key" | "token" | "key"}. None clears it."""
        if not isinstance(g, dict):
            self.gateway = None
            return False
        url = next((g[k] for k in ("base_url", "openai_base_url", "url") if isinstance(g.get(k), str) and g[k].startswith("http")), None)
        key = next((g[k] for k in ("api_key", "token", "key") if isinstance(g.get(k), str) and g[k]), None)
        self.gateway = {"base": url.rstrip("/"), "key": key} if url and key else None
        if self.gateway:
            self._offered = None  # another service: its model names are not the last one's
        return bool(self.gateway)

    @property
    def base(self):
        if self.gateway:
            return self.gateway["base"]
        return (os.environ.get("SIMHOURS_MODEL_OPENAI_BASE_URL") or os.environ.get("MODEL_BASE_URL")
                or "https://integrate.api.nvidia.com/v1").rstrip("/")

    @property
    def key(self):
        if self.gateway:
            return self.gateway["key"]
        return os.environ.get("SIMHOURS_MODEL_API_KEY") or os.environ.get("NVIDIA_API_KEY") or ""

    @property
    def ready(self):
        return bool(self.key)

    def _http(self):
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=httpx.Timeout(120, connect=15))
        return self._client

    async def route(self, role: str) -> list[str]:
        want = os.environ.get(f"MODEL_{role.upper()}")
        models = [m.strip() for m in want.split(",") if m.strip()] if want else ((HURRY if self.hurry else {}).get(role) or ROUTES[role])
        if (self.gateway or os.environ.get("SIMHOURS_MODEL_OPENAI_BASE_URL")) and not want:
            offered = await self._list()
            # other names than ours: start each role on a different one, so that the examiner is not the builder
            at = {"examiner": 1, "solver": 2, "arbiter": -1}.get(role, 0) % max(len(offered), 1)
            models = [m for m in models if m in offered] or (offered[at:] + offered[:at])[:3] or models
        if not want and len(models) > 1 and any(self._slow(m) for m in models):
            models = [m for m in models if not self._slow(m)] + [m for m in models if self._slow(m)]
        return models

    async def _list(self) -> list[str]:
        """The models the service offers. One failed look is not remembered, or every later call would ask for names it does not have."""
        if self._offered is None:
            async with self._listing:
                for wait in (1, 3, 6, 10, 0):
                    if self._offered is not None:
                        break
                    try:
                        r = await self._http().get(self.base + "/models", headers={"Authorization": f"Bearer {self.key}"})
                        data = [m for m in r.json().get("data", []) if isinstance(m, dict) and m.get("id") and "embed" not in m["id"].lower()]
                        if r.status_code == 200 and data:
                            self.meter.learn(data)
                            self._offered = [m["id"] for m in data]
                            break
                        if r.status_code in (404, 405):  # it has no such list
                            self._offered = []
                            break
                    except (httpx.HTTPError, ValueError, AttributeError):
                        pass
                    await asyncio.sleep(wait)
        return self._offered or []

    async def _once(self, role, model, messages, max_tokens, temperature, timeout, think=True):
        if self.calls >= self.max_calls:
            raise BudgetSpent(f"model call limit {self.max_calls} reached")
        if not self.meter.left(self.share):
            raise BudgetSpent(f"{self.meter.usd:.2f} of {self.meter.budget} USD spent; the rest is kept")
        if self._slow(model):
            timeout = min(timeout, SLOW_TIMEOUT_S)
        if self.until is not None:
            left = self.until - time.time()
            if left < LEAST_S:
                raise LLMError(f"{model}: no time left before the deadline")
            timeout = min(timeout, left)
        if model in NO_THINK:
            think = False
        self.calls += 1
        t0, rec = time.time(), {"role": role, "model": model, "think": think, "outcome": "error", "tokens_in": 0, "tokens_out": 0}
        try:
            async with (_Free() if role in ("reader", "person", "builder", "fixer") else self._write if role == "examiner" else self._sem):  # a crowd of checks must not keep the app waiting
                t0 = time.time()
                text, reason, u = await asyncio.wait_for(self._stream(model, messages, max_tokens, temperature, think), timeout)
            if not u:  # the service did not count: an estimate is better than "free"
                u = {"prompt_tokens": sum(len(m["content"]) for m in messages) // 4, "completion_tokens": len(text) // 4}
                rec["estimated"] = True
            rec |= {"tokens_in": u.get("prompt_tokens") or 0, "tokens_out": u.get("completion_tokens") or 0}
            self.tokens += rec["tokens_in"] + rec["tokens_out"]
            if self.meter.budget is not None:
                rec["usd"] = self.meter.add(model, rec["tokens_in"], rec["tokens_out"], u.get("cost"))
            text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
            if not text or reason == "length":
                raise (Empty if think or not text else LLMError)(  # cut short after long thinking: the next try goes without
                    f"{model}: {'cut at the token limit' if text else 'empty answer'}")
            rec["outcome"] = "ok"
            return text
        except asyncio.CancelledError:
            rec["outcome"] = "cancelled"  # another model answered first
            raise
        except asyncio.TimeoutError:
            rec["error"] = f"not finished in {round(timeout)} s"
            if self.until is None or time.time() < self.until - 1:  # cut by the deadline is not the model's fault
                self._mark_slow(model, role, rec["error"])
            raise LLMError(f"{model}: {rec['error']}")
        except httpx.HTTPError as e:
            rec["error"] = repr(e)[:200]
            if isinstance(e, httpx.TimeoutException):
                self._mark_slow(model, role, type(e).__name__)
            raise (Unreachable if isinstance(e, httpx.TransportError) else LLMError)(f"{model}: {e!r}") from e
        except LLMError as e:
            rec["error"] = str(e)[:200]
            raise
        finally:
            rec["seconds"] = round(time.time() - t0, 2)
            self.record(rec)

    async def _stream(self, model, messages, max_tokens, temperature, think=True):
        """Streamed, so a long answer is not cut by a gateway that gives up on silent connections."""
        text, reason, usage = [], None, {}
        body = {"model": model, "messages": messages, "max_tokens": max_tokens, "temperature": temperature,
                "stream": True, "stream_options": {"include_usage": True}}
        if not think and self._switch:
            body["chat_template_kwargs"] = {"enable_thinking": False}
        async with self._http().stream("POST", self.base + "/chat/completions", json=body,
                                       headers={"Authorization": f"Bearer {self.key}"}) as r:
            if r.status_code in (400, 422) and "chat_template_kwargs" in body:
                self._switch = False  # this service does not know it: ask plainly
                return await self._stream(model, messages, max_tokens, temperature)
            if r.status_code in (401, 402, 403) and self.gateway:
                # the order's gateway turned us away (key gone, budget spent): its calls go to our own service again, so a build or the
                # live app's reader does not stop on it. Unreachable: the caller tries again, now there
                self.gateway, self._offered = None, None
                raise Unreachable(f"{model}: the order's model gateway refused (HTTP {r.status_code}); back to the default service")
            if r.status_code != 200:
                raise (Unreachable if r.status_code in (408, 429) or r.status_code >= 500 else LLMError)(f"{model}: HTTP {r.status_code} {(await r.aread()).decode(errors='replace')[:200]}")
            async for line in r.aiter_lines():
                if not line.startswith("data:") or line[5:].strip() == "[DONE]":
                    continue
                try:
                    d = json.loads(line[5:])
                except json.JSONDecodeError:
                    continue
                if d.get("error"):
                    raise LLMError(f"{model}: {str(d['error'])[:200]}")
                usage = d.get("usage") or usage
                for c in d.get("choices") or []:
                    text.append((c.get("delta") or {}).get("content") or "")
                    reason = c.get("finish_reason") or reason
        if reason is None:
            raise LLMError(f"{model}: the answer broke off")
        return "".join(text), reason, usage

    async def text(self, role, system, user, *, max_tokens=24000, temperature=0.2, timeout=420, check=None, hedge_after=150, think=True, start=0, only=False, others_think=True):
        """The first usable answer along the role's route. check(text) returns the value to hand back, or raises ValueError: then
        that model is told what was wrong and tries once more. A model that is slow gets company from the next one, and one that
        spent everything on thinking is asked again without it. start: begin further down the route. only: that one model and nobody
        else, and no waiting for a service that refuses. others_think=False: only the first model may think at length."""
        async def ask(model, wait, think):
            await asyncio.sleep(wait)
            messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
            for last in (False, True):
                try:
                    out = await self._once(role, model, messages, max_tokens, temperature, timeout, think)
                except Empty:
                    if not think:
                        raise
                    think = False
                    out = await self._once(role, model, messages, max_tokens, temperature, timeout, think)
                if check is None:
                    return out
                try:
                    return check(out)
                except (ValueError, TypeError, AttributeError, KeyError, IndexError) as e:  # the last four: an answer of an odd shape
                    if not isinstance(e, ValueError):
                        e = f"wrong shape ({type(e).__name__}: {e})"
                    if last:
                        raise LLMError(f"{model}: {e}")
                    messages = messages[:2] + [{"role": "assistant", "content": out[-20000:]},
                                               {"role": "user", "content": f"That cannot be used: {e}. Send the full corrected answer."}]
        patience = time.time() + (120 if self.hurry else 600)
        for rest in (15, 30, 60, 60, 60, 60, 60, 60, 60, 60, 0):
            try:
                route = await self.route(role)
                start %= len(route)
                return await self._along(role, route[start:start + 1] if only else route[start:] + route[:start], ask, think, hedge_after, others_think)
            except Unreachable as e:  # no model at all could be reached: that passes, so the order waits
                if only or not rest or time.time() + rest > patience or self.until is not None and time.time() + rest > self.until - LEAST_S:
                    raise
                self.record({"role": role, "model": "none", "think": think, "outcome": "error", "tokens_in": 0, "tokens_out": 0, "seconds": rest,
                             "error": f"nothing reachable, waiting {rest} s: {str(e)[:150]}"})
                await asyncio.sleep(rest)

    async def _along(self, role, route, ask, think, hedge_after, others_think=True):
        queue = [(m, wait, think and (others_think or m == route[0])) for wait in (0, 5) for m in route]  # second lap after a short rest, e.g. for a rate limit
        errors, running, away = [], set(), True
        if self.hurry:
            hedge_after = min(hedge_after or 25, 25)
        if route and self._slow(route[0]) and len(route) > 1:  # every model was slow lately: start the next one soon
            hedge_after = min(hedge_after or HEDGE_SLOW_S, HEDGE_SLOW_S)
        try:
            while queue or running:
                if queue:
                    running.add(asyncio.create_task(ask(*queue.pop(0))))
                done, running = await asyncio.wait(running, timeout=hedge_after if queue else None, return_when=asyncio.FIRST_COMPLETED)
                for t in done:
                    if t.exception() is None:
                        return t.result()
                    if isinstance(t.exception(), BudgetSpent) or not isinstance(t.exception(), LLMError):
                        raise t.exception()
                    errors.append(str(t.exception()))
                    away = away and isinstance(t.exception(), Unreachable)
            raise (Unreachable if away else LLMError)("; ".join(errors[-6:]))
        finally:
            for t in running:
                t.cancel()

    async def json(self, role, system, user, check=None, **kw):
        def parse(t):
            v = find_json(t)
            return check(v) if check else v
        return await self.text(role, system + "\nReply with JSON only.", user, check=parse, **kw)

    async def fast_json(self, role, system, user, check, hedge_after=8.0, timeout=40.0, think=True):
        """Live traffic: if the first model is slow, the next starts too; the first good answer wins."""
        models = await self.route(role)

        async def ask(m):
            return check(find_json(await self._once(
                role, m, [{"role": "system", "content": system}, {"role": "user", "content": user}], 4000, 0.0, timeout, think)))
        running, errors, queue = set(), [], list(models) * 2
        try:
            while queue or running:
                if queue:
                    running.add(asyncio.create_task(ask(queue.pop(0))))
                done, running = await asyncio.wait(running, timeout=hedge_after if queue else None,
                                                   return_when=asyncio.FIRST_COMPLETED)
                for t in done:
                    if t.exception() is None:
                        return t.result()
                    errors.append(repr(t.exception())[:200])
            raise LLMError("; ".join(errors))
        finally:
            for t in running:
                t.cancel()


class _Free:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


def find_json(text: str):
    """The JSON value in a model's answer, with or without a code fence."""
    cands = re.findall(r"```(?:json)?\s*\n(.*?)```", text, re.S)[::-1] + [text]
    for c in cands:
        c = c.strip()
        for opener in ("{", "["):
            i = c.find(opener)
            if i >= 0 and (opener == c[:1] or c[:1] not in "{["):
                try:
                    return json.JSONDecoder().raw_decode(c[i:])[0]
                except json.JSONDecodeError as e:
                    err = e
    raise ValueError(f"not valid JSON ({locals().get('err', 'none found')})")
