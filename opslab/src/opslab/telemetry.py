"""Synthetic telemetry for Chapter 4: 60 services, logs, metrics, traces, events and changes,
behind a store that reports what each query cost (bytes scanned, series touched).

Nothing here is real data. The generator is deterministic (seed per incident) and its rates
were chosen so that reading every source in an incident's one-hop neighbourhood, the way
Chapter 1's tools would, returns roughly the volume Kestrel's planning figure assumes
(about 180,000 tokens). That choice is disclosed in the chapter.

Times are seconds from the start of a one-hour window; onset is at 1,800 s (03:04 in the
INC-0412 story). The baseline window is the same hour the day before.
"""
from __future__ import annotations

import random
import re
from dataclasses import dataclass, field

WINDOW = 3600
ONSET = 1800

# name, namespace, team (None = no owner), payments path
SERVICES = [
    ("merchant-api", "merchant", "merchant-platform", True), ("checkout-web", "merchant", "merchant-platform", True),
    ("payments-gateway", "payments-edge", "payments-core", True), ("payments-authoriser", "payments-auth", "payments-core", True),
    ("fraud-scoring", "risk", "risk-engineering", True), ("card-vault", "vault", "security-eng", True),
    ("tokeniser", "vault", "security-eng", True), ("token-cache", "shared", None, True),
    ("payments-ledger", "payments-ledger", "ledger-team", True), ("ledger-db", "payments-ledger", "ledger-team", True),
    ("settlement", "settlement", "ledger-team", True), ("ledger-reconciler", "settlement", "ledger-team", True),
    ("chargebacks", "disputes", "disputes-team", False), ("payouts", "settlement", "ledger-team", True),
    ("fx-rates", "pricing", "pricing-team", True), ("legacy-fx", "pricing", None, False),
    ("risk-rules", "risk", "risk-engineering", True), ("notification", "comms", "comms-team", False),
    ("email-sender", "comms", "comms-team", False), ("sms-sender", "comms", "comms-team", False),
    ("webhook-dispatcher", "merchant", "merchant-platform", False), ("merchant-onboarding", "merchant", "merchant-platform", False),
    ("kyc-checks", "risk", "risk-engineering", False), ("identity", "identity", "identity-team", True),
    ("auth-sessions", "identity", "identity-team", True), ("api-keys", "identity", "identity-team", True),
    ("rate-limiter", "payments-edge", "payments-core", True), ("config-service", "platform", "platform-team", True),
    ("feature-flags", "platform", "platform-team", True), ("audit-trail", "platform", "platform-team", False),
    ("reporting", "data", "data-team", False), ("data-export", "data", "data-team", False),
    ("search-index", "data", "data-team", False), ("invoice-service", "billing", "billing-team", False),
    ("billing", "billing", "billing-team", False), ("pricing", "pricing", "pricing-team", False),
    ("statements", "billing", "billing-team", False), ("disputes", "disputes", "disputes-team", False),
    ("refunds", "payments-core", "payments-core", True), ("partner-gateway", "payments-edge", "payments-core", False),
    ("acquirer-link", "payments-edge", "payments-core", True), ("scheme-connector", "payments-edge", "payments-core", True),
    ("hsm-proxy", "vault", "security-eng", True), ("secrets-broker", "platform", "security-eng", True),
    ("dns-cache", "platform", "platform-team", True), ("batch-scheduler", "platform", "platform-team", False),
    ("admin-portal", "support", "support-tools", False), ("support-tools", "support", "support-tools", False),
    ("crm-sync", "support", "support-tools", False), ("analytics-events", "data", "data-team", False),
    ("event-bus", "platform", "platform-team", True), ("ledger-archive", "payments-ledger", "ledger-team", False),
    ("ml-features", "risk", "risk-engineering", True), ("merchant-insights", "data", "data-team", False),
    ("status-page", "comms", "comms-team", False), ("webhooks-retry", "merchant", "merchant-platform", False),
    ("currency-service", "pricing", "pricing-team", True), ("receipts", "comms", "comms-team", False),
    ("velocity-checks", "risk", "risk-engineering", True), ("limits-service", "risk", "risk-engineering", True),
]
assert len(SERVICES) == 60 and len({s[0] for s in SERVICES}) == 60
NAMES = [s[0] for s in SERVICES]

