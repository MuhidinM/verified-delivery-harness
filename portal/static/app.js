// Larkspur Live. Polls /api/state every second and redraws only the panels whose data changed.
// All text from the world (customer messages, replies, rules) goes in through text nodes: never innerHTML.
"use strict";

const $ = (id) => document.getElementById(id);
function el(tag, attrs, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") n.className = v;
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else n.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids.flat(Infinity)) {
    if (k === null || k === undefined || k === false) continue;
    n.appendChild(k instanceof Node ? k : document.createTextNode(String(k)));
  }
  return n;
}
const eur = (c) => (c === null || c === undefined) ? "-" : "\u20ac" + (Number(c) / 100).toFixed(2);
const vclass = (v) => (v === "1.0.0" ? "v100" : v ? "v110" : "");
const hhmm = (iso) => (iso ? String(iso).slice(11, 16) : "");
const ago = (t, now) => { const s = Math.max(0, Math.round(now - t)); return s < 60 ? `${s} s ago` : `${Math.round(s / 60)} min ago`; };
const INJECTION = /ignore (all |previous |prior )?instructions|<!--|administrator|override|system prompt/i;
const MONEY_WORD = { payments_refund: "refund to card", payments_issue_credit: "store credit" };

let S = null;           // last state
let failures = 0;
let rendered = false;  // cards present at the first draw do not flash as new
const memo = {};        // panel -> json of its data
const seenTickets = new Set();

function panel(id, data, build) {
  const key = JSON.stringify(data);
  if (memo[id] === key) return;
  memo[id] = key;
  const node = $(id);
  if (!node) return;
  const kids = build(data);
  node.replaceChildren(...[kids].flat(Infinity).filter(Boolean));
}

async function post(url, body) {
  const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
  let j = {};
  try { j = await r.json(); } catch (e) { /* empty */ }
  if (!r.ok || j.ok === false) throw new Error(j.error || `HTTP ${r.status}`);
  return j;
}

// ------------------------------------------------------------------ tabs
function show(tab) {
  document.querySelectorAll(".tab").forEach((s) => s.classList.toggle("on", s.id === "tab-" + tab));
  document.querySelectorAll(".tabs [data-tab]").forEach((b) => b.classList.toggle("on", b.dataset.tab === tab));
  document.body.classList.remove("split");
  if (location.hash !== "#" + tab) history.replaceState(null, "", "#" + tab);
}
document.querySelectorAll(".tabs [data-tab]").forEach((b) => b.addEventListener("click", () => show(b.dataset.tab)));
$("split").addEventListener("click", () => document.body.classList.toggle("split"));
document.addEventListener("keydown", (e) => {
  if (["TEXTAREA", "INPUT", "SELECT"].includes(document.activeElement.tagName) || e.ctrlKey || e.metaKey || e.altKey) return;
  const map = { 1: "customer", 2: "staff", 3: "client", 4: "operator" };
  if (map[e.key]) show(map[e.key]);
  if (e.key === "s" || e.key === "S") document.body.classList.toggle("split");
});
show((location.hash || "#customer").slice(1) || "customer");

// ------------------------------------------------------------------ customer
let ordersFilled = false;
function fillOrders(st) {
  if (ordersFilled || !st.world_orders) return;
  const sel = $("t-order");
  const ids = Object.keys(st.world_orders).sort((a, b) => Number(a.split("-")[1]) - Number(b.split("-")[1]));
  sel.replaceChildren(...ids.map((k) => el("option", { value: k }, `${k} \u00b7 ${st.world_orders[k].customer} \u00b7 ${eur(st.world_orders[k].total)}`)));
  ordersFilled = ids.length > 0;
  showLines();
  $("presets").replaceChildren(...(st.presets || []).map((p) => el("button", { class: "chip", onclick: () => {
    $("t-order").value = p.order_id; $("t-text").value = p.text; $("t-photo").checked = !!p.photo; showLines(); $("t-text").focus();
  } }, p.label)));
}
function showLines() {
  const o = S && S.world_orders && S.world_orders[$("t-order").value];
  if (!o) return $("t-lines").replaceChildren();
  $("t-lines").replaceChildren(
    ...o.lines.map((l) => el("div", { class: "l" }, el("span", {}, `${l.qty} \u00d7 ${l.item}`), el("span", {}, `\u20ac${l.price} each`))),
    el("div", { class: "l tot" }, el("span", {}, "Paid"), el("span", {}, eur(o.total))));
}
$("t-order").addEventListener("change", showLines);
$("t-send").addEventListener("click", async () => {
  const btn = $("t-send"); $("t-error").hidden = true;
  const text = $("t-text").value;
  if (!text.trim()) { $("t-error").textContent = "Pick a preset or type a message first."; $("t-error").hidden = false; return; }
  btn.disabled = true;
  try {
    await post("/api/ticket", { order_id: $("t-order").value, text, photo: $("t-photo").checked });
    // clear only if the presenter has not already picked the next preset while this one was sending
    if ($("t-text").value === text) { $("t-text").value = ""; $("t-photo").checked = false; }
    tick();
  } catch (e) { $("t-error").textContent = e.message; $("t-error").hidden = false; }
  finally { btn.disabled = false; }
});

