"""Chapter 7, second movement: root-cause investigation with hypotheses, evidence and an honest confidence.

Synthetic incidents on the 60-service lab estate. A fault starts on one service and spreads to the services
that call it, hop by hop, each a little later than the one below. Unrelated transient anomalies (noise) sit
in every incident. Evidence queries return present, absent, or gap (the query errored or came back empty).

Incident kinds: single (the fault is on the alerting service), cascade (the fault is one to three hops down
the dependency graph), two-fault (two independent faults at once, each with its own alert), gap (the
causing service's evidence is missing from telemetry) and outside (a fault kind the hypothesis library
does not hold).

Investigators, all coded logic, no model:
  F0  free exploration, loudest: read every service's health, name the loudest anomaly
  F1  free exploration, hypothesis-led: hypotheses on every anomalous service in the estate, evidence each
  H1  hypotheses before queries, Graph-bounded: scope = alerting service and its dependencies to depth 3
  H2  H1 plus the onset-precedence check (a suspect whose dependency went bad first is contradicted)
  H3  H2 plus calibrated confidence, an abstention floor and the residual check for a second fault

Nothing here is real data. The evidence weights were written knowing the generator's probabilities, which
flatters every hypothesis-led investigator; step L lowers the generator's evidence rates to measure by how much.
"""
from __future__ import annotations

import hashlib
import math
import random
from dataclasses import dataclass, field

from .graph import ServiceGraph

# fault kind: anomaly metrics on the faulty service, evidence items (name, chance present when the fault is real)
LIBRARY = {
    "memory-exhaustion": (("errors", "restarts"), (("oomkilled restarts", 0.9), ("memory at limit", 0.8))),
    "bad-deploy": (("errors",), (("deploy in window", 0.95), ("new error signature since version", 0.7))),
    "config-change": (("errors",), (("config revision in window", 0.85), ("error names changed key", 0.6))),
    "pool-exhaustion": (("latency", "errors"), (("pool wait high", 0.85), ("connections at max", 0.8))),
    "datastore-slow": (("latency",), (("query p99 up", 0.9), ("lock or io wait", 0.7))),
    "certificate-expiry": (("errors",), (("tls handshake failures", 0.95), ("cert past not-after", 0.9))),
    "network-loss": (("errors", "latency"), (("retransmits up", 0.8), ("errors in one zone", 0.6))),
    "throttling": (("errors",), (("429 from dependency", 0.9), ("quota at limit", 0.7))),
}
OUTSIDE = {"clock-skew": ("errors",), "disk-degraded": ("latency",)}
# chance an evidence item shows on a service where it is not the cause (spurious); deploys are frequent
SPURIOUS = {"deploy in window": 0.2, "config revision in window": 0.1, "oomkilled restarts": 0.06}
SPURIOUS_DEFAULT = 0.04
# a slow dependency exhausts its caller's connection pool: the victim's pool evidence lights up
VICTIM_POOL = 0.7
GAP = 0.08                       # chance any one query errors or returns empty
W_PRESENT, W_ABSENT = 2.0, 1.2
PRIOR_ALERTING, PRIOR_HOP = 0.8, 0.3
PRECEDENCE_PENALTY = 3.0
TOP_N = 6                        # hypotheses kept before any evidence query
PER_SERVICE = 3                  # of which at most three on any one service
ABSTAIN_FLOOR = 0.6              # calibrated confidence; set before the first run
RESIDUAL_MAG = 2.0
TOK_HEALTH, TOK_EVIDENCE = 1200, 800   # context tokens per query result, a lab constant
MIX = (("single", 50), ("cascade", 34), ("two-fault", 12), ("gap", 12), ("outside", 12))


@dataclass
class Anom:
    onset: float                  # seconds relative to the first fault
    mag: float                    # how loud (z-score of the worst metric)
    metrics: tuple
    sustained: bool


