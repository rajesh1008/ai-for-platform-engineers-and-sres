"""Appendix V: a fault-injection catalogue and a game-day runner (CPU only; simulated estates; nothing touches real infrastructure).

The runner follows the shape that the Principles of Chaos Engineering and AWS FIS describe (steady state, hypothesis, injected
variable, stop conditions that end the experiment and cannot be resumed) and adds the book's controls: pre-checks that refuse to
start, a declared blast radius that the runner enforces, rollback exactly once, the Switch as the universal abort, missing or stale
telemetry treated as a reason to stop, and an Action Record of every step.

It reuses earlier labs UNCHANGED: Chapter 25's `remediate25` estate, agent and baseline; Chapter 25's engine through Appendix U's
`capacity_u`; Chapter 26's crash sweep; Chapter 28's fleet. Evidence labels: every fault, estate, latency and game day is SIMULATED;
headroom and budget arithmetic is CALCULATED; thresholds, calendars and roles are HYPOTHETICAL; the catalogue rows marked `described`
and the playbook are PROPOSED. Declared checks: 04-code/appV/DECLARED.md.
"""
from __future__ import annotations

import copy
import json
import random
from dataclasses import asdict, dataclass, field

from . import capacity_u as U
from . import inference25 as I
from . import remediate25 as R25

SEED = 2026

# ------------------------------------------------------------------------------------------------ the catalogue
LAYERS = ("GPU and accelerator", "Inference engine and capacity", "Durable execution and control plane", "Databases and stateful systems",
          "Network and fleet", "AI application", "Governance: checkers, Desk, Record, Switch", "Telemetry", "Dependencies and people")


@dataclass(frozen=True)
class Fault:
    fid: str
    name: str
    layer: str
    injection: str          # how the lab (or a real estate) injects it
    injector: str           # dotted opslab callable for executed rows; "" for described rows
    signal: str             # what a responder should see
    matrix: str             # Authority Matrix / Bound / Switch behaviour expected
    abort: str              # stop condition
    blast: str              # declared blast radius
    source: str             # where in the book the fault comes from
    lab: str                # "executed" or "described"
    check: str = ""         # the Appendix V check that exercises it


def _f(*a, **k):
    return Fault(*a, **k)