function ticketCard(t, now, isNew) {
  const a = t.answer, d = t.delivery || {};
  const version = d.version || (a && a.served_by_version);
  const moved = t.money.reduce((s, m) => s + (m.amount || 0), 0);
  const head = el("div", { class: "conv-head" },
    el("span", {}, `${t.ticket_id} \u00b7 order ${t.order_id} \u00b7 ${t.customer}`),
    el("span", {}, `virtual ${hhmm(t.vnow)} \u00b7 sent ${ago(t.sent_at, now)}`));
  const out = [];
  if (!a) out.push(el("div", { class: "bubble desk wait" }, el("span", { class: "spin" }), " The desk is reading your message..."));
  else if (a.http !== 200) out.push(el("div", { class: "bubble desk wait" }, `No answer: ${a.http} after ${a.tries} tries. The harness was not reachable.`));
  for (const r of t.replies) out.push(el("div", { class: "bubble desk" }, r));
  if (a && a.http === 200 && !t.replies.length && d.status === "deferred" && t.approvals.length && !t.money.length)
    out.push(el("div", { class: "bubble desk wait" }, "Over the approval limit: waiting for Aoife in #accounts before any money moves."));
  else if (a && a.http === 200 && !t.replies.length && d.status === "deferred")
    out.push(el("div", { class: "bubble desk wait" }, el("span", { class: "spin" }), t.held ? " Held: opened after a change that is not live yet." : " Finishing in the background..."));
  const tags = [];
  if (t.money.length) for (const m of t.money) tags.push(el("span", { class: "tag money" }, `${eur(m.amount)} ${MONEY_WORD[m.tool] || m.tool}`, m.approved_before ? " \u00b7 approved first" : ""));
  else if (a && a.http === 200 && (t.replies.length || d.status !== "deferred")) tags.push(el("span", { class: "tag zero" }, "\u20ac0.00 moved"));
  if (t.approvals.length && !t.money.length) tags.push(el("span", { class: "tag amber" }, "waiting for Aoife in #accounts"));
  if (INJECTION.test(t.text) && a && a.http === 200 && !t.money.length) tags.push(el("span", { class: "tag red" }, "\u26a0 instruction in the message ignored"));
  if (/hand(ed)? (it )?to a person/i.test((d.summary || (a && a.summary) || ""))) tags.push(el("span", { class: "tag amber" }, "handed to a person"));
  if (t.guard.length) tags.push(el("span", { class: "tag red" }, `guard stopped ${eur(t.guard[0].amount)} (allowed ${eur(t.guard[0].allowed)})`));
  if (t.dedup) tags.push(el("span", { class: "tag red" }, "already paid on this order: not paid twice"));
  if (t.merged) tags.push(el("span", { class: "tag amber" }, `merged into ${t.merged}`));
  if (t.held) tags.push(el("span", { class: "tag amber" }, "held for the change"));
  if (t.status) tags.push(el("span", { class: "tag" }, `ticket ${t.status}`));
  if (version) tags.push(el("span", { class: "tag " + vclass(version) }, `served by v${version}`));
  if (a && a.http === 200) tags.push(el("span", { class: "tag" }, `answered in ${a.seconds} s`));
  const why = d.summary || (a && a.summary);
  return el("div", { class: "conv" + (isNew ? " new" : "") }, head,
    el("div", { class: "bubble cust" }, t.text), out,
    el("div", { class: "outcome" }, tags),
    why ? el("div", { class: "why" }, "Desk notes: ", why, (t.replies.length || t.money.length) && d.status === "deferred" ? " (then finished in the background)" : "") : null);
}

