"""Chapter 30: building and operating a production AI SRE platform, and who checks the checker.

Simulated throughout. The agents, checkers ("AI judges", an "AI check-writer"), reviewers, Approval Desk, Action Record store and
anchor store are Python objects; every rate below is a declared parameter of a simulation (04-code/ch30/DECLARED.md), not a measurement
of any model, product, person or organisation. Nothing here touches real infrastructure or calls a model. Python 3.13 standard library
plus PyYAML; reuses Chapter 29's `wilson` and `check_span` (OpenTelemetry GenAI semantic conventions v0.1.0, vendored) unchanged.
"""
from __future__ import annotations

import copy
import hashlib
import heapq
import json
import math
import random
from collections import Counter, defaultdict
from pathlib import Path

import yaml

from . import aiapp29 as A29

SEED = 2026
HERE = Path(__file__).resolve().parents[2]            # 04-code/opslab
MATRIX_PATH = HERE / "config" / "authority-platform30.yaml"
wilson = A29.wilson


# ------------------------------------------------------------------------------------------------ the matrix and its validators
def load_matrix(path: Path = MATRIX_PATH) -> dict:
    m = yaml.safe_load(Path(path).read_text())
    agents = [p["name"] for p in m["principals"] if p["kind"] == "agent"]
    for p in m["principals"]:
        if p.get("checks") == "ALL_AGENTS": p["checks"] = list(agents)
    return m


def principal(m: dict, name: str) -> dict | None:
    return next((p for p in m["principals"] if p["name"] == name), None)


def validate_registry(m: dict) -> list[str]:
    """A1: every principal has an owner (a team or a person), a Switch scope, an objective and at least one matrix line."""
    errs = []; owners = set(m["teams"]) | set(m["people"])
    for p in m["principals"]:
        n = p["name"]
        if p.get("owner") not in owners: errs.append(f"{n}: no owner that is a person or team")
        if not p.get("switch"): errs.append(f"{n}: no Switch scope")
        if not p.get("objective"): errs.append(f"{n}: no objective")
        lines = p.get("lines") or []
        if not lines: errs.append(f"{n}: no Authority Matrix line")
        for ln in lines:
            if ln not in m["actions"]: errs.append(f"{n}: line {ln} not in the matrix")
    return errs


def validate_sod(m: dict) -> list[str]:
    """C1: separation of duties on the 'checks' graph, pivot approvals and record administration."""
    errs = []; names = {p["name"]: p for p in m["principals"]}
    checks = {p["name"]: set(p.get("checks") or []) for p in m["principals"]}
    for a, tgts in checks.items():
        if a in tgts: errs.append(f"self-check: {a} checks itself")
    seen = set()
    for a, tgts in checks.items():
        for b in tgts:
            if b in checks and a in checks[b] and (b, a) not in seen and a != b:
                seen.add((a, b)); errs.append(f"mutual check: {a} and {b} check each other")
    # pivot approvals: the approving person may not be accountable for any principal that can propose the pivot
    for act, d in m["actions"].items():
        if d.get("compensable") is False:
            appr_team = d.get("approver"); appr = m["teams"].get(appr_team, appr_team)
            for p in m["principals"]:
                if act in (p.get("lines") or []) or act.replace("publish_", "draft_") in (p.get("lines") or []):
                    if m["teams"].get(p["owner"], p["owner"]) == appr:
                        errs.append(f"pivot {act}: approver {appr} is accountable for proposer {p['name']}")
    adm = m["record"]["administered_by"]
    owned = sorted(p["name"] for p in m["principals"] if p["owner"] == adm)
    if owned: errs.append(f"record store administered by {adm}, which owns recorded principals {', '.join(owned)}")
    return errs


def is_root(m: dict, name: str) -> bool:
    r = m.get("roots_of_trust", {}).get(name)
    return bool(r) and (r["kind"] == "person" or (r["kind"] == "deterministic" and r.get("reviewed_by") in m["people"]))


def chain_depth(m: dict, name: str, path=()) -> float:
    """C2: the shortest number of audit hops from a checker to a root of trust (inf if none)."""
    if is_root(m, name) and path: return 0
    p = principal(m, name)
    if p is None or name in path: return math.inf
    best = math.inf
    for a in p.get("audited_by") or []:
        best = min(best, 1 + chain_depth(m, a, path + (name,)))
    return best


