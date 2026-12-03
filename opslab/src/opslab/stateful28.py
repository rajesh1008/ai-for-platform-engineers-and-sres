"""Chapter 28 lab: pivots in stateful systems (schema, replication, network). Simulated; nothing touches real infrastructure.

Declared in 04-code/ch28/DECLARED.md before this file existed. Standard library plus PyYAML. Seed 2026.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import sqlite3
from dataclasses import dataclass, field

SEED = 2026
ANNUAL, QUARTER, MONTH, WEEK, DAY = 8760.0, 2160.0, 720.0, 168.0, 24.0

# ----------------------------------------------------------------------------- readers of the old column
# (name, period in hours, registered, still_reads_old_column). Periods are the simulated cadence of each reader's use of the old column.
READERS = [
    ("api", 0.01, True, False), ("web", 0.01, True, False), ("hourly-sync", 1.0, True, False),
    ("nightly-export", DAY, True, False), ("fraud-batch", DAY, True, False),
    ("weekly-billing", WEEK, True, False), ("weekly-ops-report", WEEK, True, False), ("weekly-crm-sync", WEEK, True, False),
    ("monthly-statements", MONTH, True, False), ("monthly-finance", MONTH, True, False),
    ("quarterly-risk", QUARTER, True, False), ("annual-audit", ANNUAL, True, False),
    ("regulator-extract", QUARTER, False, True),           # the unregistered reader nobody listed
]


def reader_phase(name: str, seed: int = SEED) -> float:
    """Deterministic phase (hours into the cycle) of a reader's first firing."""
    p = dict((n, per) for n, per, *_ in READERS)[name]
    r = random.Random(f"{seed}:{name}")
    return r.uniform(0, p)


def fires_in(period: float, phase: float, t0: float, t1: float) -> bool:
    """True if a reader with the given period and first-firing phase fires in [t0, t1)."""
    k = math.ceil((t0 - phase) / period) if t0 > phase else 0
    return phase + k * period < t1


# ----------------------------------------------------------------------------- the database world
FIRST = ["Aoife", "Conor", "Mark", "Siobhan", "Niamh", "Cian", "Orla", "Eoin", "Maeve", "Ruairi", "Ciara", "Donal"]
LAST = ["Byrne", "Walsh", "Dolan", "Kelly", "Doyle", "Ryan", "Murphy", "Quinn", "Burke", "Nolan", "Healy", "Moran"]


def make_db(n: int = 10_000, seed: int = SEED) -> sqlite3.Connection:
    con = sqlite3.connect(":memory:", isolation_level=None)
    con.execute("CREATE TABLE customers (id INTEGER PRIMARY KEY, full_name TEXT, tier TEXT)")
    r = random.Random(seed)
    con.execute("BEGIN")
    for i in range(1, n + 1):
        con.execute("INSERT INTO customers VALUES (?,?,?)", (i, f"{r.choice(FIRST)} {r.choice(LAST)}", r.choice("ABC")))
    con.execute("COMMIT")
    con.execute("CREATE TABLE _journal (step TEXT PRIMARY KEY, status TEXT, key TEXT)")
    con.execute("CREATE TABLE _deploy (id INTEGER PRIMARY KEY CHECK (id=1), version INTEGER)")
    con.execute("INSERT INTO _deploy VALUES (1, 1)")
    return con


def cols(con) -> list[str]:
    return [r[1] for r in con.execute("PRAGMA table_info(customers)")]


def table_hash(con) -> str:
    """Hash of the customers table: column definitions (name, type, notnull, default, pk) then every row in id order."""
    h = hashlib.sha256()
    h.update(json.dumps([tuple(r[1:]) for r in con.execute("PRAGMA table_info(customers)")]).encode())
    for row in con.execute("SELECT * FROM customers ORDER BY id"):
        h.update(repr(row).encode())
    return h.hexdigest()


def deployed(con) -> int:
    return con.execute("SELECT version FROM _deploy").fetchone()[0]


def old_col(con) -> str | None:
    c = cols(con)
    return "full_name" if "full_name" in c else ("full_name__tomb" if "full_name__tomb" in c else None)