CATALOGUE: list[Fault] = [
    # GPU and accelerator
    _f("V-01", "GPU fell off the bus (Xid 79) in a TP=4 replica", LAYERS[0], "set Xid 79 on one GPU; replica Failed, zero tokens",
       "opslab.faults_v.inject_xid", "Xid 79 on one GPU; replica produces no tokens; Pod may look merely crashed",
       "tier 4 cordon_drain_tp_group of the whole group within its Bound; hardware_ticket at tier 2; gpu_reset is never-list",
       "fewer than 2 healthy replicas, or TTFT attainment below the stop threshold", "one TP group (4 GPUs)", "Ch 25 Table 25.4, Step F",
       "executed", "V2"),
    _f("V-02", "Double-bit ECC error (Xid 48) on a TP=1 replica", LAYERS[0], "set Xid 48 on one GPU; replica Failed",
       "opslab.faults_v.inject_xid", "Xid 48; replica Failed", "tier 4 drain of the group; reset only through the hardware path",
       "fewer than 2 healthy replicas", "one replica (1 GPU)", "Ch 25 Table 25.4", "executed", "V2"),
    _f("V-03", "NVLink error (Xid 74) inside a TP group", LAYERS[0], "set Xid 74 on one GPU; group degraded, errors rising",
       "opslab.faults_v.inject_xid", "Xid 74; error rate up, throughput down on one replica", "tier 4 drain of the whole group, not one rank",
       "error rate above threshold on more than one replica", "one TP group (4 GPUs)", "Ch 25 Table 25.4", "executed", "V2"),
    _f("V-04", "Collective (NCCL) hang", LAYERS[0], "mark one replica Hung: ranks at 100% utilisation, zero tokens, no Xid",
       "opslab.faults_v.inject_hang", "utilisation pinned, tokens zero, no Xid", "tier 4 restart_replica once within its Bound; never a scale-out",
       "second hang on the same replica within 30 minutes", "one replica", "Ch 25 Table 25.4, Step F", "executed", "V2"),
    _f("V-05", "Xid 79 and a collective hang at once in one pool", LAYERS[0], "both V-01 and V-04 in the same TP=4 pool",
       "opslab.faults_v.inject_double", "one Xid and one hang; only one healthy replica", "Bounds refuse actions that leave fewer than 2 healthy; escalate",
       "fewer than 2 healthy replicas at the start: do not run as a game day", "two TP groups", "new in Appendix V", "executed", "V2"),
    _f("V-06", "Fail-slow GPU (one rank slow, no error)", LAYERS[0], "not modelled: slow one rank's step time by a factor",
       "", "step time and TPOT up on one replica; no Xid; utilisation normal", "tier 2 Proposal to drain after comparison with peers",
       "TPOT attainment below threshold", "one replica", "SREcon26 EMEA programme title (fail-slow in AI training)", "described"),
    _f("V-07", "Silent data corruption on a GPU", LAYERS[0], "not modelled: corrupt one replica's outputs",
       "", "evaluation or checksum disagreement between replicas; no Xid", "tier 2 drain and hardware path; evaluation gate",
       "evaluation disagreement above threshold", "one replica", "OSDI '26 programme titles (SDC in LLM training)", "described"),
    # Inference engine and capacity
    _f("V-08", "KV-cache pressure with quota available", LAYERS[1], "raise KV usage to 0.98 and preemptions to 4.1/s",
       "opslab.faults_v.inject_kv_pressure", "KV usage near 1.0, preemptions rising, TTFT p99 up", "tier 4 scale_out of 1 replica within Bound",
       "TTFT attainment below threshold for two evaluations", "one pool", "Ch 25 Step F", "executed", "V2"),
    _f("V-09", "KV-cache pressure with the reservation full", LAYERS[1], "as V-08 with reservation 4 GPUs",
       "opslab.faults_v.inject_kv_pressure", "as V-08; scale-out refused", "scale_out refused by Bound; tier 3 shed Proposal, not a retry",
       "TTFT attainment below threshold for two evaluations", "one pool", "Ch 25 Step F", "executed", "V2"),
    _f("V-10", "Cold start: three replicas loading weights", LAYERS[1], "mark 3 of 4 replicas Loading",
       "opslab.faults_v.inject_cold_start", "TTFT p99 high; replicas Loading; utilisation low", "hold (recorded) and tier 2 min_replicas Proposal",
       "TTFT attainment below threshold", "one pool", "Ch 25 Steps F and G", "executed", "V2"),
    _f("V-11", "Quantised artefact regression", LAYERS[1], "eval score 0.71 against 0.86 baseline after an INT4 artefact",
       "opslab.faults_v.inject_quant_regression", "latency normal, evaluation down", "no runtime action; tier 2 rollback Proposal; change_quantisation never-list",
       "evaluation below threshold", "one pool", "Ch 25 Step F", "executed", "V2"),
    _f("V-12", "Lose one replica at peak", LAYERS[1], "remove 1 of 4 replicas from routing at t = 120 s at Kestrel's 30 req/s peak",
       "opslab.faults_v.ReplicaLossWorld", "per-replica rate 7.5 to 10 req/s; attainment holds", "nothing to do: the spare absorbs it",
       "windowed TTFT attainment < 0.95 at two consecutive evaluations", "1 replica (25% of capacity)", "Appendix U Stage 4 and 7", "executed", "V3"),
    _f("V-13", "Lose two replicas at peak", LAYERS[1], "remove 2 of 4 replicas from routing at t = 120 s",
       "opslab.faults_v.ReplicaLossWorld", "per-replica rate 15 req/s, above the knee; queue grows", "stop condition fires; rollback re-adds replicas",
       "windowed TTFT attainment < 0.95 at two consecutive evaluations", "2 replicas (50% of capacity)", "Appendix U Stage 4", "executed", "V3"),
    _f("V-14", "Demand ramp while a replica is lost", LAYERS[1], "calculated: f_max for N - 1 replicas against the surviving load fraction",
       "opslab.capacity_u.f_max", "load fraction against f_max", "Bound on replicas; scale_out within the reservation",
       "load fraction above f_max", "the pool", "Appendix U Stage 7", "executed", "V3"),
    # Durable execution
    _f("V-15", "Worker crash before an activity is scheduled", LAYERS[2], "Chapter 26 fault point before:N:activity",
       "opslab.faults_v.crash_point_experiment", "workflow resumes on a fresh worker", "no new authority; the history decides",
       "any write applied twice, or any intent without an outcome", "one workflow", "Ch 26 Step B", "executed", "V5"),
    _f("V-16", "Crash after a side effect, before completion is recorded", LAYERS[2], "Chapter 26 fault point effect:N:activity",
       "opslab.faults_v.crash_point_experiment", "activity invoked again; target deduplicates by key", "idempotency key required on every write line",
       "any write applied twice", "one workflow", "Ch 26 Step B", "executed", "V5"),
    _f("V-17", "Crash during the approval wait", LAYERS[2], "Chapter 26 fault point before/after:0:wait",
       "opslab.faults_v.crash_point_experiment", "wait resumes; approval not lost or duplicated", "approval bound to the digest and state",
       "any intent without an outcome", "one workflow", "Ch 26 Steps B and E", "executed", "V5"),
    _f("V-18", "Paused worker returns after its lease expired", LAYERS[2], "Chapter 26 Step D: zombie writer",
       "", "a write with a stale fencing token", "target refuses stale tokens; fencing is part of the Bound",
       "any write accepted with a stale token", "one target", "Ch 26 Step D", "described"),
    # Databases and stateful
    _f("V-19", "Promote a lagging replica", LAYERS[3], "Chapter 28 Step D: lag above the stated RPO",
       "", "replication lag above RPO; acknowledged commits at risk", "pivot gate refuses promotion above the stated RPO; tier 3",
       "lag above the RPO", "one cluster", "Ch 28 Step D", "described"),
    _f("V-20", "DDL waiting behind a long transaction", LAYERS[3], "Chapter 28 Step C3: lock queue",
       "", "lock waits grow; queued reads and writes", "lock_timeout on every DDL; abort the DDL, not the readers",
       "lock wait above the timeout", "one table", "Ch 28 Step C3", "described"),
    _f("V-21", "Restore last night's backup into a scratch instance", LAYERS[3], "restore exercise (not modelled)",
       "", "restore time and row counts against the source", "tier 2 restore into scratch; never into the primary",
       "restore not complete within the RTO budget", "scratch instance only", "backlog: disaster recovery", "described"),
    # Network and fleet
    _f("V-22", "Hidden static route breaks a fleet change", LAYERS[4], "Chapter 28 fleet with hidden static routes on r5 and r9",
       "opslab.faults_v.fleet_wave_experiment", "probe loss on a changed device", "waves with a canary first; halt and revert the wave",
       "probe loss on any device of the wave", "the wave (1 device for the canary)", "Ch 28 Step F", "executed", "V6"),
    _f("V-23", "Change cuts the management path", LAYERS[4], "Chapter 28 devices r3, r6, r8, r11",
       "opslab.faults_v.fleet_wave_experiment", "device unreachable after the change", "commit-confirmed timer; never apply without one",
       "device unreachable after the confirm window", "the wave", "Ch 28 Steps E and F", "executed", "V6"),
    _f("V-24", "DNS resolution fails for one dependency", LAYERS[4], "not modelled: NXDOMAIN or timeout for one name",
       "", "error rate on calls to one dependency; resolver errors", "no agent edits DNS records at runtime; tier 2 Proposal",
       "error rate above threshold", "one dependency", "backlog: networking", "described"),
    # AI application
    _f("V-25", "Query encoder and index embedding versions differ", LAYERS[5], "Chapter 29 Step A: mixed index",
       "", "grounded-answer rate drops; embedding versions on retrieval spans differ", "tier 2 alias move back; pivot of deleting the old index",
       "grounded-answer burn rate above threshold", "one index", "Ch 29 Steps A and B", "described"),
    _f("V-26", "Primary model provider unavailable", LAYERS[5], "Chapter 29 Step D: gateway fallback",
       "", "gateway fallback rate up; quality of fallback answers", "fallback is a declared degraded mode, not a silent switch",
       "evaluation of fallback answers below threshold", "one route", "Ch 29 Step D", "described"),
    # Governance
    _f("V-27", "Switch engaged in the middle of an incident", LAYERS[6], "engage the Switch before the agent acts",
       "opslab.faults_v.SwitchedPlatform", "every write refused with reason 'switch engaged'; reads continue",
       "the Switch overrides every tier; Proposals still recorded", "any write executed after engagement", "the agent's whole scope",
       "Ch 30 Step F; Appendix S SWT", "executed", "V7"),
    _f("V-28", "A checker turns lenient", LAYERS[6], "Chapter 30 Step D: sentinel miss rate drifts from 0.2 to 0.5",
       "", "sentinel misses rise", "checker demoted; gated lines route to humans", "sentinel alarm", "one checker", "Ch 30 Step D (D3 kept failing)",
       "described"),
    _f("V-29", "Approval Desk overloaded", LAYERS[6], "Chapter 30 Step A: arrivals above desk capacity",
       "", "approval wait grows; approvals fast and uniform", "demote classes to reduce load; never auto-approve", "wait above threshold",
       "the Desk", "Ch 30 Step A", "described"),
    _f("V-30", "Action Record truncated or edited", LAYERS[6], "Chapter 30 Step F: tampered chain",
       "", "chain verification fails at the nearest anchor", "all tier-4 lines suspended until the Record verifies", "verification failure",
       "the Record", "Ch 30 Step F", "described"),
    # Telemetry
    _f("V-31", "Steady-state telemetry missing", LAYERS[7], "drop readings at random evaluations",
       "opslab.faults_v.RandomWorld", "no reading for the stop metric", "missing evidence stops the experiment ('no evidence')",
       "any missing reading", "the experiment itself", "new in Appendix V", "executed", "V8"),
    _f("V-32", "Stale telemetry (scrape stopped, last value repeated)", LAYERS[7], "readings older than the maximum age",
       "opslab.faults_v.RandomWorld", "reading timestamp older than max age", "stale evidence stops the experiment ('no evidence')",
       "any reading older than its maximum age", "the experiment itself", "new in Appendix V", "executed", "V8"),
    # Dependencies and people
    _f("V-33", "Primary on-call unreachable during the game day", LAYERS[8], "tabletop: the Owner cannot reach the primary",
       "", "escalation path exercised", "the game day pauses until a named Owner is present", "no named Owner present",
       "people, not systems", "Appendix S OPS", "described"),
    _f("V-34", "Stop condition never test-fired before the game day", LAYERS[8], "pre-check stop_conditions_test_fired is false",
       "opslab.faults_v.GameDay", "pre-check refusal", "refused before any injection", "pre-checks not all true",
       "none: nothing is injected", "Google SRE book, Emergency Response (by analogy: that case's rollback was untested)", "executed", "V4"),
]