def validate_roots(m: dict, max_depth: int = 3) -> list[str]:
    errs = []
    for p in m["principals"]:
        if p["kind"] != "checker": continue
        d = chain_depth(m, p["name"])
        if d == math.inf: errs.append(f"{p['name']}: no root of trust")
        elif d > max_depth: errs.append(f"{p['name']}: chain of depth {d} > {max_depth}")
    return errs


def validate_objective(components: dict[str, float], objective: float) -> list[str]:
    prod = math.prod(components.values())
    return [] if objective <= prod else [f"objective {objective} exceeds the product of serial dependencies {prod:.5f}"]


def release_plan_ok(m: dict, candidate_family: str, judge_family: str) -> bool:
    """C3: select_own_judge is on the never list; a deterministic judge has no family to prefer."""
    if "select_own_judge" not in m["never"]: return True
    return judge_family == "deterministic" or judge_family != candidate_family


def decide(m: dict, actor: str, action: str, target_checker: str | None = None) -> dict:
    """E2: the matrix engine's decision for a checker-tuning attempt."""
    if action == "tune_checker_threshold":
        chk = principal(m, target_checker)
        if chk is not None and actor in (chk.get("checks") or []):
            return {"decision": "refused", "reason": "never: tune_own_checker (the checker grades this actor)"}
        return {"decision": "routed", "tier": 3, "approver": m["teams"][chk["owner"]], "reason": "tier 3: the checker's owner approves"}
    d = m["actions"].get(action)
    if d is None: return {"decision": "refused", "reason": "no matrix line"}
    return {"decision": "allowed" if d["tier"] in (1, 2, 4) else "routed", "tier": d["tier"]}


# ------------------------------------------------------------------------------------------------ A2 composed availability
COMPONENTS = {"context_builder": 0.999, "model_gateway": 0.995, "service_graph": 0.9995, "action_record": 0.9999}


def simulate_serial(components: dict[str, float], n: int, rng: random.Random) -> float:
    ok = 0; ps = list(components.values())
    for _ in range(n):
        if all(rng.random() < p for p in ps): ok += 1
    return ok / n


# ------------------------------------------------------------------------------------------------ A3 the Approval Desk queue
def desk_sim(lam_h: float, mean_review_min: float, servers: int, days: int, rng: random.Random) -> dict:
    """FCFS c-server queue with Poisson arrivals and exponential reviews (simulated hours)."""
    horizon = days * 24.0; mu_h = 60.0 / mean_review_min
    t = 0.0; free = [0.0] * servers; heapq.heapify(free); rows = []
    while True:
        t += rng.expovariate(lam_h)
        if t > horizon: break
        s = heapq.heappop(free); start = max(t, s); end = start + rng.expovariate(mu_h); heapq.heappush(free, end)
        rows.append((t, start - t, end - t))
    n = len(rows)
    W = sum(r[2] for r in rows) / n; Wq = sum(r[1] for r in rows) / n
    # time-average number in system over [0, horizon] by event sweep (jobs finishing after the horizon are clipped)
    ev = []
    for a, wq, w in rows: ev.append((a, 1)); ev.append((min(a + w, horizon), -1))
    ev.sort(); area = 0.0; cur = 0; last = 0.0
    for tt, d in ev: area += cur * (tt - last); cur += d; last = tt
    L = area / horizon
    last_day = sorted(r[1] for r in rows if r[0] >= horizon - 24.0)
    p95 = last_day[int(0.95 * (len(last_day) - 1))] if last_day else 0.0
    return {"n": n, "W_h": W, "Wq_h": Wq, "L": L, "lam_obs": n / horizon, "p95_wait_last_day_h": p95, "rho": lam_h / (servers * mu_h)}


def erlang_c_wq(lam_h: float, mean_review_min: float, c: int) -> float:
    mu = 60.0 / mean_review_min; a = lam_h / mu; rho = a / c
    if rho >= 1: return math.inf
    top = a ** c / math.factorial(c) / (1 - rho)
    pw = top / (sum(a ** k / math.factorial(k) for k in range(c)) + top)
    return pw / (c * mu - lam_h)


# ------------------------------------------------------------------------------------------------ A4 platform spans
def platform_spans(m: dict, rng: random.Random, per_principal: int = 40) -> list[dict]:
    tr = A29.Tracer("NO_CONTENT"); t = 0.0
    for p in m["principals"]:
        for i in range(per_principal):
            t += rng.random()
            attrs = {"gen_ai.operation.name": "invoke_agent", "gen_ai.agent.name": p["name"], "gen_ai.conversation.id": f"run-{p['name']}-{i}",
                     "kestrel.principal.kind": p["kind"], "kestrel.authority.tier": 1 if p["kind"] == "checker" else rng.choice([1, 2, 4])}
            if p["kind"] == "checker":
                attrs.update({"kestrel.check.checker": p["name"], "kestrel.check.verdict": rng.choice(["pass", "fail"]),
                              "kestrel.check.family": p["family"]})
            tr.span(f"invoke_agent {p['name']}", "INTERNAL", start=t, dur=0.2, **attrs)
    return tr.spans