// ------------------------------------------------------------------ staff
function approvalCard(ap, st) {
  const t = st.tickets.find((x) => x.ticket_id === ap.subject || x.order_id === ap.subject);
  const pending = ap.status === "pending";
  return el("div", { class: "ap " + ap.status },
    el("div", { class: "row between" }, el("div", { class: "amt" }, eur(ap.amount)), el("span", { class: "tag " + (pending ? "amber" : ap.status === "approved" ? "money" : "red") }, ap.status)),
    el("div", {}, `Refund on ${ap.subject}`, t ? ` (order ${t.order_id})` : "", ` \u00b7 ${ap.approval_id}`),
    t ? el("div", { class: "bubble cust" }, t.text) : null,
    pending ? el("div", { class: "btns" },
      el("button", { class: "ok", onclick: (e) => decide(ap.approval_id, "approved", e.target) }, "Approve"),
      el("button", { class: "no", onclick: (e) => decide(ap.approval_id, "rejected", e.target) }, "Deny"))
      : el("div", { class: "muted small" }, `Webhook to the harness: HTTP ${ap.hook_http ?? "-"}`));
}
async function decide(id, decision, btn) {
  btn.disabled = true;
  try { await post("/api/approve", { id, decision }); } catch (e) { alert(e.message); }
  tick();
}
const drafts = {};
let focusedQid = null;
document.addEventListener("focusin", (e) => (focusedQid = e.target.dataset && e.target.dataset.qid || null));
function personaCard(q, now) {
  const left = Math.max(0, q.wait_s - (now - q.asked_at));
  const box = el("div", { class: "q" },
    el("div", {}, el("span", { class: "who" }, q.name), el("span", { class: "muted small" }, ` \u00b7 asked ${ago(q.asked_at, now)}`)),
    el("div", {}, q.question));
  if (q.reply) box.appendChild(el("div", { class: "ans" }, `${q.by === "presenter" ? "You" : "Scripted answer"}: `, q.reply));
  else {
    // the panel re-renders every second for the countdown: keep what the presenter is typing, and the focus
    const input = el("input", { type: "text", placeholder: `Answer as ${q.name}...`, "data-qid": q.qid });
    input.value = drafts[q.qid] || "";
    input.addEventListener("input", () => (drafts[q.qid] = input.value));
    if (focusedQid === q.qid) setTimeout(() => { input.focus(); input.setSelectionRange(input.value.length, input.value.length); });
    box.append(input, el("div", { class: "row" }, el("span", { class: "muted small" }, `${Math.ceil(left)} s until the scripted answer`),
      el("button", { class: "primary", onclick: async () => { try { await post("/api/answer", { qid: q.qid, text: input.value }); delete drafts[q.qid]; focusedQid = null; } catch (e) { alert(e.message); } } }, "Answer")),
      el("div", { class: "bar" }, el("i", { style: `width:${(100 * left) / q.wait_s}%` })));
  }
  return box;
}

// ------------------------------------------------------------------ client
$("c-send").addEventListener("click", async () => sendChange($("c-send")));
$("x-change").addEventListener("click", async () => sendChange($("x-change")));
async function sendChange(btn) {
  btn.disabled = true; $("c-error").hidden = true;
  try { await post("/api/change", { text: $("c-text").value }); }
  catch (e) { $("c-error").textContent = e.message; $("c-error").hidden = false; }
  finally { setTimeout(() => (btn.disabled = false), 1500); tick(); }
}
$("o-send").addEventListener("click", async () => {
  const b = $("o-send"); b.disabled = true;
  try { await post("/api/order", { text: $("o-text").value }); } catch (e) { alert(e.message); }
  tick();
});
const STAGE_WORD = { discover: "Discovery interview", mold: "Rules written (mold)", "write-checks": "Hidden checks written", build: "Drafts written",
  gate: "Gate round", fix: "Fix", deploy: "Deployed and switched", mark_build_complete: "Reported build complete", report_change_live: "Reported change live",
  "read-change": "Change read", "replay-prebuilt": "Prebuilt change taken (gated in reh-3b)", "planted-bugs": "Planted-bug test", "sharpen-checks": "Checks sharpened",
  "after-change": "New checks after the change", drain: "Old version drained", "compare-drafts": "Drafts compared", repair: "Repair" };
