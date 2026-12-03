"""Chapter 26: a teaching durable-execution engine for governed remediation.

Simulated end to end. Nothing here touches real infrastructure: the estate, the Bound ledger, the lease manager,
the Approval Desk and the clock are in-memory objects. The history store is SQLite through the stdlib `sqlite3`
module (in memory). The engine copies the *ideas* of durable-execution systems (append-only event history,
deterministic replay, activities run at least once, durable timers and signals, version markers); it is not
Temporal, Restate, DBOS or AWS Step Functions.
"""
from __future__ import annotations

import hashlib
import json
import random
import sqlite3
from dataclasses import dataclass, field

WRITE_ACTIVITIES = {"execute"}
TIMEOUT = {"timeout": True}


class Crash(Exception):
    """A simulated process death at a named point."""


class Suspend(Exception):
    """The workflow is waiting for a signal or a timer."""


class Parked(Exception):
    """The Switch is engaged; the workflow stopped at a step boundary."""


class NonDeterminismError(Exception):
    """Replayed code asked for a different command from the one in the history."""


class ConcurrencyError(Exception):
    """Another worker appended to this history first."""


class FencedOut(Exception):
    """A write carried a fencing token older than one the target has already seen."""


def digest(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:16]


# ------------------------------------------------------------------------------------------------ the world
class Clock:
    def __init__(self, t: float = 0.0):
        self.t = t

    def now(self) -> float:
        return self.t

    def advance(self, dt: float) -> None:
        self.t += dt


class Faults:
    """Crash points. Each named point fires once, then recovery can pass it."""

    def __init__(self, points=()):
        self.points = set(points)
        self.fired: list[str] = []

    def hit(self, label: str) -> None:
        if label in self.points and label not in self.fired:
            self.fired.append(label)
            raise Crash(label)


class Estate:
    """The simulated targets. Counts every write it applies; can enforce fencing tokens and idempotency keys."""

    def __init__(self, targets=("payments-authoriser",), fencing: bool = True):
        self.fencing = fencing
        self.replicas = {t: 3 for t in targets}
        self.canary = {t: 0 for t in targets}
        self.weight = {t: 0 for t in targets}
        self.version = {t: 1 for t in targets}
        self.flushed = {t: 0 for t in targets}
        self.applied: dict[str, dict] = {}
        self.writes: list[dict] = []
        self.max_token: dict[str, int] = {}
        self.rejected: list[dict] = []
        self.revert_weight: set[str] = set()       # a controller silently resets the weight (verification fails)
        self.pivot_missing: set[str] = set()        # the irreversible step does not take effect

    def write(self, target, op, arg, key=None, token=None, who="?"):
        if self.fencing and token is not None:
            if token < self.max_token.get(target, 0):
                self.rejected.append({"target": target, "op": op, "token": token, "who": who})
                raise FencedOut(f"token {token} < {self.max_token[target]}")
            self.max_token[target] = token
        if key is not None and key in self.applied:
            return dict(self.applied[key], deduplicated=True)
        if op == "scale":
            self.canary[target] += arg
        elif op == "weight":
            if target not in self.revert_weight or arg == 0:
                self.weight[target] = arg
        elif op == "flush":
            if target not in self.pivot_missing:
                self.flushed[target] += 1
        else:
            raise ValueError(op)
        self.version[target] += 1
        res = {"version": self.version[target]}
        self.writes.append({"target": target, "op": op, "arg": arg, "key": key, "token": token, "who": who})
        if key is not None:
            self.applied[key] = res
        return res

    def read(self, target):
        return {"canary": self.canary[target], "weight": self.weight[target], "version": self.version[target],
                "flushed": self.flushed[target]}

    def drift(self, target):
        """Someone else changed the target (precondition drift)."""
        self.version[target] += 1

    def count(self, key):
        return sum(1 for w in self.writes if w["key"] == key)