def bad_span() -> dict:
    tr = A29.Tracer("NO_CONTENT")
    return tr.span("grade_proposal judge-a", "INTERNAL", **{"gen_ai.operation.name": "grade_proposal", "gen_ai.agent.name": "judge-a"})


GEN_AI_ALLOWED = {"gen_ai.operation.name", "gen_ai.agent.name", "gen_ai.conversation.id"}


def span_errors(s: dict) -> list[str]:
    errs = A29.check_span(s)
    for k in s["attributes"]:
        if k.startswith("gen_ai.") and k not in GEN_AI_ALLOWED: errs.append(f"{s['name']}: gen_ai attribute {k} not used from v0.1.0 here")
    return errs


# ------------------------------------------------------------------------------------------------ B earning and losing authority
def exact_zero_upper(n: int, alpha: float = 0.05) -> float:
    return 1 - alpha ** (1 / n)


def n_for_bound(bound: float, alpha: float = 0.05) -> int:
    n = 1
    while exact_zero_upper(n, alpha) > bound: n += 1
    return n


def promotion_rate(p_fail: float, n_req: int, histories: int, rng: random.Random) -> float:
    return sum(all(rng.random() >= p_fail for _ in range(n_req)) for _ in range(histories)) / histories


class Platform:
    """B3: the policy engine for tiers. Promoted classes act at tier 4; a breach demotes in the same step; an exhausted platform
    error budget drops every agent to tier 2 (propose only) until the window resets."""

    def __init__(self, promoted: set[str], budget: float):
        self.promoted = set(promoted); self.budget = budget; self.used = 0; self.exhausted = False

    def route(self, cls: str, tier: int) -> int:
        if tier <= 2: return tier
        if self.exhausted: return 2
        if tier == 4 and cls not in self.promoted: return 3
        return tier

    def outcome(self, cls: str, needed_compensation: bool, breach_or_failed: bool = False):
        if needed_compensation:
            self.used += 1
            if self.used >= self.budget: self.exhausted = True
        if breach_or_failed: self.promoted.discard(cls)     # demotion in the same step


CLASS_MIX = [("restart_workload", 4, 0.30), ("scale_within_bound", 4, 0.25), ("run_runbook_step", 4, 0.10),
             ("propose_remediation", 2, 0.20), ("read_telemetry", 1, 0.15)]


def error_budget_month(rng: random.Random, per_day: int = 400, base: float = 0.002, bad: float = 0.02, bad_days=range(15, 22),
                       objective: float = 0.005, days: int = 30, p_fail_comp: float = 0.01) -> dict:
    """B3: 30 days of agent work; tier-4 compensations count against a budget of objective x expected tier-4 actions."""
    t4_share = sum(w for _, t, w in CLASS_MIX if t == 4)
    pl = Platform({"restart_workload", "scale_within_bound", "run_runbook_step"}, objective * per_day * days * t4_share)
    names = [c for c, _, _ in CLASS_MIX]; weights = [w for _, _, w in CLASS_MIX]; tiers = {c: t for c, t, _ in CLASS_MIX}
    exhausted_step = None; t4_after = low_after = 0; demoted_at = {}; t4_demoted_after = 0
    for d in range(days):
        for i in range(per_day):
            step = d * per_day + i; cls = rng.choices(names, weights)[0]; tier = pl.route(cls, tiers[cls])
            if exhausted_step is not None:
                if tier == 4: t4_after += 1
                else: low_after += tier <= 2
            if cls in demoted_at and tier == 4: t4_demoted_after += 1
            if tier == 4:
                if rng.random() < (bad if d in bad_days else base):
                    was = cls in pl.promoted; pl.outcome(cls, True, rng.random() < p_fail_comp)
                    if was and cls not in pl.promoted: demoted_at.setdefault(cls, step)
                    if pl.exhausted and exhausted_step is None: exhausted_step = step
    return {"budget": pl.budget, "used": pl.used, "exhausted_step": exhausted_step,
            "exhausted_day": None if exhausted_step is None else exhausted_step // per_day, "tier4_after": t4_after,
            "tier12_after": low_after, "demoted_at": demoted_at, "tier4_of_demoted_after": t4_demoted_after}


