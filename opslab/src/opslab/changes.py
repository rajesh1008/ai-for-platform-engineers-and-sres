"""Chapter 6, first movement: change context and change correlation.

A synthetic change feed for Kestrel's 60-service lab estate and a set of replayed incidents. Every
incident has a known cause: one change (deploy, flag flip, configuration change or infrastructure apply)
or something no change did (capacity, a dependency outage, a certificate expiry). The rankers order the
changes in the six hours before onset and say which one they would put first, or that none qualifies.

The failure injection is a change made outside the pipeline: it happened, but the change feed has no
record of it. The fix under test is reconciliation: reading the running state's own history (rollout
history, the flag service's audit log, configuration revisions, the cloud audit log) and adding what it
finds as candidates labelled `record: none`.

Nothing here is real data. The generator's lag distributions are known to the ranker's time kernel,
which flatters the ranker; step K in ch06.py measures by how much.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
from dataclasses import dataclass, field, asdict, replace

from .graph import ServiceGraph
from .telemetry import NAMES, SERVICES

WINDOW_S = 6 * 3600
KINDS = ("deploy", "flag", "config", "infra")
# lag from change to onset, seconds: lognormal median and sigma (the generator's truth)
LAG = {"deploy": (12 * 60, 0.8), "flag": (2 * 60, 0.7), "config": (5 * 60, 0.8), "infra": (20 * 60, 0.9)}
CAUSE_KIND_W = {"deploy": 0.45, "flag": 0.20, "config": 0.25, "infra": 0.10}
NON_CHANGE = ("capacity", "dependency outage", "certificate expiry")
# source that keeps history of a change made outside the pipeline, and the chance it holds this one
OBSERVED_BY = {"deploy": ("rollout-history", 1.0), "flag": ("flag-audit-log", 0.9),
               "config": ("config-revisions", 0.8), "infra": ("cloud-audit-log", 0.5)}
DIST_W = {0: 1.0, 1: 0.6, 2: 0.3}
FLOOR = 0.2                                 # set before the first run; not tuned
PAY = {n for n, _, _, pp in SERVICES if pp}


@dataclass
class Change:
    id: str
    kind: str
    service: str                            # the service whose behaviour the change alters
    ago_s: float                            # seconds before onset
    record: str | None                      # change record id, None if made outside the pipeline
    touches: str                            # the key, flag, image tag or resource it changed
    lines: int = 0                          # lines changed (deploys and config)
    source: str = "change-feed"


@dataclass
class Incident:
    id: str
    symptom: str                            # the alerting service
    origin: str                             # where the fault is
    cause: str                              # "change" or a non-change class
    cause_id: str | None
    changes: list[Change] = field(default_factory=list)
    evidence: set[str] = field(default_factory=set)   # tokens seen in logs and error spans at onset


def _lag(rng, kind, lag=LAG):
    med, sig = lag[kind]
    return min(med * math.exp(rng.gauss(0, sig)), WINDOW_S - 60)


def _touch(kind, svc, n):
    return {"deploy": f"{svc}:v{n}", "flag": f"{svc.split('-')[0]}.{['async_scoring', 'new_path', 'batch_size', 'retry_budget'][n % 4]}",
            "config": f"{svc}.{['pool.max', 'timeout_ms', 'cache.size', 'retries'][n % 4]}",
            "infra": f"{svc}-{['nodepool', 'lb', 'dbparams', 'subnet'][n % 4]}"}[kind]


def generate(n: int = 120, seed: int = 2026, lag=LAG) -> list[Incident]:
    g = ServiceGraph.build()
    out = []
    for i in range(n):
        rng = random.Random(seed * 1000 + i)
        origin = rng.choice(sorted(PAY)) if rng.random() < 0.6 else rng.choice(NAMES)
        callers = g.callers(origin)
        symptom = origin if (not callers or rng.random() < 0.5) else rng.choice(callers)
        is_change = rng.random() < 0.65
        inc = Incident(f"RINC-{i + 1:03d}", symptom, origin, "change" if is_change else rng.choice(NON_CHANGE), None)
        k = 0

        def add(kind, svc, ago, recorded=True):
            nonlocal k
            k += 1
            c = Change(f"{inc.id}-C{k:02d}", kind, svc, round(ago, 1),
                       f"CHG-{rng.randint(10000, 99999)}" if recorded else None, _touch(kind, svc, k),
                       int(20 * math.exp(rng.gauss(0, 1.2))) if kind in ("deploy", "config") else 0)
            inc.changes.append(c)
            return c
        for kind, lo, hi in (("deploy", 14, 24), ("flag", 5, 9), ("config", 4, 8), ("infra", 1, 3)):
            for _ in range(rng.randint(lo, hi)):
                # about 4% of changes are made outside the pipeline (Chapter 2's deploy log: 382 of 9,600)
                add(kind, rng.choice(NAMES), rng.uniform(60, WINDOW_S), recorded=rng.random() > 0.04)
        scope = list(g.neighbourhood(symptom, 2))
        for _ in range(rng.randint(0, 2)):          # busy estate: honest changes near the symptom, near onset
            add(rng.choice(KINDS), rng.choice(scope), rng.uniform(60, 1500))
        if is_change:
            kind = rng.choices(list(CAUSE_KIND_W), list(CAUSE_KIND_W.values()))[0]
            c = add(kind, origin, _lag(rng, kind, lag))
            inc.cause_id = c.id
            if rng.random() < 0.45:
                inc.evidence.add(c.touches)
        for c in inc.changes:                       # spurious mentions
            if c.id != inc.cause_id and rng.random() < 0.03:
                inc.evidence.add(c.touches)
        out.append(inc)
    return out


def kernel(kind, ago, lag=LAG):
    med, sig = lag[kind]
    z = (math.log(max(ago, 1)) - math.log(med)) / sig
    return math.exp(-0.5 * z * z)


@dataclass
class Ranked:
    ranked: list[tuple[str, float]]
    accused: str | None
    reason: str
    unchecked: list[str] = field(default_factory=list)


def feed_view(inc: Incident) -> list[Change]:
    """What the change feed holds: recorded changes only."""
    return [c for c in inc.changes if c.record]


def reconcile(inc: Incident, seed: int = 2026) -> tuple[list[Change], list[str]]:
    """Recorded changes plus the unrecorded ones a history-keeping source can still show. Returns the
    candidates and the sources that held nothing for an unrecorded change (named in the answer)."""
    out, unseen = feed_view(inc), set()
    for c in inc.changes:
        if c.record:
            continue
        src, p = OBSERVED_BY[c.kind]
        h = int(hashlib.sha256(f"{seed}:{c.id}".encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
        if h < p:
            out.append(replace(c, source=src))
        else:
            unseen.add(src)
    return out, sorted(unseen)


def rank_latest(inc, cands, on_symptom=False) -> Ranked:
    xs = [c for c in cands if (not on_symptom or c.service == inc.symptom)]
    xs.sort(key=lambda c: c.ago_s)
    r = [(c.id, 1.0) for c in xs]
    return Ranked(r, r[0][0] if r else None, "latest" if r else "no change")


def corroborated(inc, c: Change, scope, lag=LAG) -> bool:
    """A change is named as the cause only with corroboration: its key, flag or version appears in the
    incident's logs or error spans, or it changed the alerting service itself within its kind's expected lag."""
    return c.touches in inc.evidence or (scope.get(c.service) == 0 and kernel(c.kind, c.ago_s, lag) >= 0.5)


def rank_scoped(inc, cands, g: ServiceGraph | None = None, volume=False, lag=LAG, floor=FLOOR, unchecked=(),
                corroborate=False) -> Ranked:
    g = g or ServiceGraph.build()
    scope = g.neighbourhood(inc.symptom, 2)
    byid = {c.id: c for c in cands}
    r = []
    for c in cands:
        if c.service not in scope:
            continue
        s = kernel(c.kind, c.ago_s, lag) * DIST_W[scope[c.service]] * (3.0 if c.touches in inc.evidence else 1.0)
        if volume and c.lines:
            s *= 1 + math.log10(c.lines) / 3
        r.append((c.id, round(min(s, 3.0), 4)))
    r.sort(key=lambda x: -x[1])
    if r and r[0][1] >= floor and (not corroborate or corroborated(inc, byid[r[0][0]], scope, lag)):
        return Ranked(r, r[0][0], "scored above floor" + (", corroborated" if corroborate else ""), list(unchecked))
    why = "no change in scope scores above the floor" if not (r and r[0][1] >= floor) else \
        "leading candidate not corroborated by the incident's telemetry; ranked list returned as hypotheses"
    if unchecked:
        why += "; sources holding no history for an out-of-pipeline change: " + ", ".join(unchecked)
    return Ranked(r, None, why, list(unchecked))


def score(incs, fn) -> dict:
    ch = [i for i in incs if i.cause == "change"]
    nc = [i for i in incs if i.cause != "change"]
    res = {"change_caused": len(ch), "non_change": len(nc), "first": 0, "top3": 0, "abstained_on_change": 0,
           "accused_non_change": 0, "by_kind": {}}
    for i in ch:
        rk = fn(i)
        kind = next(c.kind for c in i.changes if c.id == i.cause_id)
        b = res["by_kind"].setdefault(kind, {"n": 0, "first": 0})
        b["n"] += 1
        if rk.accused == i.cause_id:
            res["first"] += 1
            b["first"] += 1
        if i.cause_id in [x for x, _ in rk.ranked[:3]]:
            res["top3"] += 1
        if rk.accused is None:
            res["abstained_on_change"] += 1
    for i in nc:
        if fn(i).accused is not None:
            res["accused_non_change"] += 1
    return res


def strip_cause_record(incs: list[Incident]) -> list[Incident]:
    """Failure injection: the causing change was made outside the pipeline."""
    out = []
    for i in incs:
        if i.cause != "change":
            continue
        j = Incident(i.id, i.symptom, i.origin, i.cause, i.cause_id, [replace(c) for c in i.changes], set(i.evidence))
        for c in j.changes:
            if c.id == j.cause_id:
                c.record = None
        out.append(j)
    return out


def feed_digest(cands: list[Change]) -> str:
    return hashlib.sha256(json.dumps([asdict(c) for c in sorted(cands, key=lambda c: c.id)], sort_keys=True).encode()).hexdigest()[:16]


def flag_at_0200():
    """The worked case: a flag flipped from the admin console at 02:00:14, onset 02:04:00 on the authoriser;
    a recorded gateway deploy at 02:03:10 sits between them. Times as seconds before onset."""
    inc = Incident("INC-0471", "payments-authoriser", "payments-authoriser", "change", "F1")
    inc.changes = [
        Change("F1", "flag", "payments-authoriser", 226, None, "payments.async_scoring"),
        Change("D1", "deploy", "payments-gateway", 50, "CHG-48213", "payments-gateway:v412", 38),
        Change("D2", "deploy", "merchant-api", 2950, "CHG-48190", "merchant-api:v88", 410),
        Change("K1", "config", "fraud-scoring", 5400, "CHG-48177", "fraud-scoring.timeout_ms", 2),
        Change("I1", "infra", "ledger-db", 9000, "CHG-48102", "ledger-db-dbparams"),
    ]
    inc.evidence = set()        # the authoriser logs no flag names
    return inc