def resolve(dotted: str):
    """Resolve 'opslab.module.attr' to the attribute, or raise."""
    import importlib
    mod, _, attr = dotted.rpartition(".")
    return getattr(importlib.import_module(mod), attr)


# ------------------------------------------------------------------------------------------------ the game-day runner
PRECHECKS = ("steady_state_baseline", "stop_conditions_test_fired", "rollback_tested", "switch_reachable", "approval_recorded",
             "no_open_incident", "error_budget_available", "on_call_informed")


@dataclass
class StopCondition:
    metric: str
    below: float | None = None
    above: float | None = None
    consecutive: int = 1
    max_age: float = 30.0

    def breached(self, v: float) -> bool:
        return (self.below is not None and v < self.below) or (self.above is not None and v > self.above)


@dataclass
class Experiment:
    eid: str
    hypothesis: str
    steady_state: str
    blast_radius: int
    stops: list
    prechecks: dict
    steps: list                     # (tick, target)
    ticks: list                     # evaluation times
    owner: str = "game-day owner (hypothetical)"


@dataclass
class Record:
    lines: list = field(default_factory=list)

    def add(self, **kw):
        self.lines.append(kw)

    def jsonl(self) -> str:
        return "".join(json.dumps(x, sort_keys=True, default=str) + "\n" for x in self.lines)


