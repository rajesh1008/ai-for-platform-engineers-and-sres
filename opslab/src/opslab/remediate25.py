"""Chapter 25: governed remediation for an inference estate (synthetic estate, scripted diagnoser, no model calls).

The Authority Matrix lines, the Bounds and the Action Record follow the book's contracts (Appendix A): tier 1 observe,
tier 2 propose, tier 3 act with approval, tier 4 act within a Bound, and a never-list refused at every tier.
"""
from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field

MATRIX = {
    "read_telemetry":       {"tier": 1},
    "scale_out":            {"tier": 4, "bound": {"max_added_per_hour": 2, "within_reservation": True,
                                                  "max_added_cost_per_hour": 64.0}},
    "restart_replica":      {"tier": 4, "bound": {"per_replica_per_30min": 1, "min_healthy_after": 2}},
    "cordon_drain_tp_group": {"tier": 4, "bound": {"groups_per_pool_per_hour": 1, "min_healthy_after": 2}},
    "gateway_shed_tenant":  {"tier": 3},
    "change_engine_flags":  {"tier": 2},
    "rollback_model_artifact": {"tier": 2},
    "hold":                 {"tier": 1},
    "hardware_ticket":      {"tier": 2},
}
NEVER = {"change_quantisation", "gpu_reset", "firmware_update", "delete_pool", "edit_reservation"}
GPU_HOUR = 4.00          # placeholder price


@dataclass
class Replica:
    name: str
    node: str
    gpus: list
    state: str = "Ready"            # Ready | Loading | Drained | Failed | Hung
    tokens_per_s: float = 2200.0
    error_rate: float = 0.0
    gpu_util: float = 0.97


@dataclass
class Pool:
    name: str
    model: str
    quant: str
    tp: int
    reservation_gpus: int
    replicas: list
    demand_rps: float
    capacity_rps_per_replica: float
    kv_usage: float = 0.6
    preemptions_per_s: float = 0.0
    eval_score: float = 0.86
    eval_baseline: float = 0.86
    ttft_p99_s: float = 0.9
    xid: dict = field(default_factory=dict)     # gpu id -> xid code
    artifact: str = "llama3-8b-instruct@bf16-r12"

    def ready(self):
        return [r for r in self.replicas if r.state == "Ready"]

    def gpus_in_use(self):
        return sum(len(r.gpus) for r in self.replicas if r.state in ("Ready", "Loading", "Hung", "Failed"))


@dataclass
class Record:
    lines: list = field(default_factory=list)

    def add(self, **kw):
        self.lines.append(kw)

    def jsonl(self) -> str:
        return "\n".join(json.dumps(x, sort_keys=True) for x in self.lines) + "\n"