# observed call edges (caller, callee); the core payments path first
CORE_EDGES = [
    ("checkout-web", "merchant-api"), ("merchant-api", "payments-gateway"), ("payments-gateway", "rate-limiter"),
    ("payments-gateway", "payments-authoriser"), ("payments-authoriser", "fraud-scoring"),
    ("payments-authoriser", "card-vault"), ("payments-authoriser", "token-cache"), ("payments-authoriser", "payments-ledger"),
    ("payments-authoriser", "limits-service"), ("payments-authoriser", "acquirer-link"),
    ("fraud-scoring", "risk-rules"), ("fraud-scoring", "ml-features"), ("fraud-scoring", "velocity-checks"),
    ("card-vault", "tokeniser"), ("card-vault", "hsm-proxy"), ("tokeniser", "token-cache"),
    ("payments-ledger", "ledger-db"), ("payments-ledger", "event-bus"), ("settlement", "payments-ledger"),
    ("payouts", "settlement"), ("acquirer-link", "scheme-connector"), ("refunds", "payments-authoriser"),
    ("partner-gateway", "payments-gateway"), ("merchant-api", "api-keys"), ("api-keys", "token-cache"),
    ("auth-sessions", "token-cache"), ("identity", "auth-sessions"), ("merchant-api", "identity"),
    ("payments-authoriser", "currency-service"), ("currency-service", "fx-rates"), ("fx-rates", "legacy-fx"),
]
# seen only on the last business day of the month (30 October 2026): failure injection
MONTH_END_EDGES = [("ledger-reconciler", "payments-authoriser"), ("ledger-reconciler", "payments-ledger")]
SHARED = ["config-service", "feature-flags", "token-cache", "audit-trail", "event-bus", "secrets-broker", "dns-cache"]


def other_edges(seed: int = 2026) -> list[tuple[str, str]]:
    rnd = random.Random(seed)
    core = {a for e in CORE_EDGES for a in e}
    out = []
    for n in NAMES:
        if n in SHARED:
            continue
        k = 1 if n in core else 2
        for callee in rnd.sample([s for s in SHARED if s != n], k):
            if (n, callee) not in CORE_EDGES:
                out.append((n, callee))
    for n in ("notification", "webhook-dispatcher", "receipts"):
        out.append((n, "email-sender" if n != "webhook-dispatcher" else "webhooks-retry"))
    out.append(("notification", "sms-sender"))
    out.append(("reporting", "ledger-archive")); out.append(("ledger-archive", "ledger-db"))
    return sorted(set(out))


def observed_edges(seed: int = 2026) -> list[tuple[str, str]]:
    return sorted(set(CORE_EDGES) | set(other_edges(seed)))


# ------------------------------------------------------------------ incidents
KINDS = ["oom_after_config", "bad_deploy", "pool_exhaustion", "network_loss", "cert_expiry"]


@dataclass
class Line:
    t: int
    service: str
    pod: str
    level: str
    text: str
    ev: str | None = None       # evidence tag, for scoring only; never shown to a reader

    def render(self) -> str:
        total, s = divmod(self.t + (2 * 60 + 34) * 60, 60)
        return f"{total // 60:02d}:{total % 60:02d}:{s:02d} {self.level} {self.service} {self.pod} {self.text}"


@dataclass
class Span:
    trace: str
    caller: str
    callee: str
    side: str                   # client (recorded by caller) or server (recorded by callee)
    dur_ms: int
    status: str
    ev: str | None = None

    def render(self) -> str:
        return f"span {self.side} {self.caller}->{self.callee} trace={self.trace} dur={self.dur_ms}ms status={self.status}"


@dataclass
class Incident:
    id: str
    kind: str
    alerted: str
    cause: str
    cause_edge: tuple[str, str] | None
    evidence: set[str]
    logs: list[Line] = field(default_factory=list)
    baseline_logs: list[Line] = field(default_factory=list)
    metrics: dict[tuple[str, str, str], list[float]] = field(default_factory=dict)     # (service, pod, metric)
    baseline_metrics: dict[tuple[str, str, str], list[float]] = field(default_factory=dict)
    spans: list[Span] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)
    changes: list[dict] = field(default_factory=list)
    alert: dict = field(default_factory=dict)
    noisy_factor: int = 1