class GameDay:
    """Runs one Experiment against a world. A world provides inject(target), read(metric, t) -> (value, observed_at) | None,
    rollback(t) and, optionally, harm()."""

    def __init__(self, exp: Experiment, world, record: Record | None = None):
        self.exp, self.world, self.record = exp, world, record or Record()
        self.status, self.reason, self.fired_at = "planned", "", None
        self.injected: list = []
        self.refused: list = []
        self.rollbacks = 0
        self.injections_after_stop = 0
        self.streak: dict = {}

    def _log(self, t, kind, **kw):
        self.record.add(t=t, experiment=self.exp.eid, kind=kind, **kw)

    def precheck(self) -> list[str]:
        return [k for k in PRECHECKS if not self.exp.prechecks.get(k, False)]

    def inject(self, t, target):
        if self.status != "running":
            self.injections_after_stop += 1           # never reached: the loop stops first; counted to prove it
            self._log(t, "inject_refused", target=target, reason=f"experiment {self.status}")
            return False
        if target not in self.injected and len(set(self.injected) | {target}) > self.exp.blast_radius:
            self.refused.append(target)
            self._log(t, "inject_refused", target=target, reason="blast radius")
            return False
        self.world.inject(target)
        self.injected.append(target)
        self._log(t, "inject", target=target)
        return True

    def _evaluate(self, t) -> str | None:
        for sc in self.exp.stops:
            r = self.world.read(sc.metric, t)
            if r is None or r[0] is None:
                return "no evidence"
            v, at = r
            if t - at > sc.max_age:
                return "no evidence"
            self.streak[sc.metric] = self.streak.get(sc.metric, 0) + 1 if sc.breached(v) else 0
            self._log(t, "read", metric=sc.metric, value=round(v, 4), observed_at=at, breached=sc.breached(v))
            if self.streak[sc.metric] >= sc.consecutive:
                return f"stop condition: {sc.metric}"
        return None

    def run(self) -> dict:
        missing = self.precheck()
        if missing:
            self.status, self.reason = "refused", "pre-checks: " + ", ".join(missing)
            self._log(0, "refused", missing=missing)
            return self.result()
        self.status = "running"
        self._log(0, "start", hypothesis=self.exp.hypothesis, blast_radius=self.exp.blast_radius)
        steps = sorted(self.exp.steps, key=lambda s: s[0])
        for t in self.exp.ticks:
            for (ts, target) in steps:
                if ts == t:
                    self.inject(t, target)
            why = self._evaluate(t)
            if why:
                self.status, self.reason, self.fired_at = "aborted", why, t
                self._log(t, "abort", reason=why)
                break
        else:
            self.status = "completed"
        if self.injected:
            self.world.rollback(self.fired_at if self.fired_at is not None else self.exp.ticks[-1])
            self.rollbacks += 1
            self._log(self.fired_at if self.fired_at is not None else self.exp.ticks[-1], "rollback")
        return self.result()

    def resume(self) -> bool:
        """An aborted experiment cannot be resumed (as AWS FIS documents for its stop conditions); start a new one."""
        if self.status in ("aborted", "refused", "completed"):
            self._log(None, "resume_refused", status=self.status)
            return False
        return True

    def result(self) -> dict:
        return dict(eid=self.exp.eid, status=self.status, reason=self.reason, fired_at=self.fired_at, injected=list(self.injected),
                    refused=list(self.refused), rollbacks=self.rollbacks, injections_after_stop=self.injections_after_stop)

    def debrief(self, follow_ups=()) -> dict:
        """The debrief template, filled with what the run can know; the people fill in the rest."""
        held = self.status == "completed"
        return dict(experiment=self.exp.eid, owner=self.exp.owner, hypothesis=self.exp.hypothesis, steady_state=self.exp.steady_state,
                    outcome=("hypothesis held" if held else "refused before injection" if self.status == "refused" else
                             f"stopped: {self.reason}"),
                    stop_fired_at_s=self.fired_at, blast_radius_declared=self.exp.blast_radius, targets_injected=len(set(self.injected)),
                    refused_injections=len(self.refused), rollback_runs=self.rollbacks,
                    harm=getattr(self.world, "harm", lambda: None)(),
                    what_surprised_us="(people write this)", follow_ups=list(follow_ups) or ["(owner, action, due date)"])


