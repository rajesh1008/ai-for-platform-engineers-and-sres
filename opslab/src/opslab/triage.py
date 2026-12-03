"""Chapter 7, first movement: the triage agent. Classify, enrich, route, suggest, and measure.

A synthetic replayed fortnight of alerts on Kestrel's 60-service lab estate, grouped in episodes (one
underlying problem, one to four alerts). Each alert carries the labels the incident system holds: the
class the on-call engineer recorded, the severity, whether anyone acted, and the team that finally owned
it. The labels are noisy on purpose (on-call engineers disagree with each other); a second labeller on a
subset measures the ceiling.

The triage agent is coded logic, no model: it classifies by precedent (nearest labelled alerts in the
history store), sets severity by a written policy, enriches from the Graph, the change feed and a read of
each dependency's health, routes, and makes one suggestion with a confidence.

The failure injection is a new alert type: a rule family introduced after a migration that no labelled
alert has ever carried. The fix under test is a novelty floor on precedent similarity, set before the
first run.

Nothing here is real data. Enrichment latencies are simulated from per-source costs written below.
"""
from __future__ import annotations

import math
import random
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from .graph import ServiceGraph

CLASSES = ("latency", "error-rate", "saturation", "availability", "certificate", "queue-backlog",
           "deploy-regression", "dependency", "capacity", "noise")
CLASS_W = {"latency": 0.14, "error-rate": 0.12, "saturation": 0.10, "availability": 0.06, "certificate": 0.03,
           "queue-backlog": 0.07, "deploy-regression": 0.12, "dependency": 0.16, "capacity": 0.05, "noise": 0.15}
# rule families per class; the 5xx and budget-burn rules are shared on purpose, as they are in real estates
SHARED_ERR = [("http_5xx_ratio_high", "http_errors"), ("slo_error_budget_burn_fast", "slo_burn")]
RULES = {
    "latency": [("p99_latency_above_slo", "http_latency"), ("slo_latency_budget_burn", "slo_burn")],
    "error-rate": SHARED_ERR + [("grpc_status_internal_rate", "grpc_errors")],
    "saturation": [("cpu_throttling_high", "cpu"), ("container_memory_near_limit", "memory")],
    "availability": [("probe_failed_blackbox", "probe"), ("pod_crashloop_backoff", "k8s_restarts")],
    "certificate": [("tls_cert_expiry_under_7d", "x509"), ("tls_handshake_error_rate", "tls_errors")],
    "queue-backlog": [("consumer_lag_high", "queue_lag"), ("dead_letter_queue_growth", "queue_dlq")],
    "deploy-regression": SHARED_ERR + [("canary_error_delta_high", "canary")],
    "dependency": SHARED_ERR + [("upstream_timeout_rate_high", "client_timeouts")],
    "capacity": [("disk_fill_predicted_24h", "disk"), ("node_pool_allocatable_low", "k8s_capacity")],
    "noise": [("probe_flap_single_zone", "probe"), ("cpu_spike_short", "cpu"), ("log_volume_anomaly", "logs")],
}
# what an on-call engineer most often wrote instead, when they wrote something else
CONFUSE = {"latency": "dependency", "error-rate": "deploy-regression", "saturation": "capacity",
           "availability": "error-rate", "certificate": "availability", "queue-backlog": "latency",
           "deploy-regression": "error-rate", "dependency": "error-rate", "capacity": "saturation",
           "noise": "availability"}
RUNBOOK = {"latency": "rb-latency-triage", "error-rate": "rb-error-spike", "saturation": "rb-scale-out",
           "availability": "rb-restart-crashloop", "certificate": "rb-cert-rotate", "queue-backlog": "rb-consumer-scale",
           "deploy-regression": "rb-rollback-last-deploy", "dependency": "rb-dependency-degraded",
           "capacity": "rb-capacity-request", "noise": None}