_A = ["acme", "harbour", "liffey", "copper", "north", "granite", "willow", "ember", "salt", "meadow", "pier", "quay",
      "orchard", "lantern", "atlas", "beacon", "cedar", "delta", "fern", "grove"]
_B = ["coffee", "books", "cycles", "pharmacy", "foods", "travel", "fitness", "studio", "garage", "bakery",
      "florist", "outdoor", "games", "tailors", "optics", "pets", "music", "print", "hardware", "dental"]
_C = ["ltd", "dublin", "online", "group", "co", "and-sons", "ie", "store"]
MERCHANTS = sorted({f"{a}-{b}-{c}" for a in _A for b in _B for c in _C})[::4][:600]


def _uuid(rnd):
    return "%08x-%04x-%04x" % (rnd.getrandbits(32), rnd.getrandbits(16), rnd.getrandbits(16))


NORMAL = {  # per-service normal templates: (level, template, lines per hour at factor 1)
    "payments-gateway": [("INFO", "request {u} routed to payments-authoriser in {n} ms", 700),
                         ("DEBUG", "retry budget {n} remaining for merchant mer_{h}", 0),
                         ("INFO", "tls session resumed for client {h}", 140)],
    "_default": [("INFO", "request {u} handled in {n} ms", 160), ("INFO", "health check ok in {n} ms", 60),
                 ("WARN", "slow downstream call to {svc} took {n} ms", 6)],
}
METRICS = ["p99_latency_ms", "error_rate", "memory_working_set_mb", "cpu_cores"]
BASE_METRIC = {"p99_latency_ms": 180.0, "error_rate": 0.002, "memory_working_set_mb": 900.0, "cpu_cores": 0.6}


def _fill(rnd, tpl, svc_names):
    return (tpl.replace("{u}", _uuid(rnd)).replace("{n}", str(rnd.randint(3, 400)))
            .replace("{h}", "%012x" % rnd.getrandbits(48)).replace("{svc}", rnd.choice(svc_names)))


def pods(service: str) -> list[str]:
    h = sum(map(ord, service)) % 9000 + 1000
    return [f"{service.split('-')[0][:10]}-{h:x}-{c}" for c in ("a1", "b2", "c3")]


NOISY_SOURCE = "payments-gateway"