class Ledger:
    """The pool budget a Bound draws on. Reservations are keyed, so a repeated reserve is a no-op."""

    def __init__(self, cap: int):
        self.cap = cap
        self.res: dict[str, dict] = {}
        self.max_used = 0
        self.calls = 0

    def used(self):
        return sum(r["amount"] for r in self.res.values() if r["state"] in ("reserved", "consumed"))

    def reserve(self, key, amount):
        self.calls += 1
        if key is not None and key in self.res:
            return {"ok": True, "repeat": True}
        if self.used() + amount > self.cap:
            return {"ok": False, "reason": f"pool budget {self.used()}+{amount} > {self.cap}"}
        k = key if key is not None else f"anon-{len(self.res)}"
        self.res[k] = {"amount": amount, "state": "reserved"}
        self.max_used = max(self.max_used, self.used())
        return {"ok": True}

    def commit(self, key):
        if self.res.get(key, {}).get("state") == "reserved":
            self.res[key]["state"] = "consumed"
        return {"ok": True}

    def release(self, key):
        if self.res.get(key, {}).get("state") == "reserved":
            self.res[key]["state"] = "released"
        return {"ok": True}


class Leases:
    """A lease service that issues a strictly increasing fencing token with every grant."""

    def __init__(self, clock: Clock):
        self.clock = clock
        self.token = 0
        self.held: dict[str, tuple[str, int, float]] = {}
        self.issued: list[int] = []

    def acquire(self, resource, holder, ttl=30.0):
        cur = self.held.get(resource)
        now = self.clock.now()
        if cur and cur[2] > now and cur[0] != holder:
            return None
        self.token += 1
        self.held[resource] = (holder, self.token, now + ttl)
        self.issued.append(self.token)
        return self.token

    def holder(self, resource):
        cur = self.held.get(resource)
        return cur[0] if cur and cur[2] > self.clock.now() else None


class Desk:
    """The Approval Desk's inbox. De-duplicates deliveries by message id."""

    def __init__(self):
        self.cards: dict[str, dict] = {}
        self.deliveries = 0

    def deliver(self, msg_id, payload):
        self.deliveries += 1
        self.cards.setdefault(msg_id, payload)


@dataclass
class World:
    clock: Clock
    estate: Estate
    ledger: Ledger
    leases: Leases
    desk: Desk
    faults: Faults = field(default_factory=Faults)
    proposals: dict = field(default_factory=dict)
    calls: dict = field(default_factory=dict)
    switch_log: list = field(default_factory=list)


def make_world(targets=("payments-authoriser",), cap=10, fencing=True, faults=()):
    c = Clock()
    return World(c, Estate(targets, fencing), Ledger(cap), Leases(c), Desk(), Faults(faults))


# ------------------------------------------------------------------------------------------------ the store
class Store:
    """Append-only event history per workflow, with an outbox table written in the same transaction."""

    def __init__(self, clock: Clock):
        self.clock = clock
        self.db = sqlite3.connect(":memory:")
        self.db.executescript(
            "CREATE TABLE events(wf TEXT, seq INTEGER, type TEXT, data TEXT, at REAL, PRIMARY KEY(wf, seq));"
            "CREATE TABLE outbox(id TEXT PRIMARY KEY, wf TEXT, payload TEXT, published INTEGER DEFAULT 0);"
            "CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT);")
        self.conflicts = 0

    def history(self, wf):
        rows = self.db.execute("SELECT seq, type, data, at FROM events WHERE wf=? ORDER BY seq", (wf,)).fetchall()
        return [{"seq": s, "type": t, "data": json.loads(d), "at": a} for s, t, d, a in rows]

    def next_seq(self, wf):
        r = self.db.execute("SELECT COALESCE(MAX(seq), -1) FROM events WHERE wf=?", (wf,)).fetchone()
        return r[0] + 1

    def append(self, wf, typ, data, expect=None, outbox=None):
        """Append one event. With `expect`, the append succeeds only if it would be event number `expect`."""
        try:
            with self.db:
                seq = self.next_seq(wf)
                if expect is not None and seq != expect:
                    self.conflicts += 1
                    raise ConcurrencyError(f"{wf}: expected seq {expect}, store at {seq}")
                self.db.execute("INSERT INTO events VALUES (?,?,?,?,?)",
                                (wf, seq, typ, json.dumps(data, sort_keys=True), self.clock.now()))
                if outbox is not None:
                    self.db.execute("INSERT INTO outbox(id, wf, payload) VALUES (?,?,?)",
                                    (outbox[0], wf, json.dumps(outbox[1], sort_keys=True)))
                return seq
        except sqlite3.IntegrityError as e:
            self.conflicts += 1
            raise ConcurrencyError(str(e)) from e

    def workflows(self):
        return [r[0] for r in self.db.execute("SELECT DISTINCT wf FROM events ORDER BY wf")]

    def set_switch(self, on: bool):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO meta VALUES ('switch', ?)", ("1" if on else "0",))

    def switch(self) -> bool:
        r = self.db.execute("SELECT v FROM meta WHERE k='switch'").fetchone()
        return bool(r and r[0] == "1")

    def unpublished(self):
        return self.db.execute("SELECT id, wf, payload FROM outbox WHERE published=0 ORDER BY id").fetchall()

    def mark_published(self, mid):
        with self.db:
            self.db.execute("UPDATE outbox SET published=1 WHERE id=?", (mid,))