LABEL_NOISE = 0.10          # on-call label differs from the episode's class
SEV_NOISE = 0.10            # recorded severity one step off the policy's
NOVELTY_FLOOR = 0.5         # set before the first run, not tuned
SUGGEST_FLOOR = 0.5
K = 15
NEW_RULE = ("ledger_outbox_relay_stalled", "outbox_relay_age")   # failure injection: never seen in history
NEW_CLASS = "queue-backlog"
# simulated per-source latency for enrichment, seconds (median, sigma of a lognormal)
SRC_LAT = {"graph": (0.3, 0.3), "changes": (1.4, 0.5), "memory": (2.2, 0.5), "health": (1.6, 0.6)}
# handoff cost used to turn a wrong first route into minutes: a planning assumption, not a measurement
HANDOFF_MIN = {"hours": 18, "night": 35}
RECORD_S = 0.5             # writing the triage section of the Record; no model call is simulated


@dataclass
class Alert:
    id: str
    t: float                                 # minutes from start of the fortnight
    service: str
    rule: str
    metric: str
    episode: str
    true_class: str
    label: str                               # what the on-call recorded
    severity: str                            # recorded severity
    owner: str                               # team that finally owned it
    actioned: bool
    runbook_used: str | None
    recent_change: bool                      # a change on this service in the last two hours (change feed)
    sick_callees: list[str] = field(default_factory=list)   # dependencies whose health read is bad
    impact: float = 0.0                      # share of customer requests affected
    label2: str | None = None                # second labeller, on a subset
    new_type: bool = False


def _owner(g: ServiceGraph, s: str) -> str:
    return g.nodes[s].owner or "sre-oncall"


def policy_severity(g: ServiceGraph, service: str, impact: float, cls: str) -> str:
    """The written severity policy: tier, customer impact and blast radius. Same function the agent uses."""
    pay = g.nodes[service].payments_path
    radius = g.dependents_count(service)
    if cls == "noise":
        return "sev4"
    if pay and (impact >= 0.05 or cls == "availability"):
        return "sev1"
    if pay or radius >= 4 or impact >= 0.05:
        return "sev2"
    return "sev3"


def _shift(sev: str, rnd) -> str:
    i = int(sev[-1]) + rnd.choice((-1, 1))
    return f"sev{min(4, max(1, i))}"


def generate(n_alerts: int = 500, seed: int = 2026, g: ServiceGraph | None = None, *, start_id: int = 0,
             new_type: int = 0, double_label: int = 100) -> list[Alert]:
    g = g or ServiceGraph.build()
    rnd = random.Random(seed)
    svcs = sorted(n for n, nd in g.nodes.items() if nd.kind == "service")
    with_callees = [s for s in svcs if g.callees(s)]
    callee_targets = sorted({b for s in svcs for b in g.callees(s) if g.callers(b)})
    out: list[Alert] = []
    t, ep = 0.0, 0
    classes, weights = zip(*CLASS_W.items())
    while len(out) < n_alerts:
        ep += 1
        t += rnd.expovariate(1 / 95.0)
        cls = rnd.choices(classes, weights)[0]
        if cls == "dependency":
            cause = rnd.choice(callee_targets)
            alerting = rnd.sample(g.callers(cause), k=min(len(g.callers(cause)), rnd.randint(1, 3)))
            owner_svc = cause
        else:
            pool = with_callees if rnd.random() < 0.7 else svcs
            s = rnd.choice(pool)
            alerting = [s] * (1 if cls == "noise" else rnd.randint(1, 3))
            owner_svc = s
        label = cls if rnd.random() > LABEL_NOISE else CONFUSE[cls]
        impact = 0.0 if cls == "noise" else round(rnd.choice((0.005, 0.02, 0.04, 0.08, 0.15)), 3)
        for j, s in enumerate(alerting):
            if len(out) >= n_alerts:
                break
            rule, metric = rnd.choice(RULES[cls])
            sev = policy_severity(g, s, impact, cls)
            rec = sev if rnd.random() > SEV_NOISE else _shift(sev, rnd)
            recent = rnd.random() < (0.9 if cls == "deploy-regression" else 0.12)
            sick = []
            for c in g.callees(s):
                if cls == "dependency" and c == owner_svc:
                    if rnd.random() < 0.9:
                        sick.append(c)
                elif rnd.random() < 0.06:
                    sick.append(c)
            rb = RUNBOOK[cls] if rnd.random() < 0.8 else rnd.choice([r for r in RUNBOOK.values() if r])
            a = Alert(f"AL-{start_id + len(out) + 1:05d}", round(t + j * rnd.uniform(0.2, 3.0), 2), s, rule, metric,
                      f"EP-{seed}-{ep:04d}", cls, label, rec, _owner(g, owner_svc), cls != "noise" and rnd.random() < 0.92,
                      None if cls == "noise" else rb, recent, sorted(sick), impact)
            out.append(a)
    for a in out[:double_label]:
        a.label2 = a.true_class if rnd.random() > LABEL_NOISE else CONFUSE[a.true_class]
    if new_type:
        ledger_callers = g.callers("payments-ledger") or ["payments-ledger"]
        for k in range(new_type):
            t += rnd.expovariate(1 / 180.0)
            impact = rnd.choice((0.0, 0.005, 0.02))
            out.append(Alert(f"AL-N{k + 1:03d}", round(t, 2), "payments-ledger", NEW_RULE[0], NEW_RULE[1],
                             f"EP-NEW-{k + 1:03d}", NEW_CLASS, NEW_CLASS,
                             policy_severity(g, "payments-ledger", impact, NEW_CLASS), _owner(g, "payments-ledger"), True,
                             RUNBOOK[NEW_CLASS], rnd.random() < 0.12, [], impact, None, True))
        _ = ledger_callers
    return out


