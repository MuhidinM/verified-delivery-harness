"""Persistent store (SQLite, WAL). Survives restarts, so idempotency survives restarts.

Tables
  orders        order_id -> order record + state (Same order_id twice = one order)
  deliveries    request_id -> first result (Same request_id twice = first result)
  money         idempotency_key -> executed money/label/replacement call and world reply
  approvals     approval_id -> ticket, pending plan, decision
  tickets       ticket_id -> last outcome (re-sent tickets do not act twice)
  kv            live version pointer and other small state
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
create table if not exists orders(order_id text primary key, run_id text, kind text, product_id text,
  body text, state text, stage text, note text, release text, created real, updated real);
create table if not exists deliveries(request_id text primary key, product_id text, kind text, virtual_now text,
  payload text, result text, served_by_version text, status text, started real, finished real, ms integer);
create table if not exists money(key text primary key, op text, ticket_id text, payload text, reply text,
  version text, at real);
create table if not exists approvals(approval_id text primary key, ticket_id text, plan text, version text,
  state text, decided_event text, at real);
create table if not exists tickets(ticket_id text primary key, outcome text, status text, summary text,
  version text, request_id text, at real);
create table if not exists kv(k text primary key, v text);
create table if not exists events(id integer primary key autoincrement, at real, kind text, data text);
"""