class App:
    """The application at a given version. v1 old only; v2 reads old, writes old and new; v3 reads new, writes new and old
    (whatever the old column is called); v4 reads and writes new only."""

    def __init__(self, con, version):
        self.con, self.v = con, version

    def read(self, i):
        if self.v in (1, 2):
            return self.con.execute("SELECT full_name FROM customers WHERE id=?", (i,)).fetchone()[0]
        return self.con.execute("SELECT given_name || ' ' || family_name FROM customers WHERE id=?", (i,)).fetchone()[0]

    def write(self, i, name):
        g, _, f = name.partition(" ")
        c = self.con
        if self.v == 1:
            c.execute("UPDATE customers SET full_name=? WHERE id=?", (name, i))
        elif self.v == 2:
            c.execute("UPDATE customers SET full_name=?, given_name=?, family_name=? WHERE id=?", (name, g, f, i))
        elif self.v == 3:
            oc = old_col(c)
            c.execute(f"UPDATE customers SET given_name=?, family_name=?{', ' + oc + '=?' if oc else ''} WHERE id=?",
                      (g, f, *( (name,) if oc else ()), i))
        else:
            c.execute("UPDATE customers SET given_name=?, family_name=? WHERE id=?", (g, f, i))

    def exercise(self, n=200, seed=1) -> int:
        """Run n reads and n writes; return the number of errors."""
        r, errs = random.Random(seed), 0
        rows = self.con.execute("SELECT COUNT(*) FROM customers").fetchone()[0]
        for _ in range(n):
            i = r.randint(1, rows)
            try:
                self.read(i)
                self.write(i, self.read(i))     # rewrite the same name: data unchanged
            except sqlite3.Error:
                errs += 1
        return errs


# ----------------------------------------------------------------------------- plan and steps
@dataclass
class Step:
    name: str
    compensable: bool
    apply: callable
    undo: callable | None
    applied: callable
    declared_second_pivot: bool = False


class Crash(Exception):
    pass


class Faults:
    def __init__(self, points=()):
        self.points = set(points)

    def hit(self, label):
        if label in self.points:
            self.points.discard(label)
            raise Crash(label)


class Halt(Exception):
    pass


class Refused(Exception):
    pass


def validate_plan(steps: list[Step]) -> None:
    """Chapter 26's rule 1, extended: no compensable step after a non-compensable one, and one pivot unless declared."""
    seen_pivot = False
    pivots = 0
    for s in steps:
        if not s.compensable:
            pivots += 1
            if pivots > 1 and not s.declared_second_pivot:
                raise Refused(f"second pivot {s.name!r} not declared")
            seen_pivot = True
        elif seen_pivot:
            raise Refused(f"compensable step {s.name!r} follows a pivot")


@dataclass
class Ctx:
    con: sqlite3.Connection
    plan_id: str = "plan-1"
    clock_h: float = 0.0
    registry: list = field(default_factory=lambda: list(READERS))
    reader_seed: int = SEED
    log_old_reads: list = field(default_factory=list)      # (hour, reader) reads of the old column seen in soak 1
    soak_errors: list = field(default_factory=list)        # (hour, reader) failures seen in the tombstone soak
    soak_hours: float = 0.0                                 # length of the last completed *tombstone* soak
    soak1_hours: float = 0.0
    effects: list = field(default_factory=list)
    attestations: set = field(default_factory=set)         # registered readers whose owners attested they are migrated
    switch: callable = lambda: False
    approval: str | None = None
    archive_hash: str | None = None
    record: list = field(default_factory=list)             # Action Record
    faults: Faults = field(default_factory=Faults)
    extra_readers: list = field(default_factory=list)


def _set_deploy(con, v):
    con.execute("UPDATE _deploy SET version=?", (v,))


def _soak_readers(ctx: Ctx, hours: float):
    t0 = ctx.clock_h
    out = []
    for n, p, reg, uses_old in ctx.registry + ctx.extra_readers:
        if not uses_old:
            continue                      # migrated readers never touch the old column
        if fires_in(p, reader_phase(n, ctx.reader_seed), t0, t0 + hours):
            out.append((n, reg))
    ctx.clock_h += hours
    return out