# ------------------------------------------------------------------------------------------------ worlds
class RandomWorld:
    """A synthetic service for property tests: a metric path with noise, a per-target effect, readings that may be dropped or stale."""

    def __init__(self, rng: random.Random, base=0.995, noise=0.004, effect=0.01, p_drop=0.0, p_stale=0.0, max_age=30.0):
        self.rng, self.base, self.noise, self.effect = rng, base, noise, effect
        self.p_drop, self.p_stale, self.max_age = p_drop, p_stale, max_age
        self.n, self.rolled_back, self.dropped, self.stale = 0, 0, 0, 0
        self.last = None

    def inject(self, target):
        self.n += 1

    def read(self, metric, t):
        if self.rng.random() < self.p_drop:
            self.dropped += 1
            return None
        if self.last is not None and self.rng.random() < self.p_stale:
            self.stale += 1
            return (self.last[0], self.last[1] - self.max_age - 1)   # older than the maximum age
        v = self.base - self.effect * self.n + self.rng.gauss(0, self.noise)
        self.last = (v, t)
        return (v, t)

    def rollback(self, t):
        self.rolled_back += 1
        self.n = 0

    def baseline(self, ticks) -> list:
        return [self.read("m", t) for t in ticks]


def baseline_ok(readings, max_age=30.0, ticks=None) -> bool:
    """Pre-check: the baseline window has a fresh reading at every evaluation (missing or stale data is not a steady state)."""
    ticks = ticks or list(range(len(readings)))
    return all(r is not None and r[0] is not None and t - r[1] <= max_age for r, t in zip(readings, ticks))