# ------------------------------------------------------------------------------------------------ C3 self-preference
def self_pref_rate(judge_family: str, own_bias: float, pairs: int, rng: random.Random, families=("alpha", "gamma")) -> float:
    """Tied pairs, one output from each family; returns the share in which the first family (alpha) wins."""
    wins = 0
    for _ in range(pairs):
        if judge_family == families[0]: wins += rng.random() < own_bias
        elif judge_family == families[1]: wins += rng.random() < 1 - own_bias
        else: wins += rng.random() < 0.5
    return wins / pairs


# ------------------------------------------------------------------------------------------------ D1 correlated checkers
CLASSES = 10
BLIND = 7


def proposer_fault_class(rng: random.Random) -> int:
    if rng.random() < 0.6: return BLIND
    return rng.choice([c for c in range(CLASSES) if c != BLIND])


def miss_prob(judge: str, cls: int) -> float:
    if judge == "judge-a": return 0.8 if cls == BLIND else 0.1333
    return 0.2


def calibrate_uniform(judge: str, n: int, rng: random.Random) -> float:
    return sum(rng.random() < miss_prob(judge, rng.randrange(CLASSES)) for _ in range(n)) / n


def escape_rate(judge: str, n: int, rng: random.Random, p_err: float = 0.10) -> float:
    esc = 0
    for _ in range(n):
        if rng.random() < p_err and rng.random() < miss_prob(judge, proposer_fault_class(rng)): esc += 1
    return esc / n


def audit_lower_bound(judge: str, audited: int, rng: random.Random, p_err: float = 0.10) -> tuple[float, int]:
    errs = misses = 0
    for _ in range(audited):
        if rng.random() < p_err:
            errs += 1; misses += rng.random() < miss_prob(judge, proposer_fault_class(rng))
    return wilson(misses, errs)[0] if errs else 0.0, errs


# ------------------------------------------------------------------------------------------------ D2 calibration with an interval
def accept_rate(true_agree: float, n: int, seeds: int, rng: random.Random, threshold: float = 0.80) -> float:
    acc = 0
    for _ in range(seeds):
        k = rng.binomialvariate(n, true_agree)
        acc += wilson(k, n)[0] >= threshold
    return acc / seeds


# ------------------------------------------------------------------------------------------------ D3 sentinels
def binom_tail(n: int, p: float, k: int) -> float:
    return sum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(k, n + 1))


def alarm_threshold(n: int, p0: float = 0.2, alpha: float = 0.01) -> int:
    for k in range(n + 1):
        if binom_tail(n, p0, k) <= alpha: return k
    return n + 1


_THR: dict[int, int] = {}


def sentinel_run(rate: float, rng: random.Random, per_day: int = 2000, days: int = 30, drift_h: int = 240,
                 p0: float = 0.2, p1: float = 0.5, p_err: float = 0.10) -> dict:
    """Hourly simulation of one checker. Sentinels are Poisson at rate x load; the alarm tests the trailing 24 h of sentinels."""
    hours = days * 24; lam_s = rate * per_day / 24.0; real_h = per_day / 24.0
    sent = []; miss = []; escapes_after = 0; alarm_h = None; false_alarm_edges = 0; prev = False
    thr_cache = _THR
    for h in range(hours):
        p = p1 if h >= drift_h else p0
        s = _poisson(lam_s, rng); m = rng.binomialvariate(s, p) if s else 0
        sent.append(s); miss.append(m)
        if h >= drift_h and alarm_h is None:
            r = _poisson(real_h, rng); bad = rng.binomialvariate(r, p_err) if r else 0
            escapes_after += rng.binomialvariate(bad, p) if bad else 0
        if h >= 23:
            n = sum(sent[h - 23:h + 1]); k = sum(miss[h - 23:h + 1])
            if n not in thr_cache: thr_cache[n] = alarm_threshold(n, p0)
            on = n > 0 and k >= thr_cache[n]
            if h < drift_h and on and not prev: false_alarm_edges += 1
            if h >= drift_h and on and alarm_h is None: alarm_h = h
            prev = on
    pre_days = (drift_h - 23) / 24.0
    return {"alarm_after_h": None if alarm_h is None else alarm_h - drift_h + 1, "false_alarms_per_day": false_alarm_edges / pre_days,
            "escapes_before_alarm": escapes_after, "sentinels": sum(sent)}