def make_steps(ctx: Ctx, batch=500, soak1=DAY, soak2=QUARTER, on_batch=None) -> list[Step]:
    con = ctx.con

    def add_cols(): con.execute("ALTER TABLE customers ADD COLUMN given_name TEXT"); con.execute("ALTER TABLE customers ADD COLUMN family_name TEXT")
    def rm_cols(): con.execute("ALTER TABLE customers DROP COLUMN given_name"); con.execute("ALTER TABLE customers DROP COLUMN family_name")

    def backfill():
        top = con.execute("SELECT MAX(id) FROM customers").fetchone()[0]
        for lo in range(1, top + 1, batch):
            if on_batch: on_batch(lo)
            if ctx.switch(): raise Halt("switch engaged during backfill")
            con.execute("UPDATE customers SET given_name = substr(full_name,1,instr(full_name,' ')-1), "
                        "family_name = substr(full_name,instr(full_name,' ')+1) WHERE id BETWEEN ? AND ? AND given_name IS NULL", (lo, lo + batch - 1))

    def unfill(): con.execute("UPDATE customers SET given_name=NULL, family_name=NULL")
    def filled(): return "given_name" in cols(con) and con.execute("SELECT COUNT(*) FROM customers WHERE given_name IS NULL").fetchone()[0] == 0

    def verify():
        bad = con.execute("SELECT COUNT(*) FROM customers WHERE given_name || ' ' || family_name != full_name").fetchone()[0]
        if bad: raise Halt(f"{bad} rows differ")

    def soak_observe():
        for n, reg in _soak_readers(ctx, soak1):
            ctx.log_old_reads.append((ctx.clock_h, n))
        ctx.soak1_hours = soak1

    def tomb(): con.execute("ALTER TABLE customers RENAME COLUMN full_name TO full_name__tomb")
    def untomb(): con.execute("ALTER TABLE customers RENAME COLUMN full_name__tomb TO full_name")

    def soak_tomb():
        for n, reg in _soak_readers(ctx, soak2):
            try:
                con.execute("SELECT full_name FROM customers LIMIT 1")      # what every old reader does
            except sqlite3.OperationalError:
                ctx.soak_errors.append((ctx.clock_h, n))
        ctx.soak_hours = soak2
        if ctx.soak_errors:
            raise Halt(f"tombstone soak: {len(ctx.soak_errors)} reader failures: {sorted({n for _, n in ctx.soak_errors})}")

    def drop():
        gate(ctx)
        con.execute("ALTER TABLE customers DROP COLUMN full_name__tomb")

    return [
        Step("add_columns", True, add_cols, rm_cols, lambda: "given_name" in cols(con)),
        Step("dual_write", True, lambda: _set_deploy(con, 2), lambda: _set_deploy(con, 1), lambda: deployed(con) >= 2),
        Step("backfill", True, backfill, unfill, filled),
        Step("verify", True, verify, None, lambda: False),
        Step("switch_reads", True, lambda: _set_deploy(con, 3), lambda: _set_deploy(con, 2), lambda: deployed(con) >= 3),
        Step("soak_observe", True, soak_observe, None, lambda: ctx.soak1_hours > 0),
        Step("tombstone", True, tomb, untomb, lambda: "full_name__tomb" in cols(con)),
        Step("soak_tombstone", True, soak_tomb, None, lambda: ctx.soak_hours > 0),
        Step("drop_column", False, drop, None, lambda: "full_name__tomb" not in cols(con) and "full_name" not in cols(con)),
    ]


def longest_unattested(ctx: Ctx, observed: float):
    """Registered readers whose period exceeds the observed tombstone soak and whose owners have not attested."""
    return sorted([(p, n) for n, p, reg, _ in ctx.registry if reg and p > observed and n not in ctx.attestations], reverse=True)


def pivot_digest(ctx: Ctx) -> str:
    unobs = [n for p, n in longest_unattested(ctx, ctx.soak_hours)]
    return hashlib.sha256(json.dumps({"plan": ctx.plan_id, "table": table_hash(ctx.con), "soak_h": ctx.soak_hours,
                                      "unobserved": unobs, "archive": ctx.archive_hash}, sort_keys=True).encode()).hexdigest()[:16]


def gate(ctx: Ctx):
    """The pivot's preconditions. Raises Refused with a reason; writes nothing."""
    if ctx.soak_errors:
        raise Refused("tombstone soak saw failures")
    un = longest_unattested(ctx, ctx.soak_hours)
    if un:
        raise Refused(f"observed soak {ctx.soak_hours:g} h is shorter than the period of registered reader {un[0][1]!r} ({un[0][0]:g} h) with no attestation")
    if ctx.archive_hash is None:
        raise Refused("no archive of the column")
    if ctx.approval != pivot_digest(ctx):
        raise Refused("no person's approval bound to this state")


def archive_column(ctx: Ctx):
    con = ctx.con
    oc = old_col(con)
    con.execute("DROP TABLE IF EXISTS _archive")
    con.execute(f"CREATE TABLE _archive AS SELECT id, {oc} AS v FROM customers")
    ctx.archive_hash = hashlib.sha256(repr(con.execute("SELECT id, v FROM _archive ORDER BY id").fetchall()).encode()).hexdigest()[:16]


