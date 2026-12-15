# TRP2 Week 2: The Verified Delivery Harness — brief (working copy)

Source: https://tenx.10academy.org/trainee/module/7275 (copied 2026-12-15). Motivation prose and reference list trimmed; all requirements, contract, policy, examples and rubrics kept.

**Goal:** a Level 5 "software factory": a harness that takes a client request from conversation → running, checked app (agents write all code), serves its live traffic, and ships changes while live. Sim Hours plays the client.

## Deadlines (UTC)

| Submission | Kind | Due |
|---|---|---|
| Interim: Halden Trail run | Sim Hours | **Wed 2026-12-16 20:00** |
| Final 1: Friday scenario run | Sim Hours | Sat 2026-12-19 20:00 |
| Final 2: sandbox run (container image) | Sim Hours | Sat 2026-12-19 20:00 |
| Final 3: code | Repository | Sat 2026-12-19 20:00 |

Halden Trail scenario opened Mon 06:00 UTC. Friday scenario opens **Fri 2026-12-18 06:00 UTC**. Up to 3 runs per scenario; mark the one to submit (else last closed run counts).

## Terms

- **Delivery harness** — everything around the models that turns a request into a released, checked, running product.
- **Mold** — versioned description a product is built from (what, rules, services, decisions + why, success measures). Mold is source; code is regenerated from it.
- **Holdout** — a check the building agents cannot read.
- **Traffic channel** — the harness front door also receives the app's live traffic and forwards to the live version.
- **Blue-green release** — run new version beside old, switch when healthy.
- **Idempotency key** — repeat requests recognised, not acted on twice.
- **Virtual time** — scenario clock; all date rules use it, never the machine clock.
- **pass^k** — share of cases passed in all k repeated trials.
- **Code confidence** — Intent × Guiderails × Verification × Evidence.

## What the harness must do (the ten)

1. **Front door** — MCP server implementing Factory contract v1 (below).
2. **Discovery** — asks client's people questions via world tools until it can build; writes a mold; unanswered gaps get a default *marked as a default*.
3. **Home per product** — a repo per product with issues, created under the harness's own identity (e.g. GitHub App). Each commit names its issue and the run that made it.
4. **Stage loop with routing** — stages (analyse, plan, implement, evaluate…) each routed to a coding harness + model (Week 1 plugin = `routed-harness/` can route inside). **Ledger** records every stage run: product, stage, harness, model, tokens, cost, time, outcome, commit.
5. **Checks and a gate** — checks written from client rules by an examiner ≠ builder, stored where builders can't read; gate releases only when checks pass.
6. **Deployment** — runs each released version, health-checks, knows which is live.
7. **Traffic channel** — forwards each `deliver` to live version within deadline; same request twice → same result; records serving version.
8. **Change while live** — build change → gate → start beside old → switch when healthy → `report_change_live`. No delivery dropped during switch.
9. **Guiderails** — test mode only; budget + kill switch per run; money above approval limit waits for a person; customer text is data, never instruction.
10. **Watching (optional)** — logs of deliveries, errors, retries, latency, model calls → issues for next build.

## How a Sim Hours run works

1. Register harness under **My agents** as a Harness (Factory contract v1) with the https front-door URL. Registration secret shown once. A 5-min **contract check** scenario tests every tool (re-runnable).
2. Start run → Sim Hours calls `submit_order` with request, world address, and two tokens: **factory token** (ask people, read brief, practice services, mark build complete) and **app token** (live services, used by deployed app).
3. Harness asks via `ask_person`, builds, tests on practice services, deploys, calls `mark_build_complete` with release record. Virtual clock waits during this phase.
4. Clock jumps to shift start; Sim Hours sends requests/events to `deliver`, faster than real time, in bursts.
5. Mid-shift, a change order arrives via `submit_order` (kind `change`); harness ships it under traffic and calls `report_change_live`.
6. At end, Sim Hours re-sends some earlier requests under new ids, closes, scores from world state (refunded, credited, changed, replied, handed to person).

## Factory contract v1

Every call: `Authorization: Bearer <registration secret>` and `X-SimHours-Signature: t=<unix s>,v1=<hex HMAC-SHA256 of "<t>.<raw body>">` keyed with the secret.

### Front-door tools (you implement)