def relay(store: Store, desk: Desk, faults: Faults | None = None):
    """Outbox relay: deliver at least once, mark afterwards. The Desk de-duplicates by message id."""
    n = 0
    for mid, wf, payload in store.unpublished():
        desk.deliver(mid, json.loads(payload))
        if faults:
            faults.hit(f"relay:after_deliver:{mid}")
        store.mark_published(mid)
        n += 1
    return n


# ------------------------------------------------------------------------------------------------ activities
def _act_load_proposal(w: World, wf, inp, args):
    return {"digest": digest(w.proposals[wf])}


def _act_read_state(w: World, wf, inp, args):
    return w.estate.read(inp["target"])


def _act_reserve_budget(w: World, wf, inp, args):
    return w.ledger.reserve(wf, args["amount"])


def _act_commit_budget(w: World, wf, inp, args):
    return w.ledger.commit(wf)


def _act_release_budget(w: World, wf, inp, args):
    return w.ledger.release(wf)


def _act_acquire_lease(w: World, wf, inp, args):
    tok = w.leases.acquire("res:" + inp["target"], wf, ttl=args.get("ttl", 30.0))
    return {"token": tok}


def _act_execute(w: World, wf, inp, args):
    try:
        return w.estate.write(inp["target"], args["op"], args["arg"], key=args["key"], token=args.get("token"), who=wf)
    except FencedOut as e:
        return {"fenced": True, "why": str(e)}


def _act_verify(w: World, wf, inp, args):
    s = w.estate.read(inp["target"])
    want = args["want"]
    return {"ok": all(s[k] == v for k, v in want.items()), "observed": s}


def _act_check_change_freeze(w: World, wf, inp, args):
    return {"frozen": False}


ACTIVITIES = {"load_proposal": _act_load_proposal, "read_state": _act_read_state,
              "reserve_budget": _act_reserve_budget, "commit_budget": _act_commit_budget,
              "release_budget": _act_release_budget, "acquire_lease": _act_acquire_lease,
              "execute": _act_execute, "verify": _act_verify, "check_change_freeze": _act_check_change_freeze}