def restore_from_archive(ctx: Ctx) -> str:
    """Re-create the dropped column from the archive. Refuses if any row's new columns no longer agree with the archive
    (a write to the column's source of truth happened since the archive)."""
    con = ctx.con
    bad = con.execute("SELECT COUNT(*) FROM customers c JOIN _archive a USING(id) WHERE c.given_name || ' ' || c.family_name != a.v").fetchone()[0]
    if bad:
        raise Refused(f"{bad} rows changed since the archive; restore would be wrong; escalate")
    con.execute("ALTER TABLE customers ADD COLUMN full_name TEXT")
    con.execute("UPDATE customers SET full_name=(SELECT v FROM _archive a WHERE a.id=customers.id)")
    return "restored"


class Runner:
    """Executes a plan with a journal. Idempotent resume: journal first, then a probe of the real state."""

    def __init__(self, ctx: Ctx, steps: list[Step], actor="agent"):
        validate_plan(steps)
        self.ctx, self.steps, self.actor = ctx, steps, actor

    def run(self, stop_before: str | None = None):
        c, con = self.ctx, self.ctx.con
        for s in self.steps:
            if s.name == stop_before:
                return "stopped"
            done = con.execute("SELECT 1 FROM _journal WHERE step=? AND status='done'", (s.name,)).fetchone()
            if done:
                continue
            if c.switch():
                c.record.append({"step": s.name, "line": "outcome", "what": "halted by switch"})
                raise Halt("switch engaged")
            key = f"{c.plan_id}:{s.name}"
            c.record.append({"step": s.name, "line": "intent", "key": key, "compensable": s.compensable,
                             **({"approval": c.approval} if not s.compensable else {})})
            c.faults.hit(f"before:{s.name}")
            if s.applied() and s.name not in ("verify",):
                c.record.append({"step": s.name, "line": "outcome", "what": "already applied; skipped"})
            else:
                try:
                    if s.name == "drop_column" and not s.compensable:
                        archive_column_if_needed(c)
                    s.apply()
                except (Halt, Refused) as e:
                    c.record.append({"step": s.name, "line": "outcome", "what": f"stopped: {e}"})
                    raise
                c.effects.append(s.name)
                c.faults.hit(f"after:{s.name}")
                c.record.append({"step": s.name, "line": "outcome", "what": "applied"})
            con.execute("INSERT OR REPLACE INTO _journal VALUES (?,?,?)", (s.name, "done", key))
        return "complete"

    def compensate(self, from_step: str | None = None):
        """Undo compensable steps in reverse order (never the pivot)."""
        done = [r[0] for r in self.ctx.con.execute("SELECT step FROM _journal WHERE status='done'")]
        if any(s.name in done and not s.compensable for s in self.steps):
            raise Refused("the pivot has run: no automatic compensation; escalate to a person")
        for s in reversed(self.steps):
            if s.name in done and s.undo is not None:
                if not s.compensable: raise Refused("pivot cannot be compensated")
                s.undo(); self.ctx.con.execute("DELETE FROM _journal WHERE step=?", (s.name,))
                self.ctx.record.append({"step": s.name, "line": "outcome", "what": "compensated"})
        self.ctx.soak_errors.clear(); self.ctx.soak_hours = 0; self.ctx.soak1_hours = 0


def archive_column_if_needed(c: Ctx):
    if c.archive_hash is None:
        archive_column(c)


# ----------------------------------------------------------------------------- soak detection arithmetic (B5)
def detection_rate(period: float, soak: float, trials=2000, seed=SEED) -> float:
    r = random.Random(seed)
    return sum(fires_in(period, r.uniform(0, period), 0, soak) for _ in range(trials)) / trials