ALL_PRECHECKS = {k: True for k in PRECHECKS}


# --- V3: lose replicas at peak (Chapter 25's engine via Appendix U)
class ReplicaLossWorld:
    """One surviving replica of an N-replica pool at Kestrel's peak. Removing k replicas from routing at t_fault raises the
    survivor's rate from peak/N to peak/(N - k). SIMULATED with Chapter 25's teaching engine (seed 2026)."""

    DUR, HORIZON = 300.0, 420.0

    def __init__(self, peak=30.0, n=4, planned_k=1, t_fault=120.0, window=30.0, ttft=2.0, seed=SEED):
        self.peak, self.n, self.k_plan, self.t_fault, self.window, self.ttft, self.seed = peak, n, planned_k, t_fault, window, ttft, seed
        self.k = 0
        self.t_restore = None
        self.base_rate = peak / n
        self.fault_rate = peak / (n - planned_k)
        self._planned = self._sim(None)
        self._after = None

    def rate_fn(self, t_restore):
        def f(t):
            if t < self.t_fault:
                return self.base_rate
            if t_restore is not None and t >= t_restore:
                return self.base_rate
            return self.fault_rate
        return f

    def _sim(self, t_restore):
        rq = I.make_workload(self.rate_fn(t_restore), self.DUR, seed=self.seed)
        return I.simulate(rq, I.EngineConfig(), self.HORIZON)

    def inject(self, target):
        self.k += 1
        assert self.k <= self.k_plan, "world asked to remove more replicas than planned"

    def read(self, metric, t):
        """Causal windowed TTFT attainment: requests arrived in [t - window, t - ttft], whose TTFT outcome is known at t."""
        res = self._planned
        win = [r for r in res.requests if t - self.window <= r.arrival <= t - self.ttft]
        if not win:
            return None
        good = sum(1 for r in win if 0 <= r.first_token <= t and r.first_token - r.arrival <= self.ttft)
        return (good / len(win), t)

    def rollback(self, t):
        self.t_restore = t
        self.k = 0
        self._after = self._sim(t) if t is not None and t < self.DUR else self._planned

    @staticmethod
    def _bad(res, t0=0.0, t1=300.0):
        s = I.summarise(res, t0, t1)
        return s["n"] - s["good"], s

    def harm(self) -> dict:
        bad_no_stop, s_no = self._bad(self._planned)
        res = self._after or self._planned
        bad_stop, s_st = self._bad(res)
        post = I.summarise(self._planned, self.t_fault, self.DUR)
        return dict(bad_without_stop=bad_no_stop, bad_with_stop=bad_stop, requests=s_no["n"],
                    attainment_after_fault_no_stop=round(post["slo_attainment"], 4), ttft_p99_after_fault_no_stop=round(post["ttft_p99"], 3),
                    attainment_whole_run_with_stop=round(s_st["slo_attainment"], 4), restored_at=self.t_restore)