# ------------------------------------------------------------------------------------------------ the context
class Ctx:
    """What workflow code sees. Every call is either answered from the history (replay) or run and recorded."""

    def __init__(self, worker: "Worker", wf: str, hist: list[dict]):
        self.worker, self.wf, self.hist = worker, wf, hist
        self.w = worker.world
        self.store = worker.store
        self.n = 0
        self.inp = hist[0]["data"]["input"]
        self.replayed = 0
        self.executed = 0
        self.strict = False

    # -- helpers
    def _find(self, typ, cmd):
        for e in self.hist:
            if e["type"] == typ and e["data"].get("cmd") == cmd:
                return e
        return None

    def _append(self, typ, data):
        if self.strict:
            raise NonDeterminismError(f"strict replay of {self.wf} tried to append {typ}")
        expect = len(self.hist)
        try:
            self.store.append(self.wf, typ, data, expect=expect)
        except ConcurrencyError:
            fresh = self.store.history(self.wf)
            extra = fresh[expect:]
            if extra and all(e["type"] == "Signal" for e in extra):
                self.hist = fresh
                self.store.append(self.wf, typ, data, expect=len(self.hist))
            else:
                raise
        self.hist = self.store.history(self.wf)

    def _replaying_past(self, cmd):
        return any(e["data"].get("cmd", -1) >= cmd for e in self.hist
                   if e["type"] in ("Scheduled", "WaitStarted"))

    # -- the API
    def activity(self, name, **args):
        cmd = self.n
        self.n += 1
        sched = self._find("Scheduled", cmd)
        if sched is not None:
            if sched["data"]["name"] != name:
                raise NonDeterminismError(f"cmd {cmd}: history has {sched['data']['name']}, code asks for {name}")
            done = self._find("Completed", cmd)
            if done is not None:
                self.replayed += 1
                return done["data"]["result"]
            attempt = 1 + sum(1 for e in self.hist if e["type"] == "Retried" and e["data"]["cmd"] == cmd)
            self._append("Retried", {"cmd": cmd, "name": name, "attempt": attempt + 1})
        else:
            if name in WRITE_ACTIVITIES and self.store.switch():
                raise Parked(f"Switch engaged before cmd {cmd} {name}")
            self.w.faults.hit(f"before:{cmd}:{name}")
            self._append("Scheduled", {"cmd": cmd, "name": name, "args": args})
        self.w.calls[name] = self.w.calls.get(name, 0) + 1
        self.executed += 1
        result = ACTIVITIES[name](self.w, self.wf, self.inp, args)
        self.w.faults.hit(f"effect:{cmd}:{name}")
        self._append("Completed", {"cmd": cmd, "name": name, "result": result})
        self.w.faults.hit(f"after:{cmd}:{name}")
        return result

    def wait_signal(self, name, deadline):
        cmd = self.n
        self.n += 1
        started = self._find("WaitStarted", cmd)
        if started is None:
            self.w.faults.hit(f"before:{cmd}:wait")
            self._append("WaitStarted", {"cmd": cmd, "name": name, "deadline": deadline})
            self.w.faults.hit(f"after:{cmd}:wait")
        else:
            if started["data"]["name"] != name:
                raise NonDeterminismError(f"cmd {cmd}: history waits for {started['data']['name']}, code for {name}")
        res = self._find("WaitResolved", cmd)
        if res is not None:
            return res["data"]["value"]
        used = {e["data"].get("signal_seq") for e in self.hist if e["type"] == "WaitResolved"}
        for e in self.hist:
            if e["type"] == "Signal" and e["data"]["name"] == name and e["seq"] not in used:
                value = dict(e["data"]["payload"]) if e["at"] <= deadline else TIMEOUT
                if e["at"] > deadline:
                    value = dict(TIMEOUT, late_signal_at=e["at"])
                self._append("WaitResolved", {"cmd": cmd, "value": value, "signal_seq": e["seq"]})
                return value
        if self.w.clock.now() >= deadline:
            self._append("WaitResolved", {"cmd": cmd, "value": TIMEOUT, "signal_seq": None})
            return TIMEOUT
        raise Suspend(f"waiting for {name} until {deadline}")

    def version(self, change_id, min_v, max_v):
        for e in self.hist:
            if e["type"] == "Marker" and e["data"]["change"] == change_id:
                return e["data"]["version"]
        if self._replaying_past(self.n):
            return min_v
        self._append("Marker", {"change": change_id, "version": max_v})
        return max_v

    def note(self, kind, **data):
        """Record a decision (a Proposal raised, an escalation) once."""
        key = f"{kind}:{self.n}"
        for e in self.hist:
            if e["type"] == "Note" and e["data"]["key"] == key:
                return
        self._append("Note", {"key": key, "kind": kind, **data})