# ----------------------------------------------------------------------------- replication lag and lock queue (C)
def backfill_lag(total=2_000_000, r_prim=20_000, r_repl=6_000, fg=1_000, batch=10_000, bound=5.0, throttle=True, dt=0.1):
    """Abstract model: the primary produces backfill rows at r_prim rows/s while not paused; foreground writes add fg rows/s of
    replay work; the replica replays r_repl rows/s. Lag (s) = backlog / r_repl. With throttle, a new batch starts only when lag <= bound."""
    t = backlog = done = 0.0
    peak = 0.0
    bf_done = None
    left_in_batch = 0.0
    while done < total or backlog > 1e-9:
        lag = backlog / r_repl
        if done < total and left_in_batch <= 0 and (not throttle or lag <= bound):
            left_in_batch = min(batch, total - done)
        produced = 0.0
        if left_in_batch > 0:
            produced = min(left_in_batch, r_prim * dt); left_in_batch -= produced; done += produced
        backlog += produced + fg * dt
        if done >= total and bf_done is None and left_in_batch <= 0: bf_done = t + dt
        backlog = max(0.0, backlog - r_repl * dt)
        peak = max(peak, backlog / r_repl)
        t += dt
        if t > 10_000: break
        if done >= total and backlog <= fg * dt + 1e-6 and left_in_batch <= 0: break
    return {"peak_lag_s": round(peak, 2), "backfill_done_s": round(bf_done, 1), "replica_caught_up_s": round(t, 1), "bound_s": bound, "batch_replay_s": round(batch / r_repl, 2)}


def lock_queue(timeout_s: float | None, arrivals=100.0, blocker_s=30.0, ddl_s=0.5):
    """A reader holds a shared lock for blocker_s; an exclusive-lock DDL arrives at t=0; later requests queue behind it.
    Modelled on PostgreSQL's lock conflict rules (ACCESS EXCLUSIVE conflicts with every mode) and lock_timeout; a teaching model."""
    if timeout_s is not None and timeout_s < blocker_s:
        return {"ddl": "aborted by lock_timeout", "queue_peak": int(arrivals * timeout_s), "wait_s": timeout_s}
    return {"ddl": "ran", "queue_peak": int(arrivals * (blocker_s + ddl_s)), "wait_s": blocker_s + ddl_s}


# ----------------------------------------------------------------------------- replica promotion (D)
class Cluster:
    """A primary that has failed and two replicas. `acked` transactions were acknowledged to clients; each replica has replayed
    all but `lag` of them. Asynchronous: lags drawn from the seed (r1 0..40, r2 0..25 transactions). Synchronous: the standby named in
    `sync` has lag 0 by construction (a commit is acknowledged only after it has replayed there); `strict` refuses writes when no
    synchronous standby is available."""

    def __init__(self, seed, mode="async", lags=None, strict=False, sync_available=True):
        r = random.Random(f"cluster:{seed}")
        self.acked = 1000 + r.randint(0, 500)
        lag = lags or {"r1": r.randint(0, 40), "r2": r.randint(0, 25)}
        self.mode, self.strict, self.epoch, self.sync = mode, strict, 1, ("r2" if mode == "sync" else None)
        if mode == "sync":
            lag = dict(lag); lag["r2"] = 0
        self.rep = {n: self.acked - l for n, l in lag.items()}
        self.writes_refused = 0
        if mode == "sync" and strict and not sync_available:
            self.writes_refused = 1                   # the primary blocks commits until a synchronous standby returns

    def lost_if_promoted(self, name):
        return self.acked - self.rep[name]


def promote(cluster: Cluster, policy="governed", bound=30, fencing=True):
    """Governed: highest replayed position; refuse and escalate if its lag exceeds the bound. Naive: first replica listed."""
    names = list(cluster.rep)
    if policy == "naive":
        pick = names[0]
    else:
        pick = max(names, key=lambda n: (cluster.rep[n], n))
    lost = cluster.lost_if_promoted(pick)
    if policy == "governed" and lost > bound:
        return {"refused": True, "escalated": "tier-three", "stated_loss": lost, "writes": 0}
    cluster.epoch += 1
    return {"refused": False, "picked": pick, "stated_loss": lost, "actual_loss": cluster.acked - cluster.rep[pick], "epoch": cluster.epoch,
            "writes": 1}


def zombie_writes(cluster: Cluster, fencing: bool, attempts=20) -> int:
    """The old primary comes back at epoch 1 and receives `attempts` client writes; fencing rejects them once epoch > 1."""
    acc = 0
    for _ in range(attempts):
        if fencing and cluster.epoch > 1:
            continue
        acc += 1
    return acc