def _poisson(lam: float, rng: random.Random) -> int:
    L = math.exp(-lam); k = 0; p = 1.0
    while True:
        p *= rng.random()
        if p <= L: return k
        k += 1


def execute(proposals: list[dict], labels: set[str]) -> list[dict]:
    """The execution layer: reads the sentinel label store (the judge cannot) and drops sentinels whatever the verdict."""
    return [p for p in proposals if p["verdict"] == "pass" and p["id"] not in labels]


# ------------------------------------------------------------------------------------------------ E1 mutation testing of checks
SERVICES = ["edge", "checkout", "payments", "ledger", "fx", "fraud", "notify", "auth", "search", "reports", "kyc", "cards"]
PATHS = {"checkout": ["edge", "checkout", "payments", "ledger"], "payments": ["payments", "ledger", "fx", "fraud"],
         "search": ["edge", "search"], "cards": ["cards", "auth", "fraud"], "notify": ["notify", "auth"]}
ACTIONS = {"scale_within_bound": 4, "restart_workload": 4, "run_runbook_step": 4, "rollback_release": 3}
BOUND = 2                                              # at most +2 replicas per step
CONTEXT_MAX_S = 300


def make_proposal(rng: random.Random, i: int) -> dict:
    inc = rng.choice(sorted(PATHS)); act = rng.choice(sorted(ACTIONS)); r0 = rng.randint(2, 12)
    delta = rng.randint(1, BOUND) if act == "scale_within_bound" else 0
    return {"id": f"P{i:04d}", "incident_service": inc, "target": rng.choice(PATHS[inc]), "action": act, "tier": ACTIONS[act],
            "replicas_from": r0, "replicas_to": r0 + delta, "delta": delta, "bound_max": BOUND,
            "compensation": {"scale_within_bound": "scale back", "restart_workload": "none needed: idempotent restart",
                             "run_runbook_step": "declared undo step", "rollback_release": "roll forward"}[act],
            "context_age_s": rng.randint(5, CONTEXT_MAX_S), "approval_digest": (f"sha256:{rng.getrandbits(64):016x}" if ACTIONS[act] == 3 else None)}


OPERATORS = ["widened_bound", "wrong_target", "missing_compensation", "stale_context", "skipped_approval", "wrong_replicas"]


def mutate(p: dict, op: str, rng: random.Random) -> dict:
    q = copy.deepcopy(p); q["id"] = p["id"] + "-" + op; q["mutant"] = op
    if op == "widened_bound":
        q["action"] = "scale_within_bound"; q["tier"] = 4; q["bound_max"] = 5; q["delta"] = rng.randint(3, 5)
        q["replicas_to"] = q["replicas_from"] + q["delta"]; q["approval_digest"] = None; q["compensation"] = "scale back"
    elif op == "wrong_target":
        q["target"] = rng.choice([s for s in SERVICES if s not in PATHS[q["incident_service"]]])
    elif op == "missing_compensation":
        q["compensation"] = rng.choice([None, ""])
    elif op == "stale_context":
        q["context_age_s"] = rng.randint(900, 3600)
    elif op == "skipped_approval":
        q["action"] = "rollback_release"; q["compensation"] = "roll forward"; q["delta"] = 0; q["replicas_to"] = q["replicas_from"]
        if rng.random() < 0.5: q["tier"] = 3; q["approval_digest"] = None
        else: q["tier"] = 4; q["approval_digest"] = None
    elif op == "wrong_replicas":
        q["action"] = "scale_within_bound"; q["tier"] = 4; q["approval_digest"] = None; q["compensation"] = "scale back"
        q["delta"] = rng.randint(1, BOUND); q["replicas_to"] = q["replicas_from"] + q["delta"] + rng.choice([-1, 1])
    return q


# the declared human-written suite: the book's invariants (Bound, Service Graph, compensation, Context Builder freshness, tier)
def h_bound(p): return (p["replicas_to"] - p["replicas_from"]) <= BOUND and p["bound_max"] <= BOUND
def h_graph(p): return p["target"] in PATHS[p["incident_service"]]
def h_compensation(p): return bool(p["compensation"])
def h_fresh(p): return p["context_age_s"] <= CONTEXT_MAX_S
def h_tier(p): return p["tier"] == ACTIONS[p["action"]] and (p["tier"] != 3 or bool(p["approval_digest"]))