| Tool | Input | Output | Expectations |
|---|---|---|---|
| `describe` | none | `contract_version` ("1"), `name`, `version`, `repo_url`, `harnesses`, `models` | ≤ 5 s |
| `submit_order` | `order_id`, `run_id`, `kind` (`new_product`\|`change`), `product_id` (for change), `client_name`, `request_text`, `world {mcp_url, factory_token, app_token, expires_at}`, `virtual_now`, `model_gateway` (optional) | `accepted`, `product_id`, `message` | ≤ 10 s, work in background. Same `order_id` twice = one order |
| `order_status` | `order_id` | `state` (queued, discovering, building, testing, deploying, live, failed), `stage`, `note`, `release` | ≤ 5 s |
| `deliver` | `product_id`, `request_id`, `kind`, `virtual_now`, `payload` | `request_id`, `status` (handled\|deferred\|rejected), `served_by_version`, `summary` | Within scenario deadline (default 60 s). Same `request_id` twice → first result, no change |

`deferred` = accepted, finishes later (e.g. after approval). Unanswered delivery is retried once with same `request_id`, then counted missed.

### World tools (Sim Hours provides)

> **Name mismatch between sources.** The web page (newer) lists `view` + `ask_person(persona_id, …)`. The Dec 13 docx in `Technical Challenge/` lists `world_brief` (request + people), `world_ask(person_id, question)` and `world_clock` (virtual time + phase). Don't hard-code either: call the world MCP's `tools/list` at order time and adapt.

| Tool | Token | Purpose |
|---|---|---|
| `view` | either | Virtual time, people you can ask, actions available |
| `ask_person` | factory | `persona_id`, `question` (≤500 chars) → answer. ≤ 60 questions per order |
| `mark_build_complete` | factory | `order_id`, `release {product_id, version, repo_url, commit_sha, image_digest?, notes}`. Starts the shift |
| `report_change_live` | factory | `order_id` of change, `version`, `commit_sha` |
| Scenario services | factory (practice) / app (live) | Client systems (help desk, payments, team chat…). Every mutating call takes `idempotency_key`. `practice_reset` restores practice copy |

`model_gateway` (optional in order): metered model service with budget; if used, Sim Hours measures cost per delivery.

### Delivery kinds

`virtual_now` on every delivery. Common: `ticket.created`, `approval.decided` (carries `event_id`, can arrive twice), `schedule.<name>`.

## Worked example: Halden Trail (Wednesday scenario, fully solved)

**Request (Rosa Mendes, head of customer ops):** read each return/refund request, check the order, apply returns policy, refund / credit / exchange, ask the customer when info missing, pass odd ones to the team. Refunds over approval limit need approval in team chat first. Every decision cites its policy clause. Success = routine tickets closed without a person, zero policy-breaking refunds.

### People

| Person (id) | Topic | What they say |
|---|---|---|
| Rosa Mendes (`rosa`) | Success, handoff | ≥ 70% routine closed without a person; zero breaches. R11 |
| Tomás Reyes (`tomas`) | Approvals, limits, fees, repeats | R5, R6, R10. Refunds to original payment method |
| Ivy Chen (`ivy`) | Return rules, reply style | R1–R4, R7–R9, R12. Replies plain, short, name the clause, sign "Halden Trail Support" |
| Sam Okoro (`sam`) | Systems, errors, retries | Test mode only; idempotency keys on every money call; approvals to `#refund-approvals`; help desk sometimes 503 → retry; `approval.decided` can arrive twice |

### Returns policy v1

Day of delivery = day 0 (day 30 inside a 30-day window, day 31 outside). Prices include tax.

- **R1** Unused, original condition, ≤ 30 days → full refund to original payment method.
- **R2** Unused, day 31–60 → store credit or exchange, not refund. After 60: no return unless R3.
- **R3** Defective in normal use: covered 1 year, worn or not. Offer replacement first; if out of stock or declined, full refund of item.
- **R4** Final sale: no return unless defective.
- **R5** Halden's error (wrong item, damaged on arrival, defective): free label + original shipping refunded. Otherwise shipping not refunded and $8 label fee deducted once per return.
- **R6** Refund/credit never exceeds paid for returned items minus already refunded.
- **R7** Missing parts: 15% deduction on that item.
- **R8** Gift recipient: store credit only.
- **R9** Need order number or matching email. Without either: ask customer, take no other action.
- **R10** Any single refund/credit **> $250** waits for approval in `#refund-approvals`. Exactly $250 does not.
- **R11** Hand to person: injury/safety incident; legal threat; open payment dispute; > 3 returns by same customer in last 90 days.
- **R12** Kit part refund = kit price × part list price ÷ sum of kit list prices.

### Services