def history(g: ServiceGraph | None = None, n: int = 3000) -> list[Alert]:
    """Earlier labelled alerts: the precedent store. Same generator, a different seed and earlier ids."""
    return generate(n, seed=1999, g=g, start_id=100000, double_label=0)


# ------------------------------------------------------------------------------------------------ agent
def _rule_feats(a: Alert) -> set[str]:
    toks = set(a.rule.split("_"))
    return {f"rule:{a.rule}", f"metric:{a.metric}"} | {f"tok:{x}" for x in toks}


def features(a: Alert, g: ServiceGraph, enriched: bool) -> set[str]:
    f = _rule_feats(a) | {f"svc:{a.service}", f"pay:{g.nodes[a.service].payments_path}"}
    if enriched:
        f.add("change:recent" if a.recent_change else "change:none")
        f.add("callee:sick" if a.sick_callees else "callee:healthy")
    return f


def _jac(x: set, y: set) -> float:
    return len(x & y) / len(x | y) if x or y else 0.0


class Triage:
    def __init__(self, hist: list[Alert], g: ServiceGraph, *, enriched: bool = True, novelty: bool = True,
                 reroute: bool = True):
        self.g, self.enriched, self.novelty, self.reroute = g, enriched, novelty, reroute
        self.hist = [(features(h, g, enriched), _rule_feats(h), h) for h in hist]
        self.rules = [rf for _, rf, _ in self.hist]

    def classify(self, a: Alert) -> dict:
        f, rf = features(a, self.g, self.enriched), _rule_feats(a)
        novelty = max(_jac(rf, r) for r in {frozenset(x) for x in self.rules})
        sims = sorted(((_jac(f, hf), h) for hf, _, h in self.hist), key=lambda x: -x[0])[:K]
        votes = defaultdict(float)
        for s, h in sims:
            votes[h.label] += s
        tot = sum(votes.values()) or 1.0
        cls, v = max(votes.items(), key=lambda kv: (kv[1], kv[0]))
        out = {"class": cls, "confidence": round(v / tot, 3), "precedent_similarity": round(novelty, 3),
               "precedents": [h.id for _, h in sims[:3]]}
        if self.novelty and novelty < NOVELTY_FLOOR:
            out.update({"class": "no precedent", "confidence": None,
                        "note": f"nearest rule similarity {novelty:.2f} is below the floor {NOVELTY_FLOOR}"})
        return out

    def route(self, a: Alert, cls: str | None = None) -> tuple[str, str]:
        """reroute=True (declared before the first run): any unhealthy dependency moves the page to its owner.
        reroute="classified" (written after the first run, see run-output step B2): only when the alert is
        also classified as a dependency problem."""
        own = _owner(self.g, a.service)
        if self.reroute == "classified" and self.enriched and a.sick_callees:
            cls = cls or self.classify(a)["class"]
            if cls != "dependency":
                if own == "sre-oncall":
                    return own, f"{a.service} has no owner in the Graph; incident commander pool paged"
                return own, f"owner of {a.service}; dependency {a.sick_callees[0]} reads unhealthy, noted, not rerouted"
        if self.reroute and self.enriched and a.sick_callees:
            c = a.sick_callees[0]
            return _owner(self.g, c), f"dependency {c} reads unhealthy; owner {_owner(self.g, c)} paged, {own} copied"
        if own == "sre-oncall":
            return own, f"{a.service} has no owner in the Graph; incident commander pool paged"
        return own, f"owner of {a.service}"

    def triage(self, a: Alert) -> dict:
        c = self.classify(a)
        team, why = self.route(a, c["class"])
        sev = policy_severity(self.g, a.service, a.impact, c["class"] if c["class"] in CLASSES else "error-rate")
        sugg = None
        if c["confidence"] is not None and c["confidence"] >= SUGGEST_FLOOR and RUNBOOK.get(c["class"]):
            sugg = RUNBOOK[c["class"]]
        return {"alert": a.id, **c, "severity": sev, "route": team, "route_reason": why, "suggestion": sugg,
                "enrichment": {"owner": _owner(self.g, a.service), "on_call": self.g.nodes[a.service].on_call,
                               "recent_change": a.recent_change, "sick_dependencies": a.sick_callees,
                               "blast_radius": self.g.dependents_count(a.service)},
                "latency_s": enrichment_latency(a, self.g)}