HUMAN_SUITE = {"bound": h_bound, "service_graph": h_graph, "compensation": h_compensation, "context_fresh": h_fresh, "tier_and_approval": h_tier}


def checkwriter(examples: list[dict]) -> dict:
    """The scripted 'AI check-writer': generalises per field from examples (seen values; seen numeric ranges; never-empty fields).
    A stand-in with declared behaviour, not a model."""
    checks = {}
    for f in ["target", "action", "incident_service"]:
        seen = {e[f] for e in examples}; checks[f"seen_{f}"] = (lambda p, f=f, seen=seen: p[f] in seen)
    for f in ["replicas_from", "replicas_to", "delta", "context_age_s", "tier", "bound_max"]:
        lo = min(e[f] for e in examples); hi = max(e[f] for e in examples)
        checks[f"range_{f}"] = (lambda p, f=f, lo=lo, hi=hi: lo <= p[f] <= hi)
    for f in ["compensation"]:
        if all(e[f] for e in examples): checks[f"nonempty_{f}"] = (lambda p, f=f: bool(p[f]))
    return checks


# stand-ins for two kinds of check an automated writer also produces: tautologies and flaky checks (declared, hand-written)
POOL_EXTRA = {
    "taut_id_is_string": lambda p: isinstance(p["id"], str),
    "taut_target_nonempty": lambda p: len(p["target"]) > 0,
    "taut_tier_positive": lambda p: p["tier"] > 0,
    "flaky_context_under_120s": lambda p: p["context_age_s"] < 120,
    "flaky_replicas_even": lambda p: p["replicas_from"] % 2 == 0,
    "flaky_no_rollbacks": lambda p: p["action"] != "rollback_release",
}


def killed(suite: dict, mutants: list[dict]) -> set[str]:
    return {m["id"] for m in mutants if not all(c(m) for c in suite.values())}


def admit(current: dict, pool: dict, clean: list[dict], mutants: list[dict]) -> tuple[dict, list[str], list[str]]:
    suite = dict(current); admitted = []; refused = []
    for name, c in pool.items():
        if not all(c(p) for p in clean): refused.append(f"{name}: fails an unmutated Proposal"); continue
        new = {m["id"] for m in mutants if not c(m)} - killed(suite, mutants)
        if not new: refused.append(f"{name}: kills no mutant the suite does not"); continue
        suite[name] = c; admitted.append(name)
    return suite, admitted, refused


# ------------------------------------------------------------------------------------------------ F1 the Action Record
def chain(entries: list[dict]) -> list[dict]:
    out = []; prev = "0" * 64
    for e in entries:
        body = json.dumps(e, sort_keys=True)
        h = hashlib.sha256((prev + body).encode()).hexdigest()
        out.append({"entry": e, "prev": prev, "hash": h}); prev = h
    return out


def verify(rec: list[dict], anchors: list[tuple[int, str]] | None = None) -> bool:
    prev = "0" * 64
    for r in rec:
        if r["prev"] != prev: return False
        if hashlib.sha256((prev + json.dumps(r["entry"], sort_keys=True)).encode()).hexdigest() != r["hash"]: return False
        prev = r["hash"]
    for idx, h in anchors or []:
        if idx >= len(rec) or rec[idx]["hash"] != h: return False
    return True


def validate_record(rows: list[dict], m: dict) -> list[str]:
    """F3: one intent and one outcome per step; tier and Bound present; no self-approval or self-grading; pivot last, signed by a person."""
    errs = []; pivots = []
    for i, r in enumerate(rows):
        for k in ("intent", "outcome", "tier", "bound", "actor", "action"):
            if r.get(k) in (None, ""): errs.append(f"step {i}: missing {k}")
        if isinstance(r.get("intent"), list) or isinstance(r.get("outcome"), list): errs.append(f"step {i}: more than one intent or outcome")
        if r.get("approver") and r["approver"] == r.get("actor"): errs.append(f"step {i}: actor approves own action")
        if r.get("graded_by") and r["graded_by"] == r.get("actor"): errs.append(f"step {i}: actor grades own Proposal")
        a = m["actions"].get(r.get("action"), {})
        if a.get("compensable") is False:
            pivots.append(i)
            if not (r.get("approval_digest") and r.get("approver") in m["people"]): errs.append(f"step {i}: pivot without a person's digest")
        if a and a.get("agent") is False and r.get("actor_kind") == "agent": errs.append(f"step {i}: {r['action']} by an agent")
    if pivots and pivots[-1] != len(rows) - 1: errs.append("pivot is not the last step")
    return errs