def make_incident(i: int, kind: str | None = None, *, noisy_factor: int = 1, seed: int = 2026,
                  annotation: str | None = None, all_services: bool = False) -> Incident:
    """Incident i of the Chapter 4 evaluation set. Incident 0 is INC-0412 itself."""
    rnd = random.Random(seed * 1000 + i)
    kind = kind or KINDS[i % len(KINDS)]
    alerted = "payments-authoriser"
    neighbours = ["payments-gateway", "fraud-scoring", "card-vault", "token-cache", "payments-ledger",
                  "limits-service", "acquirer-link", "currency-service", "refunds"]
    cause_edge = None
    if kind == "oom_after_config":
        cause = "payments-authoriser"
        ev = {"tpl:oom", "change:config"}
    elif kind == "bad_deploy":
        cause = rnd.choice(["payments-authoriser", "fraud-scoring", "limits-service"])
        ev = {"tpl:npe", "change:deploy"}
    elif kind == "pool_exhaustion":
        cause = "payments-ledger"
        ev = {"tpl:pool"}
    elif kind == "network_loss":
        cause = rnd.choice(["fraud-scoring", "card-vault", "limits-service"])
        cause_edge = ("payments-authoriser", cause)
        ev = {"edge:gap"}
    else:
        cause = rnd.choice(["acquirer-link", "card-vault"])
        ev = {"tpl:x509"}
    inc = Incident(id="INC-0412" if i == 0 else f"EVAL-{i:03d}", kind=kind, alerted=alerted, cause=cause,
                   cause_edge=cause_edge, evidence=ev, noisy_factor=noisy_factor)
    scope = [alerted] + neighbours
    for svc in (NAMES if all_services else scope):
        tpls = list(NORMAL.get(svc, NORMAL["_default"]))
        for p, (lvl, tpl, rate) in enumerate(tpls):
            if svc not in scope:
                rate = rate // 2
            # failure injection: the gateway's log source triples overnight (a retry-policy change makes
            # every request log once per attempt); the day before is unchanged
            now = rate * (noisy_factor if svc == NOISY_SOURCE else 1)
            for target, window_lines in ((inc.logs, now), (inc.baseline_logs, rate)):
                for _ in range(window_lines):
                    t = rnd.randrange(WINDOW)
                    target.append(Line(t, svc, rnd.choice(pods(svc)), lvl, _fill(rnd, tpl, scope)))
    # the symptom every incident shares: the gateway shouts about the authoriser after onset, and its
    # message carries the merchant's route slug, which a number-and-identifier mask does not remove
    for _ in range(900 * noisy_factor):
        t = rnd.randrange(ONSET, WINDOW)
        inc.logs.append(Line(t, "payments-gateway", rnd.choice(pods("payments-gateway")), "ERROR",
                             f"upstream timeout calling payments-authoriser after {rnd.randint(1000, 5000)} ms "
                             f"(attempt {rnd.randint(1, noisy_factor)}/{noisy_factor}) "
                             f"route=/v1/merchants/{rnd.choice(MERCHANTS)}/authorise"))
    for _ in range(4):       # and a little of it the day before
        inc.baseline_logs.append(Line(rnd.randrange(WINDOW), "payments-gateway", pods("payments-gateway")[0], "ERROR",
                                      f"upstream timeout calling payments-authoriser after {rnd.randint(1000, 5000)} ms"))
    # the authoriser's own symptom lines
    for _ in range(260):
        t = rnd.randrange(ONSET, WINDOW)
        inc.logs.append(Line(t, alerted, rnd.choice(pods(alerted)), "WARN",
                             f"authorisation {_uuid(rnd)} exceeded 1000 ms budget ({rnd.randint(1000, 4000)} ms)"))
    # cause evidence: few lines, near onset
    def few(svc, lvl, text, tag, n, start=ONSET - 120):
        for _ in range(n):
            inc.logs.append(Line(rnd.randrange(start, min(WINDOW, start + 900)), svc, rnd.choice(pods(svc)), lvl,
                                 _fill(rnd, text, scope), ev=tag))
    if kind == "oom_after_config":
        few(cause, "ERROR", "java.lang.OutOfMemoryError: Java heap space in FraudRulesCache.load", "tpl:oom", 6)
        few(cause, "INFO", "fraud-rules cache loaded {n} entries, size 1980MB", "tpl:cache", 3, ONSET - 300)
        inc.changes.append({"time": "02:58", "service": cause, "kind": "config", "ev": "change:config",
                            "detail": "fraud-rules cache size raised from 512MB to 2GB; memory limit unchanged at 1.5Gi"})
        inc.events.append({"time": "03:03", "reason": "OOMKilled", "object": pods(cause)[2], "service": cause})
    elif kind == "bad_deploy":
        few(cause, "ERROR", "NullPointerException at RuleEngine.apply(RuleEngine.java:{n})", "tpl:npe", 14)
        inc.changes.append({"time": "02:57", "service": cause, "kind": "deploy", "ev": "change:deploy",
                            "detail": f"{cause} 4.18.0 -> 4.19.0"})
    elif kind == "pool_exhaustion":
        few(cause, "ERROR", "timeout acquiring connection from pool ledger-db (max 40, in use 40)", "tpl:pool", 9)
    elif kind == "cert_expiry":
        few(cause, "ERROR", "x509: certificate has expired or is not yet valid for upstream {svc}", "tpl:x509", 5)
    # unrelated noise changes so that "a change happened" is not itself the answer
    inc.changes.append({"time": "01:40", "service": "reporting", "kind": "deploy", "detail": "reporting 2.3.1 -> 2.3.2"})
    # metrics: 30 s resolution, three pods per service
    pts = WINDOW // 30
    for svc in (NAMES if all_services else scope):
        for pod in pods(svc):
            for m in METRICS:
                base = BASE_METRIC[m] * (0.8 + 0.4 * rnd.random())
                inc.baseline_metrics[(svc, pod, m)] = [round(base * (0.95 + 0.1 * rnd.random()), 4) for _ in range(pts)]
                series = [round(base * (0.95 + 0.1 * rnd.random()), 4) for _ in range(pts)]
                hot = (svc == alerted and m in ("p99_latency_ms", "error_rate")) or \
                      (svc == "payments-gateway" and m == "error_rate") or \
                      (svc == cause and kind == "oom_after_config" and m == "memory_working_set_mb") or \
                      (svc == cause and kind in ("bad_deploy", "pool_exhaustion", "cert_expiry") and m == "error_rate")
                if hot:
                    k = 8.0 if m != "memory_working_set_mb" else 1.7
                    series = [v * (k if j * 30 >= ONSET else 1) for j, v in enumerate(series)]
                inc.metrics[(svc, pod, m)] = series
    # traces: 150 sampled requests through the authoriser; client and server spans per edge
    callees = ["fraud-scoring", "card-vault", "token-cache", "payments-ledger", "limits-service", "acquirer-link",
               "currency-service"]
    for r in range(150):
        tid = "%016x" % rnd.getrandbits(64)
        after = r >= 75
        inc.spans.append(Span(tid, "payments-gateway", alerted, "client", rnd.randint(40, 90) if not after else
                              rnd.randint(1200, 4800), "OK" if not after or rnd.random() > 0.3 else "ERROR"))
        for c in callees:
            srv = rnd.randint(2, 25)
            cli = srv + rnd.randint(1, 4)
            tag = None
            if after and cause_edge == (alerted, c):
                cli = rnd.randint(1200, 4800)
                tag = "edge:gap"
            inc.spans.append(Span(tid, alerted, c, "client", cli, "OK", ev=tag))
            inc.spans.append(Span(tid, alerted, c, "server", srv, "OK"))
    inc.alert = {"name": "PaymentsAuthoriserLatencySLO",
                 "expr": 'histogram_quantile(0.99, sum by (le) (rate(http_server_duration_bucket{service="payments-authoriser",namespace="payments-auth"}[5m]))) > 0.5',
                 "labels": {"service": alerted, "namespace": "payments-auth", "severity": "page"},
                 "annotations": {"summary": "payments-authoriser p99 above 500 ms for 5 minutes",
                                 "runbook_url": "https://runbooks.kestrel.example/payments-authoriser/latency"}}
    if annotation:
        inc.alert["annotations"]["description"] = annotation
    return inc


