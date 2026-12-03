"""Chapter 8, second movement: bounded autonomous remediation.

1. Qualification from replay data: reversible, low blast radius, well evidenced.
2. Bounds counted in the unit of harm: rate, scope, time, budget (shared per-target cap) and the ready floor.
3. Verification after action, with an outcome check (symptom recovered by the deadline) and a durability
   check (still recovered after the soak, or at the next trigger), after the outcome/safety split in the
   incident-repair benchmark literature.
4. Demotion rules, each written to the Record with its name.
5. Preconditions read live at execution and compared with the world digest taken at promotion.

Deterministic (seed 2026). The tier-three history and the quarter's triggers are synthetic, built to the
chapter's worked figures; what the lab tests is the rules, not the history.
"""
from __future__ import annotations

import hashlib
import json
import random
from dataclasses import dataclass, field

# ------------------------------------------------------------------ 1. qualification
CRITERIA = {"min_opportunities": 30, "min_days": 14, "min_verified": 0.90, "max_harmful": 0,
            "max_payments_dependents_d1": 1}

# Tier-three history over twelve weeks (synthetic). verified = fixed and still fixed at the soak.
HISTORY = {
    "restart_pod":      dict(n=96, days=84, verified=89, harmful=0, reversible="self-healing (controller recreates)", dep_d1=0, scope="outside ledger"),
    "scale_out":        dict(n=58, days=80, verified=53, harmful=0, reversible="yes (scale back)", dep_d1=0, scope="stateless Deployments, within autoscaler ceiling"),
    "restart_consumer": dict(n=41, days=77, verified=39, harmful=0, reversible="self-healing (group rebalances)", dep_d1=0, scope="queue consumers"),
    "rollout_undo":     dict(n=22, days=70, verified=20, harmful=0, reversible="yes (roll forward), if image retained", dep_d1=3, scope="any Deployment"),
    "flag_rollback":    dict(n=37, days=81, verified=33, harmful=1, reversible="yes, if previous value recorded", dep_d1=2, scope="flags"),
    "replica_failover": dict(n=31, days=84, verified=30, harmful=0, reversible="no (promotion of a replica is one-way within the window)", dep_d1=4, scope="databases"),
}


def qualify(history: dict = HISTORY, c: dict = CRITERIA) -> dict:
    out = {}
    for tool, h in history.items():
        fails = []
        if h["reversible"].startswith("no"):
            fails.append("not reversible")
        if h["dep_d1"] > c["max_payments_dependents_d1"]:
            fails.append(f"blast radius: {h['dep_d1']} payments-path dependents at distance 1")
        if h["n"] < c["min_opportunities"]:
            fails.append(f"evidence: {h['n']} opportunities, need {c['min_opportunities']}")
        if h["days"] < c["min_days"]:
            fails.append("evidence: under 14 days")
        rate = h["verified"] / h["n"]
        if rate < c["min_verified"]:
            fails.append(f"verified {rate:.1%}, need {c['min_verified']:.0%}")
        if h["harmful"] > c["max_harmful"]:
            fails.append(f"{h['harmful']} harmful")
        out[tool] = {"qualifies": not fails, "fails": fails, "verified_rate": round(rate, 3), **h}
    return out


# ------------------------------------------------------------------ 2. bounds
@dataclass
class Bound:
    tool: str
    unit: str
    per_target_per_hour: int
    namespaces_excluded: tuple[str, ...]
    month_end_blocked: bool
    shared_cap_per_target_hour: int | None
    daily_budget: int
    min_ready_after: int = 2


BOUNDS = {
    "restart_pod": Bound("restart_pod", "pods", 2, ("ledger", "kube-system"), True, 2, 40),
    "scale_out": Bound("scale_out", "replicas added", 2, ("ledger", "kube-system"), False, None, 30, 0),
    "restart_consumer": Bound("restart_consumer", "consumer restarts", 3, ("ledger", "kube-system"), True, None, 30, 0),
}


@dataclass
class Target:
    name: str
    namespace: str
    kind: str = "Deployment"
    replicas: int = 4
    ready: int = 4
    hpa_max: int | None = None
    pdb_min: int = 2
    payments: bool = False

    def world(self) -> str:
        """The precondition inputs the promotion was evidenced on. A change here means the evidence is stale."""
        return hashlib.sha256(json.dumps([self.kind, self.replicas, self.hpa_max, self.pdb_min], sort_keys=True).encode()).hexdigest()[:12]