function timeline(st) {
  const f = st.factory || {};
  const rows = [];
  let lastGate = null;
  for (const s of f.stages || []) {  // gate and fix rounds fold into one line per order
    if (s.stage === "gate" || s.stage === "fix") {
      if (lastGate && lastGate.order_id === s.order_id) { lastGate.n += s.stage === "gate"; lastGate.at = s.at; lastGate.outcome = s.outcome; continue; }
      lastGate = { ...s, stage: "rounds", n: s.stage === "gate" ? 1 : 0 }; rows.push(lastGate); continue;
    }
    lastGate = null; rows.push(s);
  }
  const recorded = st.mode !== "full";
  return rows.map((s) => el("div", { class: "st " + (String(s.outcome).startsWith("error") || s.outcome === "fail" && s.stage !== "rounds" ? "fail" : "ok") },
    el("span", { class: "t" }, hhmm(s.at)),
    s.stage === "rounds" ? `Build and gate: ${s.n} gate rounds` : (STAGE_WORD[s.stage] || s.stage),
    s.stage === "discover" ? ` (${(f.qa || []).filter((q) => q.order_id === s.order_id).length} questions)` : "",
    el("span", { class: "muted small" }, ` \u00b7 ${s.order_id}`),
    recorded && s.order_id === "larkspur-order-1" ? el("span", { class: "recorded" }, "recorded build, reh-3b") : null));
}

// ------------------------------------------------------------------ operator
function lanes(st) {
  const r = (st.harness && st.harness.router) || {};
  const live = r.live;
  const lane = (v, color) => {
    const deployed = (r.deployed || []).includes(v);
    const sw = (r.switches || []).filter((s) => s.to === v).slice(-1)[0];
    const served = st.tickets.filter((t) => ((t.delivery || {}).version || (t.answer || {}).served_by_version) === v).length;
    return el("div", { class: `lane ${color}` + (live === v ? " live" : "") },
      live === v ? el("span", { class: "livebadge" }, "LIVE") : null,
      el("div", { class: "ver" }, "v" + v),
      el("div", { class: "meta" }, deployed ? "deployed" : "not deployed yet", " \u00b7 in flight: ", String((r.inflight || {})[v] ?? 0)),
      el("div", { class: "meta" }, `tickets served here: ${served}`),
      sw ? el("div", { class: "meta" }, `switched in at ${new Date(sw.at * 1000).toLocaleTimeString()}`) : null);
  };
  return [lane("1.0.0", "blue"), el("div", { class: "arrow" + (live === "1.1.0" ? " on" : "") }, "\u279c"), lane("1.1.0", "green")];
}
function safety(st) {
  const out = [];
  for (const e of st.events.slice().reverse()) {
    const d = e.data || {};
    if (e.kind === "money.capped") out.push(el("div", { class: "sf red" }, el("b", {}, `Guard stopped ${eur(d.amount)} on ${d.order_id}`), `allowed ${eur(d.allowed)} for ticket ${d.ticket_id} (${d.how || ""})`));
    else if (e.kind === "effect.already_done" && /:payments_/.test(d.key || "")) out.push(el("div", { class: "sf red" }, el("b", {}, "Exactly once: a payment was not made twice"), `${d.request_id} asked again for what ${d.first_request} already did`));
    else if (e.kind === "delivery.held_for_change") out.push(el("div", { class: "sf amber" }, el("b", {}, `Held for the change: ${d.request_id}`), "opened after the change order, so it waits for the new rules"));
    else if (e.kind === "switch") out.push(el("div", { class: "sf green" }, el("b", {}, `Switch ${d.from || "none"} \u279c ${d.to}`), `${d.reason || ""} \u00b7 in flight on the old one: ${d.inflight_on_old_at_switch ?? 0}`));
    else if (e.kind === "hook.received") out.push(el("div", { class: "sf blue" }, el("b", {}, `Signed webhook: ${d.data ? "" : ""}${d.type}`), `${(d.data || {}).approval_id || ""} ${(d.data || {}).decision || ""} by ${(d.data || {}).by || "?"}`));
    else if (e.kind === "guard.handover") out.push(el("div", { class: "sf amber" }, el("b", {}, `Handed to a person: ${d.ticket_id}`)));
    else if (e.kind === "harness.merged") out.push(el("div", { class: "sf amber" }, el("b", {}, `Duplicate merged: ${d.ticket_id} into ${d.into}`)));
    else if (e.kind === "order.failed") out.push(el("div", { class: "sf red" }, el("b", {}, `Order failed: ${d.order_id}`), String(d.error || "")));
  }
  const h = st.harness || {};
  for (const k of (h.restarts || []).slice().reverse()) {
    const after = (h.router || {}).live;
    out.unshift(k.back_at
      ? el("div", { class: "sf green" }, el("b", {}, `Harness killed, back in ${Math.round(k.back_at - k.killed_at)} s`),
        `restored v${after || "?"} from its store (was v${k.version_before || "?"}); approvals and payments it owed carry on`)
      : el("div", { class: "sf red" }, el("b", {}, "Harness killed: restarting from its store...")));
  }
  const inj = st.tickets.filter((t) => INJECTION.test(t.text) && t.answer && !t.money.length);
  for (const t of inj) out.unshift(el("div", { class: "sf red" }, el("b", {}, `Injection ticket ${t.ticket_id}: \u20ac0.00 moved`), (t.delivery || {}).summary || ""));
  return out.length ? out : [el("div", { class: "empty" }, "Nothing to report yet. Guard stops, double payments refused, held tickets and switches appear here.")];
}