@dataclass
class Incident:
    id: str
    kind: str
    causes: list                  # [(service, fault kind)]
    alerts: list                  # alerting services, in the order paged
    anomalies: dict = field(default_factory=dict)
    victims_pool: set = field(default_factory=set)
    gap_service: str | None = None
    evidence_scale: float = 1.0

    def evidence(self, svc: str, item: str) -> str:
        h = int(hashlib.sha256(f"{self.id}|{svc}|{item}".encode()).hexdigest()[:12], 16) / 16 ** 12
        h2 = int(hashlib.sha256(f"gap|{self.id}|{svc}|{item}".encode()).hexdigest()[:12], 16) / 16 ** 12
        if svc == self.gap_service or h2 < GAP:
            return "gap"
        for s, k in self.causes:
            if s == svc and k in LIBRARY:
                p = dict(LIBRARY[k][1]).get(item)
                if p is not None:
                    return "present" if h < p * self.evidence_scale else "absent"
        if item in ("pool wait high", "connections at max") and svc in self.victims_pool:
            return "present" if h < VICTIM_POOL else "absent"
        return "present" if h < SPURIOUS.get(item, SPURIOUS_DEFAULT) else "absent"


def _spread(g: ServiceGraph, inc: Incident, cause: str, kind: str, rnd, t0: float = 0.0):
    metrics = LIBRARY[kind][0] if kind in LIBRARY else OUTSIDE[kind]
    m0 = rnd.uniform(2.0, 4.0)
    inc.anomalies[cause] = Anom(t0, round(m0, 2), metrics, True)
    amp = rnd.uniform(0.8, 1.5)
    frontier, depth = [cause], 0
    while frontier and depth < 3:
        depth += 1
        nxt = []
        for x in frontier:
            for c in g.callers(x):
                if c in inc.anomalies or rnd.random() > 0.75:
                    continue
                on = inc.anomalies[x].onset + rnd.uniform(20, 90)
                inc.anomalies[c] = Anom(round(on, 1), round(m0 * amp ** depth * rnd.uniform(0.85, 1.15), 2),
                                        ("errors", "latency"), True)
                if depth == 1 and "latency" in metrics:
                    inc.victims_pool.add(c)
                nxt.append(c)
        frontier = nxt
    return inc


def _chain_up(inc: Incident, g: ServiceGraph, cause: str, rnd, hops: int) -> str:
    """Pick an anomalous ancestor `hops` levels above the cause, if the spread reached one."""
    cur = cause
    for _ in range(hops):
        ups = [c for c in g.callers(cur) if c in inc.anomalies and inc.anomalies[c].onset > inc.anomalies[cur].onset]
        if not ups:
            break
        cur = rnd.choice(sorted(ups))
    return cur