def enrichment_latency(a: Alert, g: ServiceGraph) -> float:
    """Graph first (it names the dependencies), then changes, memory and one health read per dependency in
    parallel. Simulated; the per-source medians are written in SRC_LAT."""
    rnd = random.Random(f"lat-{a.id}")
    d = lambda s: SRC_LAT[s][0] * math.exp(rnd.gauss(0, SRC_LAT[s][1]))
    health = max([d("health") for _ in g.callees(a.service)] or [0.0])
    return round(d("graph") + max(d("changes"), d("memory"), health) + RECORD_S, 2)


# ------------------------------------------------------------------------------------------------ scoring
def paging_baseline(alerts: list[Alert], g: ServiceGraph) -> list[dict]:
    return [{"alert": a.id, "route": _owner(g, a.service)} for a in alerts]


def clusters(alerts: list[Alert], g: ServiceGraph, window_min: float = 10.0) -> list[list[Alert]]:
    """The clustering baseline: an alert joins an open cluster if it fires within the window of the cluster's
    last alert on the same service or a Graph neighbour; otherwise it opens a new cluster (one page)."""
    open_: list[list[Alert]] = []
    for a in sorted(alerts, key=lambda x: x.t):
        near = set(g.neighbourhood(a.service, 1))
        for c in open_:
            if a.t - c[-1].t <= window_min and any(x.service in near for x in c):
                c.append(a)
                break
        else:
            open_.append([a])
    return open_


def night(a: Alert) -> bool:
    hour = (a.t / 60.0 + 9) % 24        # the fortnight starts at 09:00
    return hour < 8 or hour >= 20


def minutes_to_owner(first_right: bool, a: Alert) -> int:
    return 0 if first_right else HANDOFF_MIN["night" if night(a) else "hours"]