# ------------------------------------------------------------------------------------------------ workflows
def _saga_tail(ctx: Ctx, inp, tok, pre):
    """Write 1, write 2, verify; compensate in reverse order on failure."""
    wf = ctx.wf
    done = []
    steps = [("scale", inp["scale"], {"canary": pre["canary"] + inp["scale"]}),
             ("weight", inp["weight"], {"weight": inp["weight"]})]
    for i, (op, arg, _) in enumerate(steps, 1):
        r = ctx.activity("execute", op=op, arg=arg, key=f"{wf}:w{i}", token=tok)
        tries = 0
        while r.get("fenced") and tries < 3:
            tries += 1
            tok = ctx.activity("acquire_lease")["token"]
            r = ctx.activity("execute", op=op, arg=arg, key=f"{wf}:w{i}", token=tok)
        if r.get("fenced"):
            break
        done.append((i, op, arg))
    want = {}
    for _, _, w in steps:
        want.update(w)
    v = ctx.activity("verify", want=want) if len(done) == len(steps) else {"ok": False}
    if v["ok"]:
        ctx.activity("commit_budget")
        return {"status": "completed"}, tok
    undo = {"scale": lambda a: ("scale", -a), "weight": lambda a: ("weight", pre["weight"])}
    for i, op, arg in reversed(done):
        cop, carg = undo[op](arg)
        ctx.activity("execute", op=cop, arg=carg, key=f"{wf}:c{i}", token=tok)
    ctx.activity("release_budget")
    return {"status": "compensated"}, tok


def _front(ctx: Ctx, inp):
    appr = ctx.wait_signal("approval", inp["requested_at"] + inp["ttl"])
    if appr.get("timeout"):
        return {"status": "expired"}, None
    if appr.get("decision") != "approve":
        return {"status": "rejected"}, None
    cur = ctx.activity("load_proposal")
    if cur["digest"] != appr["digest"]:
        ctx.note("reapproval_required", approved=appr["digest"], current=cur["digest"])
        return {"status": "reapproval_required"}, None
    return None, appr


def _middle(ctx: Ctx, inp, appr):
    pre = ctx.activity("read_state")
    if pre["version"] != appr["state_version"]:
        ctx.note("proposal", tier=2, why="precondition drift: approved at version "
                 f"{appr['state_version']}, now {pre['version']}")
        return {"status": "stale_precondition"}, None
    r = ctx.activity("reserve_budget", amount=inp["scale"])
    if not r["ok"]:
        ctx.note("proposal", tier=2, why="Bound: " + r["reason"])
        return {"status": "refused_by_bound"}, None
    return None, pre


def shift_traffic_v1(ctx: Ctx, inp):
    out, appr = _front(ctx, inp)
    if out:
        return out
    out, pre = _middle(ctx, inp, appr)
    if out:
        return out
    tok = ctx.activity("acquire_lease")["token"]
    out, _ = _saga_tail(ctx, inp, tok, pre)
    return out


def shift_traffic_v2_unversioned(ctx: Ctx, inp):
    """Version 2 inserts a change-freeze check after approval, with no version marker (G1)."""
    out, appr = _front(ctx, inp)
    if out:
        return out
    ctx.activity("check_change_freeze")
    out, pre = _middle(ctx, inp, appr)
    if out:
        return out
    tok = ctx.activity("acquire_lease")["token"]
    return _saga_tail(ctx, inp, tok, pre)[0]


def shift_traffic_v2(ctx: Ctx, inp):
    """Version 2 with a version marker (G2)."""
    out, appr = _front(ctx, inp)
    if out:
        return out
    if ctx.version("freeze-check", 1, 2) >= 2:
        ctx.activity("check_change_freeze")
    out, pre = _middle(ctx, inp, appr)
    if out:
        return out
    tok = ctx.activity("acquire_lease")["token"]
    return _saga_tail(ctx, inp, tok, pre)[0]