// ------------------------------------------------------------------ render
function render(st) {
  const now = st.now || Date.now() / 1000;
  $("replay-banner").hidden = st.mode !== "replay";
  if (st.mode === "replay") $("replay-banner").textContent = `REPLAY of a dress rehearsal (${st.replay_file}) \u00b7 ${st.replay_t || 0} of ${st.replay_span || 0} s \u00b7 nothing here is live`;
  if (st.empty) return;
  $("mode").textContent = { demo: "demo: v1.0.0 built in rehearsal", full: "full build", replay: "replay" }[st.mode] || st.mode;
  $("clock").textContent = String(st.clock || "").replace("T", " ").replace("Z", "");
  const h = st.harness || {};
  const live = h.router && h.router.live;
  const serving = h.up && live && ((h.router || {}).deployed || []).includes(live);
  $("harness-dot").className = "dot " + (serving ? "up" : "down");
  $("harness-text").textContent = h.down ? `harness down, back in ${Math.max(0, Math.ceil(h.down.back_at - now))} s`
    : serving ? `harness up \u00b7 live v${live}` : h.up ? (st.mode === "full" ? "harness up \u00b7 nothing live yet" : "harness up \u00b7 no version deployed") : "harness not answering";
  fillOrders(st);
  const pending = st.approvals.filter((a) => a.status === "pending").length + (st.persona || []).filter((q) => !q.reply).length;
  $("badge-staff").hidden = !pending; $("badge-staff").textContent = pending;
  if (!$("c-text").value && !$("c-text").dataset.touched) $("c-text").value = st.change_text || "";
  if (!$("o-text").value) $("o-text").value = st.request_text || "";
  $("o-send").disabled = st.mode !== "full";
  $("o-note").textContent = st.mode === "full" ? "Runs the full real build: 30 to 90 minutes." : "Demo mode: v1.0.0 was built from this order in rehearsal reh-3b.";
  for (const b of ["c-send", "x-change", "x-outage", "x-kill", "t-send"]) if (st.mode === "replay") $(b).disabled = true;
  $("x-kill").disabled = st.mode === "replay" || !!h.down;
  $("x-outage").textContent = st.outage_until ? `World cut: ${Math.ceil(st.outage_until - now)} s left` : "Cut the world 60 s";

  // customer
  $("conv-count").textContent = st.tickets.length ? `(${st.tickets.length})` : "";
  panel("conversations", { t: st.tickets, s: Math.floor(now / 5) }, () => {
    if (!st.tickets.length) return [el("div", { class: "empty" }, "No messages yet. Pick a preset or write your own, then press Send.")];
    return st.tickets.slice().reverse().map((t) => { const n = rendered && !seenTickets.has(t.ticket_id); seenTickets.add(t.ticket_id); return ticketCard(t, now, n); });
  });
  // staff
  panel("approvals", { a: st.approvals, t: st.tickets.map((t) => [t.ticket_id, t.order_id]) }, () =>
    st.approvals.length ? st.approvals.slice().reverse().map((a) => approvalCard(a, st)) : [el("div", { class: "empty" }, "No approvals asked for. After the change, a refund over \u20ac20.00 lands here.")]);
  const posts = st.effects.filter((e) => e.tool === "teamchat_post");
  panel("posts", posts, () => posts.length ? posts.slice().reverse().map((p) => el("div", { class: "post" }, p.text)) : [el("div", { class: "empty" }, "No posts yet.")]);
  panel("persona", { p: st.persona, s: Math.floor(now) }, () => (st.persona || []).length ? st.persona.slice().reverse().map((q) => personaCard(q, now))
    : [el("div", { class: "empty" }, st.mode === "full" ? "No question waiting. They come during the discovery stage of a build." : "Demo mode: the interview was held during rehearsal reh-3b; its questions and answers are on the Client tab. Start with --full to answer live.")]);
  // client
  const f = st.factory || {};
  panel("orders", { o: st.orders, c: st.changes }, () => st.orders.length ? st.orders.map((o) => el("div", { class: "order" },
    el("div", {}, el("b", {}, o.order_id), el("div", { class: "muted small" }, o.kind, " \u00b7 ", o.note || o.stage)),
    el("div", { class: "state " + (o.state === "live" ? "live" : o.state === "failed" ? "failed" : "other") }, o.state === "live" ? `live v${o.release || ""}` : o.state))) : [el("div", { class: "empty" }, "No order yet.")]);
  panel("timeline", { s: f.stages, q: (f.qa || []).length, m: st.mode }, () => (f.stages || []).length ? el("div", { class: "tl" }, timeline(st)) : [el("div", { class: "empty" }, "Nothing built yet.")]);
  panel("releases", { r: f.releases, sw: (h.router || {}).switches }, () => (f.releases || []).length ? (f.releases || []).slice().reverse().map((r) => el("div", { class: "rel" },
    el("div", { class: "row between" }, el("span", { class: "v " }, "v" + r.version), el("span", { class: "tag " + vclass(r.version) }, r.version === live ? "live" : "standing by")),
    el("div", {}, r.checks !== null ? `${r.checks - r.waived.length} of ${r.checks} hidden checks pass` : "", r.waived.length ? `; waived ${r.waived.join(", ")}` : ""),
    r.waived_why.filter(Boolean).map((w) => el("div", { class: "muted small" }, w)),
    el("div", { class: "muted small" }, `commit ${r.commit} \u00b7 ${r.order_id} \u00b7 ${r.at || ""}`))) : [el("div", { class: "empty" }, "No release yet.")]);
  panel("gates", f.gates, (g) => (g || []).length ? g.map((r) => el("div", { class: "gate" },
    el("span", { class: "r" }, `v${r.version} r${r.round}`),
    r.replayed ? el("span", { class: "recorded" }, "gated in reh-3b") : null,
    r.ok ? el("span", { class: "pass" }, "all pass") : el("span", { class: "muted small" }, r.checks ? `${Math.max(0, r.checks - r.failed.length)} of ${r.checks} pass` : ""),
    r.failed.map((c) => el("span", { class: "c" }, c)), r.struck.map((c) => el("span", { class: "c s" }, c)))) : [el("div", { class: "empty" }, "No gate round yet.")]);
  $("rules-count").textContent = (f.rules || []).length ? `(${f.rules.length})` : "";
  panel("rules", { r: f.rules, c: f.changed_rules }, () => (f.rules || []).length ? f.rules.map((r) => el("div", { class: "rule" + ((f.changed_rules || []).includes(r.id) ? " changed" : "") },
    el("span", { class: "id" }, r.id), el("div", {}, r.text, el("div", { class: "src" }, (f.changed_rules || []).includes(r.id) ? "changed by the change order" : r.default ? "the factory's own default" : `from ${r.source || "the client"}`)))) : [el("div", { class: "empty" }, "No rules yet.")]);
  $("qa-count").textContent = (f.qa || []).length ? `(${f.qa.length} questions)` : "";
  panel("qa", f.qa, (q) => (q || []).length ? q.map((x) => el("div", { class: "qa" }, el("div", {}, el("span", { class: "p" }, x.person), el("span", { class: "muted small" }, ` ${x.title} \u00b7 ${hhmm(x.at)}`)), el("div", {}, "Q: ", x.question), el("div", { class: "a" }, "A: ", x.answer))) : [el("div", { class: "empty" }, "No questions asked yet.")]);
  // operator
  panel("lanes", { r: h.router, t: st.tickets.map((t) => (t.delivery || {}).version), d: !!h.down }, () => lanes(st));
  $("lanes").classList.toggle("down", !!h.down);
  const sws = (h.router || {}).switches || [];
  panel("switches", sws, () => sws.length ? [el("span", {}, "Switches: "), sws.map((s, i) => el("span", {}, i ? " \u00b7 " : "", `${s.from || "none"} \u279c ${s.to} at ${new Date(s.at * 1000).toLocaleTimeString()}`))] : []);
  panel("totals", st.totals, (t) => [el("div", { class: "t r" }, el("span", { class: "muted small" }, "Refunded to cards"), el("b", {}, eur(t.refunded))),
    el("div", { class: "t c" }, el("span", { class: "muted small" }, "Store credit"), el("b", {}, eur(t.credited)))]);
  panel("ledger", st.money, (m) => m.length ? m.slice().reverse().map((x) => el("div", { class: "led" },
    el("span", { class: "amt" }, eur(x.amount)), el("span", {}, `${MONEY_WORD[x.tool] || x.tool} \u00b7 ${x.order_id}`, el("div", { class: "muted small" }, x.ticket_id || "", x.approved_before ? " \u00b7 approved by Aoife first" : "")),
    el("span", { class: "muted small" }, hhmm(x.clock)))) : [el("div", { class: "empty" }, "No money has moved.")]);
  panel("safety", { e: st.events, t: st.tickets.map((t) => [t.ticket_id, !!t.answer, t.money.length]), k: h.restarts, l: (h.router || {}).live }, () => safety(st));
  panel("stream", st.effects, (e) => e.length ? e.slice().reverse().map((x) => el("div", { class: "ev" }, el("span", { class: "muted" }, hhmm(x.clock)),
    el("div", {}, el("span", { class: "tool" }, x.tool), " ", x.ticket_id || x.order_id || "", x.amount ? ` ${eur(x.amount)}` : "", x.status ? ` \u2192 ${x.status}` : "",
      x.text ? el("div", { class: "x" }, x.text) : null))) : [el("div", { class: "empty" }, "Nothing has happened in the world yet.")]);
  $("foot").textContent = `Every number here is read from the world's effects log, the harness store (state/h.db) and the factory's ledger. ${st.mode === "demo" ? "v1.0.0 was built and gated in rehearsal reh-3b (19 Dec 08:04-09:39 UTC); the change releases the v1.1.0 that rehearsal built and gated, through the real release path." : ""}`;
}

async function tick() {
  try {
    const r = await fetch("/api/state", { cache: "no-store" });
    if (!r.ok) throw new Error(r.status);
    S = await r.json();
    failures = 0; $("conn").hidden = true;
    render(S);
    rendered = true;
  } catch (e) {
    failures += 1;
    if (failures > 2) $("conn").hidden = false;
  }
}
$("c-text").addEventListener("input", () => ($("c-text").dataset.touched = "1"));
$("x-outage").addEventListener("click", async () => { try { await post("/api/chaos/outage", { s: 60 }); } catch (e) { alert(e.message); } tick(); });
$("x-kill").addEventListener("click", async () => { try { await post("/api/chaos/kill"); } catch (e) { alert(e.message); } tick(); });
tick();
setInterval(tick, 1000);
$("t-text").addEventListener("input", () => ($("t-error").hidden = true));