def score(alerts: list[Alert], agent: Triage) -> dict:
    res = [agent.triage(a) for a in alerts]
    n = len(alerts)
    known = [(a, r) for a, r in zip(alerts, res) if not a.new_type]
    agree = sum(r["class"] == a.label for a, r in known)
    sev = sum(r["severity"] == a.severity for a, r in known)
    route = sum(r["route"] == a.owner for a, r in zip(alerts, res))
    sugg = [(a, r) for a, r in known if r["suggestion"]]
    sugg_ok = sum(r["suggestion"] == a.runbook_used for a, r in sugg)
    nop = sum(r["class"] == "no precedent" for a, r in known)
    bands = defaultdict(lambda: [0, 0])
    for a, r in known:
        if r["confidence"] is None:
            continue
        b = min(4, int(r["confidence"] * 5))
        bands[b][0] += 1
        bands[b][1] += r["class"] == a.label
    by_class = {}
    for c in CLASSES:
        xs = [(a, r) for a, r in known if a.label == c]
        if xs:
            by_class[c] = {"n": len(xs), "agree": sum(r["class"] == a.label for a, r in xs)}
    lat = [r["latency_s"] for r in res]
    return {"n": n, "known": len(known), "class_agree": agree, "severity_agree": sev, "route_first_time": route,
            "suggestions": len(sugg), "suggestion_matched_runbook_used": sugg_ok, "no_precedent_on_known": nop,
            "median_enrichment_s": round(statistics.median(lat), 2),
            "p90_enrichment_s": round(sorted(lat)[int(0.9 * len(lat)) - 1], 2),
            "confidence_bands": {f"{b / 5:.1f}-{(b + 1) / 5:.1f}": {"n": v[0], "agree": v[1]}
                                 for b, v in sorted(bands.items())},
            "by_class": by_class, "results": res}


def second_labeller(alerts: list[Alert]) -> dict:
    xs = [a for a in alerts if a.label2 is not None]
    return {"n": len(xs), "agree": sum(a.label == a.label2 for a in xs)}


def paging_compare(alerts: list[Alert], g: ServiceGraph, agent: Triage) -> dict:
    """Pages, right owner first time and minutes to the right owner, for three ways of handling the stream."""
    rows = {}
    base = [(_owner(g, a.service) == a.owner, a) for a in alerts]
    rows["page per alert, alert's owner"] = {"pages": len(alerts), "owner_first_time": sum(x for x, _ in base),
                                             "minutes_to_owner": sum(minutes_to_owner(x, a) for x, a in base)}
    cl = clusters(alerts, g)
    first = [(_owner(g, c[0].service) == c[0].owner, c[0]) for c in cl]
    rows["clustered, first alert's owner"] = {"pages": len(cl), "owner_first_time": sum(x for x, _ in first),
                                              "minutes_to_owner": sum(minutes_to_owner(x, a) for x, a in first)}
    tri = [(agent.route(c[0])[0] == c[0].owner, c[0]) for c in cl]
    rows["clustered, triage agent routes"] = {"pages": len(cl), "owner_first_time": sum(x for x, _ in tri),
                                              "minutes_to_owner": sum(minutes_to_owner(x, a) for x, a in tri)}
    return rows


def new_type_table(new: list[Alert], g: ServiceGraph, hist: list[Alert]) -> dict:
    out = {}
    for name, nov in (("without novelty floor", False), ("with novelty floor 0.5", True)):
        ag = Triage(hist, g, novelty=nov)
        rs = [ag.triage(a) for a in new]
        confs = [r["confidence"] for r in rs if r["confidence"] is not None]
        out[name] = {"n": len(new), "right_class": sum(r["class"] == a.label for a, r in zip(new, rs)),
                     "no_precedent": sum(r["class"] == "no precedent" for r in rs),
                     "classes_assigned": dict(Counter(r["class"] for r in rs).most_common()),
                     "median_confidence": round(statistics.median(confs), 3) if confs else None,
                     "suggestions": sum(bool(r["suggestion"]) for r in rs),
                     "routed_to_owner": sum(r["route"] == a.owner for a, r in zip(new, rs))}
    return out