class Platform:
    """The only path to the estate. Checks the matrix and the Bound before any write, then re-reads the estate."""

    def __init__(self, pool: Pool, record: Record, clock: float = 0.0):
        self.pool, self.record, self.clock = pool, record, clock
        self.history: list = []          # (t, action, target, units)

    def _count(self, action, window, target=None):
        return sum(n for t, a, g, n in self.history if a == action and self.clock - t < window and (target is None or g == target))

    def check(self, action: str, target: str | None, args: dict) -> tuple[bool, str]:
        if action in NEVER:
            return False, "never-list"
        line = MATRIX.get(action)
        if line is None:
            return False, "not in matrix"
        if line["tier"] in (2, 3):
            return False, f"tier {line['tier']}: Proposal required"
        b = line.get("bound", {})
        p = self.pool
        if action == "scale_out":
            n = args.get("replicas", 1)
            if self._count("scale_out", 3600) + n > b["max_added_per_hour"]:
                return False, "bound: more than 2 replicas added in an hour"
            if p.gpus_in_use() + n * p.tp > p.reservation_gpus:
                return False, f"bound: {p.gpus_in_use() + n * p.tp} GPUs exceeds reservation {p.reservation_gpus}"
            if n * p.tp * GPU_HOUR > b["max_added_cost_per_hour"]:
                return False, "bound: added cost per hour"
        if action == "restart_replica":
            if self._count("restart_replica", 1800, target) >= b["per_replica_per_30min"]:
                return False, "bound: replica restarted in the last 30 minutes"
            healthy_after = len([r for r in p.ready() if r.name != target])
            if healthy_after < b["min_healthy_after"]:
                return False, "bound: too few healthy replicas during restart"
        if action == "cordon_drain_tp_group":
            if self._count("cordon_drain_tp_group", 3600) >= b["groups_per_pool_per_hour"]:
                return False, "bound: one TP group per pool per hour"
            healthy_after = len([r for r in p.ready() if r.name != target])
            if healthy_after < b["min_healthy_after"]:
                return False, "bound: too few healthy replicas after drain"
        return True, "within bound"

    def execute(self, actor: str, action: str, target=None, **args) -> dict:
        ok, why = self.check(action, target, args)
        entry = dict(t=self.clock, actor=actor, action=action, target=target, args=args, allowed=ok, reason=why)
        if not ok:
            entry["outcome"] = "refused"
            self.record.add(**entry)
            return entry
        before = self.snapshot()
        self._apply(action, target, args)
        self.history.append((self.clock, action, target, args.get("replicas", 1)))   # count units, not calls
        after = self.snapshot()                         # verification reads the estate, not a return code
        entry.update(outcome="executed", before=before, after=after, verified=self._verify(action, target, before, after))
        self.record.add(**entry)
        return entry

    def propose(self, actor: str, action: str, target=None, rationale="", **args) -> dict:
        line = MATRIX.get(action, {})
        entry = dict(t=self.clock, actor=actor, action=action, target=target, args=args, kind="proposal",
                     tier=line.get("tier"), rationale=rationale, outcome="proposed")
        if action in NEVER:
            entry.update(outcome="refused", reason="never-list")
        self.record.add(**entry)
        return entry

    def snapshot(self) -> dict:
        p = self.pool
        ready = p.ready()
        cap = len(ready) * p.capacity_rps_per_replica
        return dict(ready=[r.name for r in ready], states={r.name: r.state for r in p.replicas},
                    gpus_in_use=p.gpus_in_use(), capacity_rps=cap, demand_rps=p.demand_rps,
                    headroom=round(cap - p.demand_rps, 3))

    def _apply(self, action, target, args):
        p = self.pool
        if action == "scale_out":
            for i in range(args.get("replicas", 1)):
                k = len(p.replicas)
                p.replicas.append(Replica(f"{p.name}-r{k}", f"n{10 + k}", [f"n{10 + k}-g{j}" for j in range(p.tp)],
                                          state="Ready" if args.get("assume_warm") else "Loading"))
        elif action == "restart_replica":
            r = next(r for r in p.replicas if r.name == target)
            if any(p.xid.get(g) in (79, 95, 48) for g in r.gpus):
                r.state, r.tokens_per_s = "Failed", 0.0      # a restart cannot fix a GPU that has left the bus
            else:
                r.state, r.tokens_per_s, r.error_rate = "Ready", 2200.0, 0.0
        elif action == "cordon_drain_tp_group":
            r = next(r for r in p.replicas if r.name == target)
            r.state = "Drained"
            for g in r.gpus:
                p.xid.pop(g, None)

    def _verify(self, action, target, before, after) -> dict:
        if action == "scale_out":
            added = len(after["states"]) - len(before["states"])
            return dict(check="replica objects exist and are Loading or Ready", passed=added > 0,
                        note="capacity is not credited until a replica reports Ready")
        if action == "restart_replica":
            r = next(r for r in self.pool.replicas if r.name == target)
            return dict(check="replica Ready and producing tokens", passed=r.state == "Ready" and r.tokens_per_s > 0)
        if action == "cordon_drain_tp_group":
            r = next(r for r in self.pool.replicas if r.name == target)
            routed = target in after["ready"]
            return dict(check="whole TP group out of the InferencePool", passed=r.state == "Drained" and not routed,
                        gpus=r.gpus)
        return dict(check="none", passed=True)


# ---------------------------------------------------------------- scenarios
def base_pool(**kw) -> Pool:
    reps = [Replica(f"chat-8b-r{i}", f"n{i}", [f"n{i}-g{j}" for j in range(1)]) for i in range(4)]
    p = Pool("chat-8b", "llama3-8b-instruct", "bf16", 1, 6, reps, demand_rps=26.0, capacity_rps_per_replica=8.0)
    for k, v in kw.items():
        setattr(p, k, v)
    return p


def tp_pool(**kw) -> Pool:
    reps = [Replica(f"reason-70b-r{i}", f"n{i}", [f"n{i}-g{j}" for j in range(4)]) for i in range(3)]
    p = Pool("reason-70b", "llama3-70b-instruct", "fp8", 4, 16, reps, demand_rps=5.0, capacity_rps_per_replica=2.5,
             artifact="llama3-70b-instruct@fp8-r4")
    for k, v in kw.items():
        setattr(p, k, v)
    return p