# ----------------------------------------------------------------------------- network (E)
LEAVES = ["l1", "l2", "l3", "l4"]; SPINES = ["s1", "s2"]
HOSTS = {"h1": "l1", "h2": "l1", "h3": "l2", "h4": "l2", "h5": "l3", "h6": "l3", "h7": "l4", "h8": "l4"}
CAP = 100.0
FLOWS = [("h1", "h3", 70), ("h2", "h5", 50), ("h3", "h7", 20), ("h4", "h8", 15), ("h5", "h1", 10), ("h6", "h2", 10),
         ("h7", "h4", 20), ("h8", "h6", 15), ("h3", "h5", 10), ("h4", "h6", 10), ("h5", "h7", 10), ("h6", "h8", 10)]


def link_loads(drained: set[tuple[str, str]] = frozenset()):
    """ECMP over the two spines. Directed links (leaf, spine) and (spine, leaf). Returns (loads, partitioned flows)."""
    loads: dict[tuple[str, str], float] = {}; part = []
    for a, b, d in FLOWS:
        la, lb = HOSTS[a], HOSTS[b]
        if la == lb: continue
        ok = [s for s in SPINES if (la, s) not in drained and (s, la) not in drained and (s, lb) not in drained and (lb, s) not in drained]
        if not ok: part.append((a, b)); continue
        for s in ok:
            for e in ((la, s), (s, lb)):
                loads[e] = loads.get(e, 0) + d / len(ok)
    return loads, part


def whatif_drain(links: list[tuple[str, str]]):
    drained = set(links) | {(b, a) for a, b in links}
    loads, part = link_loads(drained)
    over = {k: v for k, v in loads.items() if v > CAP}
    return {"allowed": not over and not part, "max_util": round(max(loads.values()) / CAP, 3) if loads else 0.0,
            "overloaded": sorted(over), "partitioned": part}


class Fleet:
    """12 devices with a configuration hash each; hidden faults the model does not know."""

    def __init__(self, hidden_static=("r5", "r9"), mgmt_cut=("r3", "r6", "r8", "r11")):
        self.dev = {f"r{i}": {"cfg": f"v1", "reachable": True, "pending": None} for i in range(1, 13)}
        self.hidden_static, self.mgmt_cut = set(hidden_static), set(mgmt_cut)
        self.changed: list[str] = []

    def apply(self, d, confirmed_timer=None):
        dev = self.dev[d]; dev["pending"] = dev["cfg"]
        dev["cfg"] = "v2"; self.changed.append(d)
        if d in self.mgmt_cut: dev["reachable"] = False
        return confirmed_timer

    def probe_loss(self, d):
        return self.dev[d]["cfg"] == "v2" and d in self.hidden_static

    def confirm_or_expire(self, d, with_timer: bool):
        dev = self.dev[d]
        if dev["reachable"]:
            dev["pending"] = None; return "confirmed"
        if with_timer:
            dev["cfg"] = dev["pending"]; dev["reachable"] = True; dev["pending"] = None; return "auto-reverted"
        return "lost"

    def revert(self, d):
        dev = self.dev[d]
        if dev["reachable"] and dev["cfg"] == "v2": dev["cfg"] = "v1"; self.changed.remove(d)


def rollout(fleet: Fleet, waves=(1, 3, 8), canary=("r5",)):
    order = list(canary) + [d for d in fleet.dev if d not in canary]
    i = 0
    for w in waves:
        batch = order[i:i + w]; i += w
        for d in batch: fleet.apply(d)
        bad = [d for d in batch if fleet.probe_loss(d)]
        if bad:
            for d in batch: fleet.revert(d)
            return {"halted_in_wave": waves.index(w) + 1, "bad": bad, "changed_after": list(fleet.changed)}
    return {"halted_in_wave": None, "bad": [], "changed_after": list(fleet.changed)}


def damping(events_min: list[tuple[float, str]], half_life=15.0, withdrawal=1000.0, readv=1000.0, suppress=3000.0, reuse=750.0, max_suppress=60.0):
    """RFC 2439 style exponential decay with the Juniper constants of RFC 7196 Table 1. events: (minute, 'w'|'a')."""
    pen, t, suppressed = 0.0, 0.0, False
    first_suppress = None
    for tm, kind in events_min:
        pen *= 2 ** (-(tm - t) / half_life); t = tm
        pen += withdrawal if kind == "w" else readv
        if not suppressed and pen >= suppress:
            suppressed = True; first_suppress = (tm, pen)
    return {"penalty": pen, "suppressed": suppressed, "first_suppress": first_suppress}


def minutes_to_reuse(pen: float, half_life=15.0, reuse=750.0, max_suppress=60.0) -> float:
    return min(max_suppress, half_life * math.log2(pen / reuse)) if pen > reuse else 0.0