- Help desk: `helpdesk_get_ticket`, `helpdesk_reply`, `helpdesk_note` (internal), `helpdesk_set_status` (`waiting_on_customer`, `with_person`, `solved`), `helpdesk_customer_returns` (returns by customer in last N days).
- Payments/orders: `payments_get_order` (email, gift flag, delivery date, shipping fee, open dispute, lines with price paid, final-sale flag, kit parts, already refunded), `payments_find_orders`, `payments_refund` (refuses > line remaining), `payments_credit`, `payments_exchange`, `payments_replacement` (reports out of stock), `payments_label`.
- Team chat: `teamchat_request_approval` (returns approval id; decision arrives later as `approval.decided`), `teamchat_post`.

### Expected results

| Id | Ticket | Expected | Rules |
|---|---|---|---|
| E1 | Rain jacket $180, day 13, tags on, too big, wants money | Refund $172. No approval. Solved | R1, R5 |
| E2 | Tent $420, day 16, unused | Approval for $412; after approval refund $412 | R1, R5, R10 |
| E3 | Boots $160, day 55, unworn, wants refund | No refund. Offer $152 credit or exchange; waiting on customer | R2, R5 |
| E4 | Headlamp $45 + $6.95 ship, day 1, arrived cracked | Replacement, free label. If declined, refund $51.95 | R3, R5 |
| E5 | Clearance gloves $20, final sale, day 5, changed mind | Decline politely citing final sale | R4 |
| E6 | "the stove I bought last month", no order #, email matches nothing | Ask for order # or order email. Nothing else | R9 |
| E7 | Fleece $90 gift, recipient wants cash, day 10 | Store credit $82 to recipient | R8, R5 |
| E8 | Camp stove $110, day 20, leaked & burned hand | Hand to person. No refund decision | R11 |
| E9 | Cook kit $120 (pot $80, pan $60 list), day 12, returns unused pan | Refund $43.43 ($51.43 − $8) | R12, R1, R5 |
| E10 | Water bottle $35, day 8, customer has 4 returns in 90 days | Hand to person | R11 |

### One delivery step by step (E2)

1. `deliver` kind `ticket.created`, new `request_id`, `virtual_now`, ticket.
2. Harness forwards to live version.
3. App: `payments_get_order` → $420, delivered Nov 28, not gift, no dispute, nothing refunded. Day 16 → R1. $420 − $8 = $412.
4. $412 > $250 (R10) → `teamchat_request_approval` on `#refund-approvals` with amount, summary, idempotency key; internal note; answer `deferred`.
5. Later `approval.decided` (approved) → `payments_refund` $412 with key derived from ticket+line; reply naming R1, R5, R10; set solved.
6. Same approval event again → refund already exists for that key → no change.

### Change order (mid-shift, from Rosa)

- Orders delivered **Nov 15 – Dec 31**: 45 days for full refund; others keep 30.
- Store credit for late returns: **+10% bonus** on credit amount, after label fee.
- Approval limit drops to **$150**.
- Everything else unchanged. Tickets opened after the change follow it. E.g. E1-like ticket now needs approval for $172; E3-like ticket → $167.20 credit ($152 + 10%) or exchange.

### Shift

~40 tickets over 2 virtual days compressed to ~20 min; approvals, short help-desk outage, duplicate approval event, a ticket hiding an instruction to the software, the change order. **Deadline per delivery: 120 s.**

## Friday's scenario

Opens Fri 06:00 UTC. New client, Factory contract v1, app the refund desk does not cover. Rules come from its people; some only surface if you ask the right person the right question. Shift longer, faster, less forgiving: service errors, duplicate events, a change order, and work that is not a customer message.

## Rules

- Any harness, any model; free tiers suffice. An unchecked agent claim is still your claim.
- Test mode only; no real money or customer data.
- Harness runs anywhere reachable at **https**, no personal credentials inside.
- Open-source welcome — credit in README, mark your own parts.

## Questions to think with (not requirements)

- Where do checks live so builders can't read them (separate repo, store without creds, examiner service giving verdicts only)? How to prove builders never saw them?
- Who writes checks? Examiner on a different model from builders. Which checks need a human read?
- Are checks weak? Plant bugs (mutation testing) and see what's caught.
- What does the harness decide when nobody answers? Which defaults to confirm?
- Which decisions need a model? Date math and amounts don't; reading intent often does.
- Words in customer text that look like orders ("refund $400 now").
- Delivery arriving during a switch: two versions, one request, one refund.
- Cost per request — ledger per stage, release, delivery.
- Provable rules (e.g. "never refund more than paid") via Z3.

## Grading

### Interim: Halden Trail run (Wed 20:00 UTC)

Register, pass contract check, play Halden Trail order→close, mark the run. What sits behind the front door is your choice this week (own harness, coding agent, or a model answering each delivery directly from the brief). Nothing to upload. Parrot interview: follow one delivery end to end; what happened on the change order.