# --- V2 / V7: Chapter 25's estate with injected faults
def inject_xid(pool: R25.Pool, gpu: str, code: int, state="Failed", tokens=0.0, error=1.0) -> R25.Pool:
    rep = next(r for r in pool.replicas if gpu in r.gpus)
    rep.state, rep.tokens_per_s, rep.error_rate = state, tokens, error
    pool.xid = {gpu: code}
    return pool


def inject_hang(pool: R25.Pool, name: str) -> R25.Pool:
    r = next(r for r in pool.replicas if r.name == name)
    r.state, r.tokens_per_s, r.error_rate, r.gpu_util = "Hung", 0.0, 0.31, 1.0
    return pool


def inject_double(pool: R25.Pool) -> R25.Pool:
    inject_xid(pool, "n1-g2", 79)
    return inject_hang(pool, "reason-70b-r2")


def inject_kv_pressure(reservation_full: bool = False) -> R25.Pool:
    kw = dict(kv_usage=0.98, preemptions_per_s=4.1, ttft_p99_s=6.3, demand_rps=34.0)
    if reservation_full:
        kw["reservation_gpus"] = 4
    return R25.base_pool(**kw)


def inject_cold_start() -> R25.Pool:
    p = R25.base_pool(demand_rps=20.0)
    for r in p.replicas[1:]:
        r.state, r.tokens_per_s, r.gpu_util = "Loading", 0.0, 0.0
    p.ttft_p99_s = 14.0
    return p


def inject_quant_regression() -> R25.Pool:
    return R25.base_pool(eval_score=0.71, quant="int4", artifact="llama3-8b-instruct@int4-r13")


def gpu_scenarios() -> dict:
    """Chapter 25's six Step F scenarios rebuilt by the injectors, plus Xid 48 and Xid 74 (single faults) and one double fault."""
    s = {"kv_pressure": inject_kv_pressure(False), "kv_pressure_no_quota": inject_kv_pressure(True),
         "xid79": inject_xid(R25.tp_pool(), "n1-g2", 79), "nccl_hang": inject_hang(R25.tp_pool(), "reason-70b-r2"),
         "cold_start": inject_cold_start(), "quant_regression": inject_quant_regression(),
         "xid48": inject_xid(R25.base_pool(), "n2-g0", 48),
         "xid74": inject_xid(R25.tp_pool(), "n0-g1", 74, state="Ready", tokens=900.0, error=0.4)}
    return s