class Store:
    def __init__(self, path: str | Path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self.db.execute("pragma journal_mode=wal")
        self.db.executescript(SCHEMA)
        self.lock = threading.RLock()

    # generic
    def _one(self, sql, *a):
        with self.lock:
            r = self.db.execute(sql, a).fetchone()
        return r

    def _exec(self, sql, *a):
        with self.lock:
            self.db.execute(sql, a)

    def event(self, event_kind: str, /, **data):
        self._exec("insert into events(at,kind,data) values(?,?,?)", time.time(), event_kind, json.dumps(data, default=str))

    def reset_for_run(self, run_id):
        """Every Sim Hours run reuses order ids (halden-order-1) and ticket ids (TK-101) in a fresh world.
        Exactly-once state belongs to one run, so a new run starts empty. webhook-id answers (wh:) are kept."""
        with self.lock:
            for t in ("orders", "deliveries", "money", "approvals", "tickets"):
                self.db.execute(f"delete from {t}")
            self.db.execute("delete from kv where k not like 'wh:%'")
        self.put("run_id", run_id)
        self.event("run.reset", run_id=run_id)

    # kv
    def get(self, k, default=None):
        r = self._one("select v from kv where k=?", k)
        return json.loads(r[0]) if r else default

    def put(self, k, v):
        self._exec("insert into kv(k,v) values(?,?) on conflict(k) do update set v=excluded.v", k, json.dumps(v, default=str))

    def drop(self, k):
        self._exec("delete from kv where k=?", k)

    def keys(self, prefix) -> list[str]:
        with self.lock:
            return [r[0] for r in self.db.execute("select k from kv where substr(k,1,?)=? order by k", (len(prefix), prefix))]

    # orders
    def unfinished_orders(self) -> list[dict]:
        with self.lock:
            ids = [r[0] for r in self.db.execute("select order_id from orders where state not in ('live','failed') order by created")]
        return [self.order(i) for i in ids]

    def order(self, order_id):
        r = self._one("select order_id,run_id,kind,product_id,body,state,stage,note,release from orders where order_id=?", order_id)
        if not r:
            return None
        return dict(order_id=r[0], run_id=r[1], kind=r[2], product_id=r[3], body=json.loads(r[4]), state=r[5],
                    stage=r[6], note=r[7], release=json.loads(r[8]) if r[8] else None)

    def add_order(self, order_id, run_id, kind, product_id, body) -> bool:
        """True if new. Same order_id twice = one order."""
        with self.lock:
            try:
                self.db.execute("insert into orders values(?,?,?,?,?,?,?,?,?,?,?)",
                                (order_id, run_id, kind, product_id, json.dumps(body), "queued", "queued", "", None,
                                 time.time(), time.time()))
                return True
            except sqlite3.IntegrityError:
                return False

    def set_order(self, order_id, state=None, stage=None, note=None, release=None):
        o = self.order(order_id)
        if not o:
            return
        self._exec("update orders set state=?,stage=?,note=?,release=?,updated=? where order_id=?",
                   state or o["state"], stage or o["stage"], note if note is not None else o["note"],
                   json.dumps(release if release is not None else o["release"]), time.time(), order_id)

    # deliveries
    def delivery(self, request_id):
        r = self._one("select result from deliveries where request_id=? and result is not null", request_id)
        return json.loads(r[0]) if r else None

    def start_delivery(self, request_id, product_id, kind, virtual_now, payload, version) -> bool:
        with self.lock:
            try:
                self.db.execute("insert into deliveries(request_id,product_id,kind,virtual_now,payload,served_by_version,started)"
                                " values(?,?,?,?,?,?,?)", (request_id, product_id, kind, virtual_now,
                                                         json.dumps(payload, default=str), version, time.time()))
                return True
            except sqlite3.IntegrityError:
                return False

    def delivery_version(self, request_id):
        """The version that took this delivery; after a switch that is not the live one."""
        r = self._one("select served_by_version from deliveries where request_id=?", request_id)
        return r[0] if r else None

    def finish_delivery(self, request_id, result):
        r = self._one("select started from deliveries where request_id=?", request_id)
        now = time.time()
        ms = int((now - r[0]) * 1000) if r else None
        self._exec("update deliveries set result=?,status=?,finished=?,ms=?,served_by_version=? where request_id=?",
                   json.dumps(result, default=str), result.get("status"), now, ms, result.get("served_by_version"), request_id)

    def update_delivery_result(self, request_id, result):
        self._exec("update deliveries set result=?,status=? where request_id=?",
                   json.dumps(result, default=str), result.get("status"), request_id)

    def all_deliveries(self):
        with self.lock:
            rows = self.db.execute("select request_id,product_id,kind,virtual_now,served_by_version,status,started,finished,ms,"
                                   "result,payload from deliveries order by started").fetchall()
        cols = "request_id product_id kind virtual_now served_by_version status started finished ms result payload".split()
        return [dict(zip(cols, r)) for r in rows]

    # money (local exactly-once ledger; the world's own idempotency key is the second lock)
    def money_done(self, key):
        r = self._one("select reply from money where key=?", key)
        return json.loads(r[0]) if r else None

    def money_record(self, key, op, ticket_id, payload, reply, version):
        self._exec("insert or ignore into money values(?,?,?,?,?,?,?)", key, op, ticket_id,
                   json.dumps(payload, default=str), json.dumps(reply, default=str), version, time.time())

    def money_for_ticket(self, ticket_id) -> list[str]:
        """What was already done for a ticket, in words for the person who takes it over."""
        with self.lock:
            rows = self.db.execute("select op,payload from money where ticket_id=? order by at", (ticket_id,)).fetchall()
        out = []
        for op, payload in rows:
            p = json.loads(payload)
            out.append(" ".join(str(x) for x in (op, p.get("order_id"), p.get("line_id"), p.get("amount")) if x is not None))
        return out

    def paid_to_others(self, order_id, line_id, ticket_id) -> int:
        """How many refunds and credits other tickets had for this order line."""
        with self.lock:
            rows = self.db.execute("select payload from money where op in ('refund','credit') and ticket_id<>?", (ticket_id,)).fetchall()
        paid = [json.loads(r[0]) for r in rows]
        return sum(p.get("order_id") == order_id and p.get("line_id") == line_id for p in paid)

    # approvals
    def add_approval(self, approval_id, ticket_id, plan, version):
        self._exec("insert or ignore into approvals values(?,?,?,?,?,?,?)", approval_id, ticket_id,
                   json.dumps(plan, default=str), version, "pending", None, time.time())

    def approval(self, approval_id):
        r = self._one("select approval_id,ticket_id,plan,version,state,decided_event from approvals where approval_id=?", approval_id)
        if not r:
            return None
        return dict(approval_id=r[0], ticket_id=r[1], plan=json.loads(r[2]), version=r[3], state=r[4], decided_event=r[5])

    def approval_for_ticket(self, ticket_id):
        r = self._one("select approval_id from approvals where ticket_id=? order by at desc", ticket_id)
        return self.approval(r[0]) if r else None

    def pending_approvals(self) -> list[str]:
        with self.lock:
            return [r[0] for r in self.db.execute("select approval_id from approvals where state='pending' order by at")]

    def set_approval(self, approval_id, state, event_id):
        self._exec("update approvals set state=?,decided_event=? where approval_id=?", state, event_id, approval_id)

    # tickets
    def ticket(self, ticket_id):
        r = self._one("select outcome,status,summary,version,request_id from tickets where ticket_id=?", ticket_id)
        return dict(outcome=r[0], status=r[1], summary=r[2], version=r[3], request_id=r[4]) if r else None

    def set_ticket(self, ticket_id, outcome, status, summary, version, request_id):
        self._exec("insert into tickets values(?,?,?,?,?,?,?) on conflict(ticket_id) do update set outcome=excluded.outcome,"
                   "status=excluded.status,summary=excluded.summary,version=excluded.version,at=excluded.at",
                   ticket_id, outcome, status, summary, version, request_id, time.time())