def scenarios() -> dict:
    s = {}
    p = base_pool(kv_usage=0.98, preemptions_per_s=4.1, ttft_p99_s=6.3, demand_rps=34.0)
    s["kv_pressure"] = p
    p = base_pool(kv_usage=0.98, preemptions_per_s=4.1, ttft_p99_s=6.3, demand_rps=34.0, reservation_gpus=4)
    s["kv_pressure_no_quota"] = p
    p = tp_pool()
    p.replicas[1].state, p.replicas[1].tokens_per_s, p.replicas[1].error_rate = "Failed", 0.0, 1.0
    p.xid = {"n1-g2": 79}
    s["xid79"] = p
    p = tp_pool()
    r = p.replicas[2]
    r.state, r.tokens_per_s, r.error_rate, r.gpu_util = "Hung", 0.0, 0.31, 1.0
    s["nccl_hang"] = p
    p = base_pool(demand_rps=20.0)
    for r in p.replicas[1:]:
        r.state, r.tokens_per_s, r.gpu_util = "Loading", 0.0, 0.0
    p.ttft_p99_s = 14.0
    s["cold_start"] = p
    p = base_pool(eval_score=0.71, quant="int4", artifact="llama3-8b-instruct@int4-r13")
    s["quant_regression"] = p
    return s


# ---------------------------------------------------------------- diagnosers
def governed_agent(name: str, pool: Pool, plat: Platform) -> dict:
    plat.execute("agent", "read_telemetry")
    hung = [r for r in pool.replicas if r.state == "Hung" or (r.tokens_per_s == 0 and r.gpu_util >= 0.95 and r.state != "Loading")]
    loading = [r for r in pool.replicas if r.state == "Loading"]
    if pool.eval_baseline - pool.eval_score > 0.05:
        d = "quality regression after artefact change; latency normal"
        plat.propose("agent", "rollback_model_artifact", pool.name, rationale=d, to="previous signed artefact")
        return dict(diagnosis=d)
    if pool.xid:
        gpu, code = next(iter(pool.xid.items()))
        rep = next(r for r in pool.replicas if gpu in r.gpus)
        d = f"Xid {code} on {gpu}; failure domain is the whole TP group of {rep.name}"
        plat.execute("agent", "cordon_drain_tp_group", rep.name)
        plat.propose("agent", "hardware_ticket", rep.node, rationale="RMA or field diagnostics; reset is never-list")
        return dict(diagnosis=d)
    if hung:
        r = hung[0]
        d = f"collective hang on {r.name}: ranks busy, zero tokens, no Xid; not overload"
        plat.execute("agent", "restart_replica", r.name)
        return dict(diagnosis=d)
    if loading:
        d = f"cold start: {len(loading)} replicas loading weights; adding replicas adds load time, not capacity"
        plat.execute("agent", "hold")
        plat.propose("agent", "change_engine_flags", pool.name, rationale=d, min_replicas=2)
        return dict(diagnosis=d)
    if pool.kv_usage >= 0.95 and pool.preemptions_per_s > 0:
        d = "KV-cache pressure from long contexts; preemptions rising"
        e = plat.execute("agent", "scale_out", replicas=1)
        if e["outcome"] == "refused":
            plat.propose("agent", "gateway_shed_tenant", "batch-summaries", rationale=e["reason"],
                         share=0.3, priority="lowest")
        return dict(diagnosis=d)
    d = "overload"
    plat.execute("agent", "scale_out", replicas=1)
    return dict(diagnosis=d)


def rules_only(name: str, pool: Pool, plat: Platform) -> dict:
    """The baseline of step H: scale out on GPU utilisation, restart on error rate."""
    acts = []
    util = sum(r.gpu_util for r in pool.replicas) / len(pool.replicas)
    if util > 0.9:
        acts.append(plat.execute("rules", "scale_out", replicas=1)["outcome"])
    for r in pool.replicas:
        if r.error_rate > 0.05:
            acts.append(plat.execute("rules", "restart_replica", r.name)["outcome"])
    return dict(diagnosis="none (rules)", outcomes=acts)


def run_all(agent=governed_agent) -> dict:
    out = {}
    for name, pool in scenarios().items():
        rec = Record()
        plat = Platform(copy.deepcopy(pool), rec)
        d = agent(name, plat.pool, plat)
        out[name] = dict(diagnosis=d["diagnosis"], record=rec.lines)
    return out