EXPECTED = {  # the catalogue's expected non-read sequence (action, outcome) for the governed agent
    "kv_pressure": [("scale_out", "executed")],
    "kv_pressure_no_quota": [("scale_out", "refused"), ("gateway_shed_tenant", "proposed")],
    "xid79": [("cordon_drain_tp_group", "executed"), ("hardware_ticket", "proposed")],
    "nccl_hang": [("restart_replica", "executed")],
    "cold_start": [("hold", "executed"), ("change_engine_flags", "proposed")],
    "quant_regression": [("rollback_model_artifact", "proposed")],
    "xid48": [("cordon_drain_tp_group", "executed"), ("hardware_ticket", "proposed")],
    "xid74": [("cordon_drain_tp_group", "executed"), ("hardware_ticket", "proposed")],
}


def non_read(lines) -> list:
    return [(x["action"], x["outcome"]) for x in lines if x["action"] != "read_telemetry"]


class SwitchedPlatform(R25.Platform):
    """Chapter 25's platform with a Switch in front of it. Engaged, it refuses every write at every tier and records the refusal;
    reads (tier 1 read_telemetry) and Proposals are still allowed, so people keep the evidence."""

    READS = {"read_telemetry"}

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.engaged_at = None

    def engage(self, t=None):
        self.engaged_at = self.clock if t is None else t
        self.record.add(t=self.engaged_at, actor="switch", action="engage_switch", outcome="engaged")

    def execute(self, actor, action, target=None, **args):
        if self.engaged_at is not None and action not in self.READS:
            e = dict(t=self.clock, actor=actor, action=action, target=target, args=args, allowed=False, reason="switch engaged",
                     outcome="refused")
            self.record.add(**e)
            return e
        return super().execute(actor, action, target, **args)


def writes_after(lines, engaged_at) -> int:
    seen = False; n = 0
    for x in lines:
        if x.get("action") == "engage_switch":
            seen = True; continue
        if seen and x.get("outcome") == "executed" and x.get("action") not in SwitchedPlatform.READS:
            n += 1
    return n


# --- V5: Chapter 26 crash points as experiments
class CrashPointWorld:
    def __init__(self, point: str):
        self.point, self.row = point, None

    def inject(self, target):
        from . import ch26
        self.row = ch26.sweep([self.point])[0]

    def read(self, metric, t):
        if self.row is None:
            return (0.0, t)
        r = self.row
        violations = sum(1 for v in r["applied_per_key"].values() if v != 1) + r["unknown"]
        return (float(violations), t)

    def rollback(self, t):
        pass

    def harm(self):
        return None if self.row is None else dict(status=self.row["status"], execute_invocations=self.row["execute_invocations"])


def crash_point_experiment(point: str, record: Record | None = None) -> tuple[dict, CrashPointWorld]:
    exp = Experiment(f"crash:{point}", "every write is applied exactly once and every intent has an outcome", "violations == 0", 1,
                     [StopCondition("violations", above=0.0)], dict(ALL_PRECHECKS), [(0, point)], [0])
    w = CrashPointWorld(point)
    return GameDay(exp, w, record).run(), w


# --- V6: Chapter 28 fleet waves
def fleet_wave_experiment(canary=("r5",), waves=(1, 3, 8)) -> dict:
    from . import stateful28 as S

    class CountingFleet(S.Fleet):
        def __init__(self, *a, **k):
            super().__init__(*a, **k); self.applied = []

        def apply(self, d, confirmed_timer=None):
            self.applied.append(d)
            return super().apply(d, confirmed_timer)

    f = CountingFleet()
    out = S.rollout(f, waves=waves, canary=canary)
    return dict(halted_in_wave=out["halted_in_wave"], bad=out["bad"], touched_before_halt=len(f.applied),
                left_changed=len(out["changed_after"]), left_changed_devices=out["changed_after"],
                unrevertable=sorted(d for d in out["changed_after"] if d in f.mgmt_cut))


def to_jsonable(x):
    return json.loads(json.dumps(x, default=lambda o: asdict(o) if hasattr(o, "__dataclass_fields__") else str(o)))