def validate_saga(steps):
    """A compensable step may not follow a non-compensable one: the pivot must be last."""
    seen_pivot = False
    for s in steps:
        if not s["compensable"]:
            seen_pivot = True
        elif seen_pivot:
            raise ValueError(f"compensable step {s['name']} after the pivot")
    return True


def shift_and_flush(ctx: Ctx, inp):
    """C3: two compensable writes, then the pivot (flush the routing cache: not compensable)."""
    validate_saga([{"name": "scale", "compensable": True}, {"name": "weight", "compensable": True},
                   {"name": "flush", "compensable": False}])
    out, appr = _front(ctx, inp)
    if out:
        return out
    out, pre = _middle(ctx, inp, appr)
    if out:
        return out
    tok = ctx.activity("acquire_lease")["token"]
    out, tok = _saga_tail(ctx, inp, tok, pre)
    if out["status"] != "completed":
        return out
    ctx.activity("execute", op="flush", arg=1, key=f"{ctx.wf}:pivot", token=tok)
    v = ctx.activity("verify", want={"flushed": pre["flushed"] + 1})
    if not v["ok"]:
        ctx.note("escalation", tier=3, why="pivot did not take effect; no automatic compensation exists")
        return {"status": "escalated"}
    return {"status": "completed"}


WORKFLOWS = {"shift_traffic": {1: shift_traffic_v1}, "shift_and_flush": {1: shift_and_flush}}


# ------------------------------------------------------------------------------------------------ worker
class Worker:
    def __init__(self, name, store: Store, world: World, code=None, lease_ttl=20.0):
        self.name, self.store, self.world = name, store, world
        self.code = code or {}
        self.lease_ttl = lease_ttl

    def start(self, wf, kind, inp, proposal, outbox=True):
        self.world.proposals[wf] = proposal
        card = {"wf": wf, "digest": digest(proposal), "summary": proposal.get("summary", "")}
        self.world.faults.hit(f"start:before_commit:{wf}")
        self.store.append(wf, "Started", {"kind": kind, "input": inp, "proposal_digest": digest(proposal)},
                          expect=0, outbox=(f"card:{wf}", card) if outbox else None)
        self.world.faults.hit(f"start:after_commit:{wf}")

    def run(self, wf, ignore_lease=False, snapshot=None):
        if not ignore_lease and not self.world.leases.acquire("wf:" + wf, self.name, ttl=self.lease_ttl):
            return {"status": "busy"}
        hist = snapshot if snapshot is not None else self.store.history(wf)
        for e in hist:
            if e["type"] == "Finished":
                return e["data"]
        kind = hist[0]["data"]["kind"]
        fn = self.code.get(kind) or WORKFLOWS[kind][1]
        ctx = Ctx(self, wf, list(hist))
        self.last_ctx = ctx
        try:
            out = fn(ctx, ctx.inp)
        except Suspend:
            return {"status": "waiting"}
        except Parked:
            return {"status": "parked"}
        except ConcurrencyError:
            return {"status": "conflict"}
        ctx._append("Finished", out)
        return out


def strict_replay(store: Store, world: World, wf, code=None):
    """Re-run a finished workflow's code over its whole history. Any new command is an error."""
    hist = store.history(wf)
    kind = hist[0]["data"]["kind"]
    fn = (code or {}).get(kind) or WORKFLOWS[kind][1]
    before = sum(world.calls.values())
    w = Worker("replayer", store, world)
    ctx = Ctx(w, wf, [e for e in hist if e["type"] != "Finished"])
    ctx.strict = True
    out = fn(ctx, ctx.inp)
    fin = next(e["data"] for e in hist if e["type"] == "Finished")
    return {"result": out, "matches_finished": out == fin, "activity_calls": sum(world.calls.values()) - before,
            "replayed_commands": ctx.replayed}


def signal(store: Store, wf, name, payload):
    return store.append(wf, "Signal", {"name": name, "payload": payload})


def approve(store: Store, world: World, wf, target, decision="approve", digest_of=None):
    """The Approval Desk records an approval bound to the Proposal digest and the state version it saw."""
    d = digest(digest_of if digest_of is not None else world.proposals[wf])
    return signal(store, wf, "approval", {"decision": decision, "digest": d,
                                          "state_version": world.estate.version[target], "by": "approver"})