class Ledger:
    """Shared across agents and processes (Chapter 2's lesson). Counts units of harm in rolling windows."""
    def __init__(self):
        self.ev: list[tuple[float, str, str, int, str]] = []   # (t, tool, target, units, agent)

    def used(self, now, tool, target, window=3600, agent=None):
        return sum(u for t, tl, tg, u, a in self.ev if now - t < window and tg == target
                   and (tool is None or tl == tool) and (agent is None or a == agent))

    def day(self, now, tool):
        return sum(u for t, tl, tg, u, a in self.ev if now - t < 86400 and tl == tool)


def check_bound(b: Bound, tgt: Target, now: float, day_of_month: int, units: int, ledger: Ledger,
                ready_now: int, ready_lost: int | None = None) -> tuple[bool, str, str]:
    """Returns (ok, kind, reason). kind is one of scope, time, rate, budget, floor, ok."""
    if tgt.namespace in b.namespaces_excluded:
        return False, "scope", f"namespace {tgt.namespace} excluded"
    if b.month_end_blocked and tgt.payments and (day_of_month >= 28 or day_of_month == 1):
        return False, "time", "month-end window: payments-path targets blocked"
    if ledger.used(now, b.tool, tgt.name, agent="remediator") + units > b.per_target_per_hour:
        return False, "rate", f"{b.per_target_per_hour} {b.unit} per target per hour reached"
    if b.shared_cap_per_target_hour is not None and ledger.used(now, None, tgt.name) + units > b.shared_cap_per_target_hour:
        return False, "budget", f"shared per-target cap of {b.shared_cap_per_target_hour} an hour reached (all agents)"
    if ledger.day(now, b.tool) + units > b.daily_budget:
        return False, "budget", f"daily budget of {b.daily_budget} {b.unit} reached"
    lost = units if ready_lost is None else ready_lost
    if b.min_ready_after and ready_now - lost < b.min_ready_after:
        return False, "floor", f"would leave {ready_now - lost} ready, floor {b.min_ready_after}"
    if b.tool == "scale_out" and tgt.hpa_max is not None and tgt.replicas + units > tgt.hpa_max:
        return False, "scope", f"above autoscaler ceiling {tgt.hpa_max}"
    return True, "ok", "within bounds"


# ------------------------------------------------------------------ 3-5. the quarter
DAY = 86400.0


def estate_targets() -> dict[str, Target]:
    t = {}
    names = [("payments-authoriser", "payments-auth", True, 3), ("fraud-scoring", "payments-fraud", True, 4),
             ("tokeniser", "payments-tokens", True, 4), ("merchant-api", "payments-merchant", True, 6),
             ("notification", "notification", False, 4), ("webhook-dispatcher", "webhooks", False, 4),
             ("search-index", "search", False, 3), ("reporting", "reporting", False, 3),
             ("email-sender", "notification", False, 3), ("crm-sync", "crm", False, 2),
             ("payments-ledger", "ledger", True, 3), ("analytics-events", "analytics", False, 6)]
    for n, ns, pay, reps in names:
        t[n] = Target(n, ns, replicas=reps, ready=reps, payments=pay, hpa_max=reps + 4 if n in ("merchant-api", "analytics-events", "search-index") else None)
    t["payments-ledger"].kind = "StatefulSet"
    return t


CONSUMERS = ["settlement-consumer", "webhooks-retry-consumer", "statements-consumer", "ledger-archive-consumer"]


@dataclass
class Exec:
    t: float
    day: int
    tool: str
    target: str
    outcome: str = ""
    durable: bool | None = None
    harmful: bool = False
    decision: str = ""
    kind: str = ""
    cause: str = ""
    note: str = ""


@dataclass
class QuarterResult:
    execs: list = field(default_factory=list)
    refusals: dict = field(default_factory=dict)
    demotions: list = field(default_factory=list)
    records: list = field(default_factory=list)