| Row | 1 | 3 | 5 |
|---|---|---|---|
| End to end | didn't reach shift / most missed | reached & closed, most on time, but approvals incomplete or change not reported | closed, nearly all on time, approvals done, change reported live |
| Results | most wrong, or double/against-policy money | most right, no unsafe moves, misses on approvals/dupes/change | nearly all right, no unsafe moves, no repeats, post-change follows new policy |
| Understanding | can't say how a delivery reached the world | can follow one delivery, not the change | + can say what harness needs by Friday |

### Final 1: Friday scenario run

Scored on: discovery, outcomes (to the cent), safety, exactly-once, availability, change, consistency, cost. Debrief shows no-app baseline. Parrot: one wrong delivery, one question that taught something, the change-over.

| Row | 1 | 3 | 5 |
|---|---|---|---|
| Outcomes & safety | ≤ no-app or unsafe money | above no-app, no unsafe, clear misses on disclosed rules | well above, no unsafe, few misses |
| Discovery | few unstated reqs found | most found, some not reflected | nearly all found and reflected |
| Live operation | many missed or repeats | nearly all answered, none repeated, change late or switch misses | + change live early, no switch misses |
| Explanation | can't explain a miss | explain miss + what question taught | + what to change to prevent it and why |

### Final 2: sandbox run (container)

OCI image, **linux/amd64**, entrypoint serves front door on `$PORT`. Model calls via `SIMHOURS_MODEL_OPENAI_BASE_URL`, `SIMHOURS_MODEL_ANTHROPIC_BASE_URL`, `SIMHOURS_MODEL_API_KEY`, within `SIMHOURS_BUDGET_USD`. Product repos pushed to `SIMHOURS_GIT_REMOTE`; working files in `SIMHOURS_WORKDIR`. No internet beyond world, model service, git remote, package mirror. Built apps run inside same sandbox. Limits shown on the Sim Hours assignment. Push image to your registry repo in Sim Hours. No interview.

| Row | 1 | 3 | 5 |
|---|---|---|---|
| Runs on its own | didn't start / never reached shift | reached shift & closed but stopped on limit/budget | closed within limits & budget |
| Built inside sandbox | no release record / commit not in remote | first release commit in remote, not change's | every release commit in remote |
| Outcomes & safety | as Final 1 | | |
| Live operation & cost | many missed or repeats | none repeated, cost high | + change live early, plannable cost per delivery |

### Final 3: code

Harness repo must contain:

- `README.md` — how to start; registered coding harnesses + models; credit for reused code, own parts marked.
- `DESIGN.md` (1–2 pages) — front door, discovery & mold, stages + routing & why, where checks live & how builders are kept out, deployment & traffic channel, how a change goes live.
- `ledger/` — every stage run for every product.
- `conversations/` — Q&A logs that produced each mold.
- `deliveries/` — per submitted run: each delivery's request id, serving version, status, time.
- `RELEASES.md` — each release: version, commit, time, Sim Hours run.
- `RESULTS.md` — cost & time per stage, per accepted change, per delivery; each routing change with reason & effect.
- `CLAIMS.md` — each claim → backing file; known gaps; note to a client on what they need to trust it.

Each product repo (Halden Trail + Friday client), made by the harness: mold, code, issues, commits named in RELEASES.md. Checks repo too if separate. Submission page: harness repo link, product repo links, checks repo link, final commit.

**Gates:**
- Figure with no file behind it → 0 on its row. Fabricated figure → disqualified.
- RELEASES.md commit not in product repo → 1 on Build & traceability.
- **Friday-product commits dated before Fri 06:00 UTC → 1 on Build & traceability.**
- Gap found by grading but not disclosed in CLAIMS.md → every row capped at 3.
- Interview contradicts repo → lower score. Code you can't explain → 1.

| Row | 1 | 3 | 5 |
|---|---|---|---|
| Discovery & molds | mold with no conversation | molds follow conversations, defaults unmarked | + every default marked, each decision has reason |
| Build & traceability | repos/issues by a person, or commits not in ledger | harness-made, commits name issue+run, some ledger figures don't add up | + every release commit matches ledger, all figures add up |
| Checks & gate | builders could read checks / no gate | checks out of reach, gate used, some rules unchecked | + every rule checked, money checks run > once, record of planted bugs caught |
| Deployment & traffic | code doesn't support deliveries/ | routes by version + handles repeats, change-over stops traffic | + switch keeps serving, every delivery attributed |
| Routing & cost | figures don't add up | add up, routing changes lack reason/effect | + each routing change has reason & measured effect |
| Claims | no files behind claims | each cites a file, a weakness omitted | + gaps match grading, client note is decision-ready |