def record_from_history(hist):
    """The Action Record view of a history: intent and outcome lines for every write."""
    lines, intents = [], {}
    for e in hist:
        d = e["data"]
        if e["type"] == "Scheduled" and d["name"] in WRITE_ACTIVITIES:
            intents[d["cmd"]] = d
            lines.append({"kind": "intent", "cmd": d["cmd"], "key": d["args"].get("key"), "op": d["args"].get("op")})
        elif e["type"] == "Retried" and d["name"] in WRITE_ACTIVITIES:
            lines.append({"kind": "retry", "cmd": d["cmd"], "attempt": d["attempt"]})
        elif e["type"] == "Completed" and d["name"] in WRITE_ACTIVITIES:
            lines.append({"kind": "outcome", "cmd": d["cmd"], "result": d["result"]})
    have = {l["cmd"] for l in lines if l["kind"] == "outcome"}
    unknown = [c for c in intents if c not in have]
    return lines, unknown


def proposal_for(target, scale=2, weight=50):
    return {"action": "shift_traffic", "target": target, "scale": scale, "weight": weight,
            "summary": f"Scale canary of {target} by {scale} and send it {weight}% of traffic",
            "tier": 3, "bound": {"pool_units": scale}}


def standard_input(target, requested_at=0.0, ttl=900.0, scale=2, weight=50):
    return {"target": target, "requested_at": requested_at, "ttl": ttl, "scale": scale, "weight": weight}


def drive(store, world, wf, target, worker_factory, approve_after=True, max_rounds=40):
    """Run a workflow to a terminal state, replacing the worker after every crash."""
    crashes, n = 0, 0
    worker = worker_factory(n)
    approved = False
    for _ in range(max_rounds):
        try:
            out = worker.run(wf)
        except Crash:
            crashes += 1
            n += 1
            world.clock.advance(worker.lease_ttl + 1)      # the dead worker's lease runs out
            worker = worker_factory(n)
            continue
        st = out["status"]
        if st == "waiting":
            if approve_after and not approved:
                approve(store, world, wf, target)
                approved = True
                continue
            world.clock.advance(60)
            continue
        if st == "busy":
            world.clock.advance(worker.lease_ttl + 1)
            continue
        return out, crashes
    raise RuntimeError(f"{wf} did not finish")


# ------------------------------------------------------------------------------------------------ the two runners without history
def intent_runner(world: World, target, scale=2, weight=50):
    """The Chapter 13 shape: intent line, write, result line. No durable history, no recovery."""
    rec = []
    try:
        for i, (op, arg) in enumerate([("scale", scale), ("weight", weight)], 1):
            rec.append({"kind": "intent", "step": i, "op": op})
            world.faults.hit(f"intent:before_write:{i}")
            world.estate.write(target, op, arg)
            world.faults.hit(f"intent:after_write:{i}")
            rec.append({"kind": "result", "step": i})
    except Crash as c:
        rec.append({"kind": "process_died", "at": str(c)})
    return rec


def naive_runner(world: World, wf, target, scale=2, weight=50, max_restarts=5):
    """Baseline: a supervisor restarts the whole script after a crash. No history, no keys."""
    restarts = 0
    while True:
        try:
            r = world.ledger.reserve(None, scale)
            world.faults.hit(f"naive:after_reserve:{wf}")
            if not r["ok"]:
                return {"status": "refused_by_bound", "restarts": restarts}
            world.estate.write(target, "scale", scale, who=wf)
            world.faults.hit(f"naive:after_w1:{wf}")
            world.estate.write(target, "weight", weight, who=wf)
            world.faults.hit(f"naive:after_w2:{wf}")
            return {"status": "completed", "restarts": restarts}
        except Crash:
            restarts += 1
            if restarts > max_restarts:
                return {"status": "gave_up", "restarts": restarts}


def rng(seed=2026):
    return random.Random(seed)