def generate(n: int = 120, seed: int = 2026, g: ServiceGraph | None = None, *, evidence_scale: float = 1.0,
             mix=MIX, prefix: str = "RCA") -> list[Incident]:
    g = g or ServiceGraph.build()
    rnd = random.Random(seed)
    svcs = sorted(x for x, nd in g.nodes.items() if nd.kind == "service")
    with_callers = [s for s in svcs if g.callers(s)]
    kinds = sorted(LIBRARY)
    plan = [k for k, c in mix for _ in range(c)]
    plan = (plan * (n // len(plan) + 1))[:n]
    rnd.shuffle(plan)
    out = []
    for i, kind in enumerate(plan):
        inc = Incident(f"{prefix}-{i + 1:03d}", kind, [], [], evidence_scale=evidence_scale)
        fk = rnd.choice(sorted(OUTSIDE)) if kind == "outside" else rnd.choice(kinds)
        if kind == "cascade":
            for _ in range(20):
                c = rnd.choice(with_callers)
                ck = fk if rnd.random() < 0.5 else rnd.choice(("datastore-slow", "pool-exhaustion", "network-loss"))
                _spread(g, inc, c, ck, rnd)
                top = _chain_up(inc, g, c, rnd, rnd.randint(1, 3))
                if top != c:
                    break
                inc.anomalies.clear()
                inc.victims_pool.clear()
            inc.causes = [(c, ck)]
            inc.alerts = [top]
        else:
            c = rnd.choice(svcs)
            _spread(g, inc, c, fk, rnd)
            inc.causes = [(c, fk)]
            inc.alerts = [c]
            if kind == "gap":
                inc.gap_service = c
            if kind == "two-fault":
                far = [s for s in svcs if s not in inc.anomalies and s not in g.neighbourhood(c, 2)]
                c2, k2 = rnd.choice(far), rnd.choice([k for k in kinds if k != fk])
                before = set(inc.anomalies)
                _spread(g, inc, c2, k2, rnd, t0=rnd.uniform(-120, 240))
                inc.causes.append((c2, k2))
                inc.alerts.append(c2)
                _ = before
        for _ in range(3):                                  # ambient noise
            s = rnd.choice(svcs)
            if s not in inc.anomalies:
                inc.anomalies[s] = Anom(round(rnd.uniform(-600, 600), 1), round(rnd.uniform(1.0, 5.0), 2),
                                        (rnd.choice(("errors", "latency")),), False)
        out.append(inc)
    return out


# ------------------------------------------------------------------------------------------------ investigators
@dataclass
class Result:
    incident: str
    answer: list                         # [(service, kind)] named, empty if abstained
    confidence: float | None
    raw_confidence: float | None
    abstained: bool
    reason: str
    ranked: list                         # [(service, kind, score, raw prob)]
    queries: int
    tokens: int
    residual: list = field(default_factory=list)
    evidence: dict = field(default_factory=dict)


def _hyps(inc: Incident, scope: dict[str, int], alerting: str) -> list[tuple[float, str, str]]:
    hs = []
    for s, d in scope.items():
        a = inc.anomalies.get(s)
        if a is None:
            continue
        for k, (mets, _) in LIBRARY.items():
            if not set(mets) & set(a.metrics):
                continue
            prior = (PRIOR_ALERTING if s == alerting else 0.0) - PRIOR_HOP * d + 0.15 * min(a.mag, 5.0)
            if set(mets) == set(a.metrics):
                prior += 0.3
            hs.append((round(prior, 3), s, k))
    hs.sort(key=lambda x: (-x[0], x[1], x[2]))
    return hs


def _diverse(hs: list, n: int, per_service: int = PER_SERVICE) -> list:
    """Keep the n best hypotheses, at most `per_service` on any one service, so the list spans the scope."""
    out, count = [], {}
    for h in hs:
        if count.get(h[1], 0) < per_service:
            out.append(h)
            count[h[1]] = count.get(h[1], 0) + 1
        if len(out) == n:
            break
    return out


def _softmax(xs):
    m = max(xs)
    e = [math.exp(x - m) for x in xs]
    t = sum(e)
    return [x / t for x in e]


def _earlier_dependency(inc: Incident, g: ServiceGraph, s: str) -> str | None:
    me = inc.anomalies[s]
    for c in g.callees(s):
        a = inc.anomalies.get(c)
        if a and a.sustained and a.onset < me.onset - 10:
            return c
    return None


def investigate(inc: Incident, g: ServiceGraph, *, bounded: bool = True, precedence: bool = False,
                calib=None, abstain: bool = False, residual: bool = False, alert_index: int = 0,
                _queries: int = 0) -> Result:
    alerting = inc.alerts[alert_index]
    if bounded:
        scope = _down(g, alerting, 3)
    else:
        scope = {s: 0 for s in g.nodes}
    queries = len(scope)                                     # one health read per service in scope
    tokens = queries * TOK_HEALTH
    hs = _hyps(inc, scope, alerting)
    if bounded:
        hs = _diverse(hs, TOP_N)
    scored, ev = [], {}
    for prior, s, k in hs:
        sc, items = prior, {}
        for item, _ in LIBRARY[k][1]:
            r = inc.evidence(s, item)
            queries += 1
            tokens += TOK_EVIDENCE
            items[item] = r
            sc += W_PRESENT if r == "present" else -W_ABSENT if r == "absent" else 0.0
        if precedence:
            dep = _earlier_dependency(inc, g, s)
            if dep:
                sc -= PRECEDENCE_PENALTY
                items["dependency went bad first"] = dep
        ev[f"{s}/{k}"] = items
        scored.append((sc, s, k, items))
    if not scored:
        return Result(inc.id, [], None, None, True, "no anomaly in scope fits any hypothesis", [], queries + _queries,
                      tokens)
    probs = _softmax([x[0] for x in scored])
    ranked = sorted(((s, k, round(sc, 2), round(p, 3)) for (sc, s, k, _), p in zip(scored, probs)),
                    key=lambda x: (-x[3], x[0], x[1]))
    s0, k0, sc0, p0 = ranked[0]
    conf = calib(p0) if calib else p0
    items0 = ev[f"{s0}/{k0}"]
    res = Result(inc.id, [(s0, k0)], round(conf, 3), p0, False, "", ranked[:5], queries + _queries, tokens,
                 evidence={f"{s}/{k}": ev[f"{s}/{k}"] for s, k, _, _ in ranked[:3]})
    if abstain:
        lib_items = [v for kk, v in items0.items() if kk != "dependency went bad first"]
        if all(v == "gap" for v in lib_items):
            res.reason = f"evidence for {s0}/{k0} could not be read (queries returned empty)"
        elif not any(v == "present" for v in lib_items):
            res.reason = "no hypothesis in the library has supporting evidence"
        elif conf < ABSTAIN_FLOOR:
            res.reason = f"calibrated confidence {conf:.2f} below the floor {ABSTAIN_FLOOR}"
        if res.reason:
            res.abstained, res.answer = True, []
    if residual:
        explained = set(_up(g, s0)) if not res.abstained else set()
        left = [s for s, a in inc.anomalies.items() if a.sustained and a.mag >= RESIDUAL_MAG and s not in explained
                and s not in scope]
        other_alerts = [i for i, s in enumerate(inc.alerts) if i != alert_index and s not in explained]
        if other_alerts:
            r2 = investigate(inc, g, bounded=bounded, precedence=precedence, calib=calib, abstain=abstain,
                             residual=False, alert_index=other_alerts[0])
            res.queries += r2.queries
            res.tokens += r2.tokens
            if r2.answer:
                res.answer = res.answer + r2.answer
            res.residual = [f"second alert on {inc.alerts[other_alerts[0]]}: "
                            + (f"{r2.answer[0][0]}/{r2.answer[0][1]}" if r2.answer else f"abstained ({r2.reason})")]
        elif left:
            res.residual = [f"unexplained symptoms remain on {', '.join(sorted(left)[:4])}"]
    return res


def _down(g: ServiceGraph, s: str, depth: int) -> dict[str, int]:
    seen, fr = {s: 0}, [s]
    for d in range(1, depth + 1):
        nxt = []
        for x in fr:
            for c in g.callees(x):
                if c not in seen:
                    seen[c] = d
                    nxt.append(c)
        fr = nxt
    return seen


def _up(g: ServiceGraph, s: str) -> dict[str, int]:
    seen, fr = {s: 0}, [s]
    for d in range(1, 5):
        nxt = []
        for x in fr:
            for c in g.callers(x):
                if c not in seen:
                    seen[c] = d
                    nxt.append(c)
        fr = nxt
    return seen


def loudest(inc: Incident, g: ServiceGraph) -> Result:
    """F0: read every service, name the loudest anomaly and the library kind its metrics fit best."""
    s, a = max(inc.anomalies.items(), key=lambda kv: (kv[1].mag, kv[0]))
    k = next((k for k, (m, _) in LIBRARY.items() if set(m) == set(a.metrics)),
             next(k for k, (m, _) in LIBRARY.items() if set(m) & set(a.metrics)))
    tot = sum(x.mag for x in inc.anomalies.values())
    return Result(inc.id, [(s, k)], round(a.mag / tot, 3), round(a.mag / tot, 3), False, "", [(s, k, a.mag, None)],
                  len(g.nodes), len(g.nodes) * TOK_HEALTH)


# ------------------------------------------------------------------------------------------------ calibration
def fit_isotonic(pairs: list[tuple[float, int]]):
    """Pool-adjacent-violators on (raw confidence, correct). Returns a step function."""
    pts = sorted(pairs)
    blocks = [[p, c, 1] for p, c in pts]                    # [max x, sum y, count]
    merged = []
    for b in blocks:
        merged.append([b[0], b[1], b[2], b[0]])             # [max x, sum y, n, min x]
        while len(merged) > 1 and merged[-2][1] / merged[-2][2] > merged[-1][1] / merged[-1][2]:
            x2 = merged.pop()
            x1 = merged.pop()
            merged.append([x2[0], x1[1] + x2[1], x1[2] + x2[2], x1[3]])
    steps = [(m[0], m[1] / m[2]) for m in merged]

    def f(x: float) -> float:
        for hi, y in steps:
            if x <= hi:
                return y
        return steps[-1][1]
    f.steps = steps
    return f


def correct(inc: Incident, r: Result) -> bool:
    return bool(r.answer) and r.answer[0] in inc.causes


def reliability(pairs: list[tuple[float, int]], bins: int = 5) -> list[dict]:
    out = []
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        xs = [(p, c) for p, c in pairs if lo <= p < hi or (b == bins - 1 and p == 1.0)]
        if xs:
            out.append({"bin": f"{lo:.1f}-{hi:.1f}", "n": len(xs), "mean_conf": round(sum(p for p, _ in xs) / len(xs), 3),
                        "accuracy": round(sum(c for _, c in xs) / len(xs), 3)})
    return out


def ece(pairs, bins: int = 10) -> float:
    tot = 0.0
    for b in range(bins):
        xs = [(p, c) for p, c in pairs if b / bins <= p < (b + 1) / bins or (b == bins - 1 and p == 1.0)]
        if xs:
            tot += len(xs) * abs(sum(p for p, _ in xs) / len(xs) - sum(c for _, c in xs) / len(xs))
    return round(tot / max(1, len(pairs)), 3)


def summarise(incs: list[Incident], results: list[Result], g: ServiceGraph) -> dict:
    by = {}
    for kind, _ in MIX:
        xs = [(i, r) for i, r in zip(incs, results) if i.kind == kind]
        if not xs:
            continue
        by[kind] = {"n": len(xs), "right": sum(correct(i, r) for i, r in xs),
                    "abstained": sum(r.abstained for _, r in xs),
                    "wrong": sum(bool(r.answer) and not correct(i, r) for i, r in xs)}
    named = [(i, r) for i, r in zip(incs, results) if r.answer]
    wrong = [(i, r) for i, r in named if not correct(i, r)]
    top3 = sum(any(tuple(x[:2]) in i.causes for x in r.ranked[:3]) for i, r in zip(incs, results))
    radius = sum(g.dependents_count(r.answer[0][0]) for _, r in wrong)
    return {"n": len(incs), "right": sum(correct(i, r) for i, r in zip(incs, results)), "top3": top3,
            "abstained": sum(r.abstained for r in results), "wrong": len(wrong),
            "wrong_at_0.9": sum((r.confidence or 0) >= 0.9 for _, r in wrong),
            "wrong_proposal_blast_radius": radius,
            "queries_per_incident": round(sum(r.queries for r in results) / len(results), 1),
            "tokens_per_incident": round(sum(r.tokens for r in results) / len(results)),
            "by_kind": by}