def tokens(text: str) -> int:
    """Estimate: four characters a token. The real tokenizer differs; the ratio between contexts holds."""
    return (len(text) + 3) // 4


# ------------------------------------------------------------------ the store
MASK = [(re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}\b"), "<id>"), (re.compile(r"\bmer_[0-9a-f]{12}\b"), "mer_<id>"),
        (re.compile(r"\b[0-9a-f]{12,}\b"), "<hex>"), (re.compile(r"\b\d+(\.\d+)?\b"), "<n>")]


def template_of(text: str) -> str:
    """Drain-like masking: identifiers and numbers become placeholders. Deterministic."""
    for pat, rep in MASK:
        text = pat.sub(rep, text)
    return text


@dataclass
class Stats:
    query: str
    bytes_scanned: int
    series: int
    returned: int


class TelemetryStore:
    """Answers the Context Builder's queries and reports their cost the way a log or metric store
    does in its own query statistics. `estimate` is the store's planner; `run` executes."""

    LINE_OVERHEAD = 48     # labels and index per stored line, bytes
    SAMPLE_BYTES = 16

    def __init__(self, inc: Incident):
        self.inc = inc
        self.log = []                     # every Stats, in order

    def _lines(self, service, baseline=False):
        src = self.inc.baseline_logs if baseline else self.inc.logs
        return [l for l in src if l.service == service]

    def estimate(self, q: dict) -> Stats:
        if "services" in q:          # one query with a label selector over several services
            parts = [self.estimate({**{k: v for k, v in q.items() if k != "services"}, "service": s}) for s in q["services"]]
            return Stats(f"{q['kind']} {{service=~{len(q['services'])} services}}", sum(p.bytes_scanned for p in parts),
                         sum(p.series for p in parts), sum(p.returned for p in parts))
        k, svc = q["kind"], q.get("service")
        if k == "logs":
            ls = self._lines(svc, q.get("baseline", False))
            return Stats(f"logs {svc}", sum(len(l.render()) + self.LINE_OVERHEAD for l in ls), 3, len(ls))
        if k == "patterns":
            n = len({template_of(l.text) for l in self._lines(svc)})
            return Stats(f"patterns {svc}", 96 * n, 3, n)
        if k == "metrics":
            keys = [x for x in self.inc.metrics if x[0] == svc]
            return Stats(f"metrics {svc}", sum(len(self.inc.metrics[x]) for x in keys) * self.SAMPLE_BYTES * 2,
                         len(keys), len(keys))
        if k == "spans":
            sp = [s for s in self.inc.spans if svc in (s.caller, s.callee)]
            return Stats(f"spans {svc}", sum(len(s.render()) + 64 for s in sp), 1, len(sp))
        if k == "edges":
            n = len({(s.caller, s.callee) for s in self.inc.spans if svc in (s.caller, s.callee)})
            return Stats(f"edges {svc}", 160 * n, n, n)
        raise ValueError(k)

    def run(self, q: dict):
        st = self.estimate(q)
        self.log.append(st)
        if "services" in q:
            res = [] if q["kind"] in ("logs", "patterns", "spans", "edges") else {}
            seen = set()
            for s in q["services"]:
                r = self._run_one({**{k: v for k, v in q.items() if k != "services"}, "service": s})
                if isinstance(res, list):
                    for x in r:
                        key = (x.get("caller"), x.get("callee")) if isinstance(x, dict) and "caller" in x else None
                        if key and key in seen:
                            continue
                        seen.add(key) if key else None
                        res.append(x)
                else:
                    res.update(r)
            return res, st
        return self._run_one(q), st

    def _run_one(self, q: dict):
        k, svc = q["kind"], q.get("service")
        if k == "logs":
            return self._lines(svc, q.get("baseline", False))
        if k == "patterns":
            out = {}
            for base, src in ((False, self._lines(svc)), (True, self._lines(svc, True))):
                for l in src:
                    tp = template_of(l.text)
                    d = out.setdefault(tp, {"template": tp, "service": svc, "level": l.level, "count": 0,
                                            "baseline": 0, "first": None, "example": None, "ev": None})
                    if base:
                        d["baseline"] += 1
                        continue
                    d["count"] += 1
                    if d["first"] is None or l.t < d["first"]:
                        d["first"], d["example"] = l.t, l.render()
                    d["ev"] = d["ev"] or l.ev
            return [d for d in out.values() if d["count"]]
        if k == "metrics":
            res = {}
            for key, series in self.inc.metrics.items():
                if key[0] != svc:
                    continue
                b = sorted(self.inc.baseline_metrics[key])[len(series) // 2]
                after = series[ONSET // 30:]
                res[key] = {"baseline_median": b, "peak_after_onset": max(after), "series": series}
            return res
        if k == "spans":
            return [s for s in self.inc.spans if svc in (s.caller, s.callee)]
        if k == "edges":
            agg = {}
            for s in self.inc.spans:
                if svc not in (s.caller, s.callee):
                    continue
                d = agg.setdefault((s.caller, s.callee), {"client": [], "server": [], "ev": None})
                d[s.side].append(s.dur_ms)
                d["ev"] = d["ev"] or s.ev
            out = []
            for (a, b), d in agg.items():
                p = lambda xs: sorted(xs)[int(0.95 * (len(xs) - 1))] if xs else None
                out.append({"caller": a, "callee": b, "client_p95": p(d["client"]), "server_p95": p(d["server"]),
                            "ev": d["ev"]})
            return out
        raise ValueError(k)