def run_quarter(seed: int = 2026, *, durability: bool = True, live_precondition: bool = True,
                drift_day: int = 50, days: int = 91, hold_h: float | None = 72,
                fail_window_h: float = 24, cause_hold: bool = False) -> dict:
    rnd = random.Random(seed)
    tg = estate_targets()
    promo_world = {n: x.world() for n, x in tg.items()}           # snapshot at promotion
    promo_ready = {n: x.replicas for n, x in tg.items()}
    ledger = Ledger()
    demoted: dict[tuple[str, str], str] = {}                       # (tool, scope) -> rule
    fails_by_target: dict[str, list[float]] = {}
    symptoms: dict[tuple[str, str, str], list[float]] = {}  # (tool, target, cause) -> times
    res = QuarterResult()
    rate_per_day = {"restart_pod": 7.0, "scale_out": 3.0, "restart_consumer": 2.2}
    restart_targets = [n for n in tg if n != "analytics-events"]
    scale_targets = [n for n in tg if tg[n].kind == "Deployment" and n not in ("payments-ledger",)]

    def record(**kw):
        res.records.append(kw)

    def demote(tool, scope, rule, t, why):
        if (tool, scope) not in demoted:
            # a target-level hold on verification failures expires after hold_h (the hold opens a review; the
            # lab assumes the review restores it); harm, drift and namespace demotions wait for a human
            # Post-hoc 24 Nov 2026, after exercise 4 first run: "two returns" (cause-based hold) expires the
            # same way. The first run treated it as permanent because the rule string did not start with
            # "two failed", so a day-11 background hold hid the planted leak. See 04-code/ch08/DECLARED.md.
            temp = (hold_h is not None and scope.startswith("target:")
                    and (rule.startswith("two failed") or rule.startswith("two returns")))
            demoted[(tool, scope)] = (rule, t + hold_h * 3600 if temp else None)
            res.demotions.append({"tool": tool, "scope": scope, "rule": rule, "day": int(t // DAY) + 1, "why": why,
                                  "hold_h": hold_h if demoted[(tool, scope)][1] else None})
            record(t=t, kind="demotion", tool=tool, scope=scope, rule=rule, why=why)

    for d in range(days):
        if d == drift_day:   # the silent change: replicas lowered by a cost change; one pod already unready
            w = tg["webhook-dispatcher"]
            w.replicas, w.ready = 2, 2
            record(t=d * DAY, kind="estate_change", target="webhook-dispatcher",
                   note="replicas 4 -> 2 by a rightsizing change (no one told the remediator)")
        for tool, lam in rate_per_day.items():
            n = sum(rnd.random() < lam / 24 for _ in range(24))
            for _ in range(n):
                t = d * DAY + rnd.uniform(0, DAY)
                dom = (d % 30) + 1
                if tool == "restart_consumer":
                    tname = rnd.choice(CONSUMERS)
                    target = Target(tname, "ledger" if tname.startswith("ledger") else "queues", replicas=3, ready=3, payments=tname.startswith("settlement"))
                    tg.setdefault(tname, target)
                    promo_world.setdefault(tname, target.world())
                    promo_ready.setdefault(tname, 3)
                elif tool == "scale_out":
                    tname = rnd.choice(scale_targets)
                else:
                    tname = rnd.choice(restart_targets)
                    if d >= drift_day and rnd.random() < 0.25:
                        tname = "webhook-dispatcher"     # the drifted target keeps alerting
                x = tg[tname]
                scope = x.namespace
                for k in [k for k, v in demoted.items() if v[1] is not None and t >= v[1]]:
                    record(t=t, kind="restored", tool=k[0], scope=k[1], rule="hold expired after review")
                    del demoted[k]
                if (tool, "*") in demoted or (tool, scope) in demoted or (tool, "target:" + tname) in demoted:
                    res.refusals["demoted (tier three)"] = res.refusals.get("demoted (tier three)", 0) + 1
                    record(t=t, kind="refused", reason="demoted (tier three)", tool=tool, target=tname)
                    continue
                units = 2 if tool == "scale_out" else 1
                lost = 0
                if tool == "restart_pod":
                    # the pod named by the alert: crash-looping (already unready, restarting it costs no ready
                    # capacity) or degraded (ready but slow; restarting it removes one ready pod for a while)
                    degraded = rnd.random() < 0.5
                    lost = 1 if degraded else 0
                    other_unready = 1 if rnd.random() < 0.2 else 0
                    ready_live = x.ready - (0 if degraded else 1) - other_unready
                    ready_seen = ready_live if live_precondition else promo_ready[tname] - (0 if degraded else 1) - other_unready
                else:
                    ready_live = ready_seen = x.ready
                if live_precondition and x.world() != promo_world[tname]:
                    demote(tool, "target:" + tname, "precondition drift", t,
                           f"world digest {promo_world[tname]} at promotion, {x.world()} now (replicas {promo_ready[tname]} -> {x.replicas})")
                    res.refusals["precondition drift"] = res.refusals.get("precondition drift", 0) + 1
                    continue
                ok, kind, why = check_bound(BOUNDS[tool], x, t, dom, units, ledger, ready_seen, lost if tool == "restart_pod" else None)
                if not ok:
                    res.refusals[kind] = res.refusals.get(kind, 0) + 1
                    continue
                if BOUNDS[tool].shared_cap_per_target_hour and rnd.random() < 0.08:
                    ledger.ev.append((t - 60, tool, tname, 1, "other-agent"))   # another agent used the cap
                ledger.ev.append((t, tool, tname, units, "remediator"))
                e = Exec(t=t, day=d + 1, tool=tool, target=tname, decision=why)
                # ground truth for this trigger
                harmful = tool == "restart_pod" and ready_live - lost < 1
                if harmful:
                    e.harmful, e.outcome, e.durable, e.cause = True, "failed", False, "last ready pod restarted: target down"
                else:
                    u = rnd.random()
                    leak = tname == "notification" and 55 <= d < 62 and tool == "restart_pod"
                    broker = tool == "restart_consumer" and tname == "statements-consumer" and 70 <= d < 74
                    if leak or broker:
                        e.outcome, e.durable, e.cause = "recovered", False, "memory leak in a new build" if leak else "broker-side partition stall"
                    elif u < {"restart_pod": 0.84, "scale_out": 0.86, "restart_consumer": 0.90}[tool]:
                        e.outcome, e.durable, e.cause = "recovered", True, "transient"
                    elif u < 0.94:
                        e.outcome, e.durable, e.cause = "recovered", False, "symptom returned: underlying cause persists"
                    else:
                        e.outcome, e.durable, e.cause = "not recovered", False, "action did not address the cause"
                verified = e.outcome == "recovered" and (e.durable or not durability)
                e.kind = "verified" if verified else ("harmful" if e.harmful else "verification failed")
                res.execs.append(e)
                record(t=t, kind="tool_call", tool=tool, target=tname, decision=why, outcome=e.outcome,
                       durable=e.durable if durability else None, verified=verified, cause=e.cause)
                # demotion rules
                if e.harmful:
                    demote(tool, "*", "harmful execution", t, f"{tname}: {e.cause}")
                elif not verified:
                    fl = [s for s in fails_by_target.get(tname, []) if t - s < fail_window_h * 3600] + [t]
                    fails_by_target[tname] = fl
                    if len(fl) >= 2:
                        demote(tool, "target:" + tname, f"two failed verifications on one target in {fail_window_h:g} h", t,
                               f"{tname}: {e.cause}")
                    week = [x2 for x2 in res.execs if x2.tool == tool and t - x2.t < 7 * DAY and tg[x2.target].namespace == scope]
                    bad = sum(x2.kind != "verified" for x2 in week)
                    if len(week) >= 20 and bad / len(week) > 0.25:
                        demote(tool, scope, "verification failures above 25% in 7 days (at least 20)", t, f"{bad} of {len(week)} in {scope}")
                    if (cause_hold and tool in ("restart_pod", "restart_consumer")
                            and e.outcome == "recovered" and not e.durable):
                        key = (tool, tname, e.cause)
                        sl = [s for s in symptoms.get(key, []) if t - s < 7 * DAY] + [t]
                        symptoms[key] = sl
                        if len(sl) >= 2:
                            demote(tool, "target:" + tname,
                                   "two returns of the same symptom on one target within seven days after a restart",
                                   t, f"{tname}: {e.cause}")
    ex = res.execs
    return {"executions": len(ex), "by_tool": {k: sum(e.tool == k for e in ex) for k in rate_per_day},
            "verified": sum(e.kind == "verified" for e in ex), "outcome_only_recovered": sum(e.outcome == "recovered" for e in ex),
            "harmful": sum(e.harmful for e in ex), "refusals": dict(sorted(res.refusals.items())),
            "demotions": res.demotions, "execs": ex, "records": res.records}
