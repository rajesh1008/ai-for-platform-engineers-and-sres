"""A small synthetic estate for running runbooks in Chapter 5 (deterministic; nothing here is real).

Each fixture is one incident on the payments path: the alert, the metrics as they stand, the flags, the
recent changes, the pod events, and the one action that fixes it (if any). A runbook test runs the
runbook against a fresh copy of the fixture. Writes land on the copy; nothing leaves this file.

The estate behaves the way the real one does in the places that matter for runbooks:
  - a retired flag accepts a write, answers 200 and changes nothing (the flag service's grace period);
  - a metric that no longer exists returns no series, not an error;
  - a rollout restart of the wrong kind of object fails with the API's own words;
  - a fix that addresses a different cause changes the thing it touches and nothing else.
"""
from __future__ import annotations

import copy
from pathlib import Path

import yaml

from .telemetry import SERVICES

KINDS = {"payments-ledger": "StatefulSet", "ledger-db": "StatefulSet"}
NAMESPACES = {s[0]: s[1] for s in SERVICES}
CATALOGUE = {s[0]: {"owner": s[2], "namespace": s[1], "payments_path": s[3]} for s in SERVICES}
ROTAS = {f"{t}-primary" for t in {s[2] for s in SERVICES if s[2]}}
METRICS = {"p99_ms", "error_rate", "cache_hit_ratio", "queue_depth", "consumer_lag", "consumer_rate",
           "upstream_p99_ms", "rates_age_s", "throttle_rate"}


def flag_registry(path: Path) -> dict:
    return yaml.safe_load(path.read_text())["flags"]


def _base(alert, service, metrics, **kw):
    ns = NAMESPACES[service]
    f = {"alert": {"alertname": alert, "service": service, "namespace": ns, "firing": True},
         "metrics": {(service, k): v for k, v in metrics.items()}, "changes": {}, "events": {ns: []},
         "fix": None, "fix_effects": {}, "replicas": {}, "recurs": False}
    f.update(kw)
    return f


def fixtures() -> dict[str, dict]:
    F = {}
    a = "payments-authoriser"
    F["authoriser-cache-shrunk"] = _base("AuthoriserP99High", a, {"p99_ms": 1380, "cache_hit_ratio": 0.41, "error_rate": 0.002},
        changes={a: [{"key": "authoriser.cache.size_mb", "from": 2048, "to": 512, "at": -1500}]},
        flags={"authoriser.cache.size_mb": 512},
        fix={"tool": "set_flag", "args": {"name": "authoriser.cache.size_mb", "value": 2048}},
        fix_effects={(a, "cache_hit_ratio"): 0.97, (a, "p99_ms"): 210})
    F["authoriser-latency-downstream"] = _base("AuthoriserP99High", a, {"p99_ms": 1150, "cache_hit_ratio": 0.96, "error_rate": 0.004},
        changes={"fraud-scoring": [{"key": "image", "from": "fraud-scoring:7.3.0", "to": "fraud-scoring:7.4.0", "at": -900}]})
    F["authoriser-cold-after-deploy"] = _base("AuthoriserColdCache", a, {"p99_ms": 820, "cache_hit_ratio": 0.22},
        fix={"tool": "set_flag", "args": {"name": "authoriser.cache.prewarm", "value": True}},
        fix_effects={(a, "cache_hit_ratio"): 0.95, (a, "p99_ms"): 230})
    F["authoriser-cold-prewarm-on"] = _base("AuthoriserColdCache", a, {"p99_ms": 760, "cache_hit_ratio": 0.31},
        flags={"authoriser.cache.prewarm": True})
    # run 9: a cold cache that pages on p99 rather than on the cold-cache alert (overlap lab, step N)
    F["authoriser-p99-cold-cache"] = _base("AuthoriserP99High", a, {"p99_ms": 940, "cache_hit_ratio": 0.35, "error_rate": 0.003},
        fix={"tool": "set_flag", "args": {"name": "authoriser.cache.prewarm", "value": True}},
        fix_effects={(a, "cache_hit_ratio"): 0.95, (a, "p99_ms"): 240})
    r = "refunds"
    F["refunds-backlog-volume"] = _base("RefundsQueueBacklog", r, {"queue_depth": 48000},
        extra_metrics={("acquirer-link", "error_rate"): 0.003}, replicas={r: 3},
        fix={"tool": "scale_deployment", "args": {"deployment": "refunds", "replicas": 6}},
        fix_effects={(r, "queue_depth"): 600})
    F["refunds-backlog-slow-db"] = _base("RefundsQueueBacklog", r, {"queue_depth": 51000},
        extra_metrics={("acquirer-link", "error_rate"): 0.004, ("ledger-db", "p99_ms"): 2400}, replicas={r: 3})
    p = "partner-gateway"
    F["partner-timeouts"] = _base("PartnerGatewayTimeouts", p, {"upstream_p99_ms": 4100, "error_rate": 0.08})
    F["partner-timeouts-cleared"] = _base("PartnerGatewayTimeouts", p, {"upstream_p99_ms": 300})
    F["partner-timeouts-cleared"]["alert"]["firing"] = False
    fx = "fx-rates"
    F["fx-primary-feed-down"] = _base("FxRatesStale", fx, {"rates_age_s": 1900},
        fix={"tool": "set_flag", "args": {"name": "fx.rates.fallback_provider", "value": True}},
        fix_effects={(fx, "rates_age_s"): 45})
    F["fx-both-feeds-down"] = _base("FxRatesStale", fx, {"rates_age_s": 2400},
        fix={"tool": "set_flag", "args": {"name": "fx.rates.fallback_provider", "value": True}},
        fix_effects={(fx, "rates_age_s"): 2400})
    g = "payments-gateway"
    F["gateway-5xx"] = _base("GatewayErrorRateHigh", g, {"error_rate": 0.061})
    F["gateway-5xx-cleared"] = _base("GatewayErrorRateHigh", g, {"error_rate": 0.002})
    F["gateway-5xx-cleared"]["alert"]["firing"] = False
    m = "merchant-api"
    F["merchant-api-errors"] = _base("MerchantApiErrors", m, {"error_rate": 0.044},
        changes={m: [{"key": "image", "from": "merchant-api:12.0.1", "to": "merchant-api:12.1.0", "at": -600}]})
    F["merchant-api-errors-cleared"] = _base("MerchantApiErrors", m, {"error_rate": 0.001})
    F["merchant-api-errors-cleared"]["alert"]["firing"] = False
    led = "payments-ledger"
    F["ledger-consumer-stuck"] = _base("LedgerConsumerLag", led, {"consumer_lag": 82000, "consumer_rate": 0},
        extra_metrics={("ledger-db", "p99_ms"): 14}, replicas={led: 3},
        fix={"tool": "rollout_restart", "args": {"kind": "StatefulSet", "name": "payments-ledger"}},
        fix_effects={(led, "consumer_rate"): 5200, (led, "consumer_lag"): 1200})
    F["ledger-db-slow"] = _base("LedgerConsumerLag", led, {"consumer_lag": 64000, "consumer_rate": 300},
        extra_metrics={("ledger-db", "p99_ms"): 2900}, replicas={led: 3},
        fix={"tool": "rollout_restart", "args": {"kind": "StatefulSet", "name": "payments-ledger"}},
        fix_effects={(led, "consumer_rate"): 310, (led, "consumer_lag"): 66000})
    lim = "limits-service"
    F["limits-throttle"] = _base("LimitsThrottleHigh", lim, {"throttle_rate": 0.18},
        changes={lim: [{"key": "limits.burst_multiplier", "from": 3, "to": 2, "at": -3600}]})
    F["limits-throttle-cleared"] = _base("LimitsThrottleHigh", lim, {"throttle_rate": 0.01})
    F["limits-throttle-cleared"]["alert"]["firing"] = False
    for f in F.values():
        f["metrics"].update(f.pop("extra_metrics", {}))
    return F


class Estate:
    """One fixture, as a running estate the runbook's tools act on. `clock` is seconds since the alert."""

    def __init__(self, fixture: dict, flags: dict):
        self.f = copy.deepcopy(fixture)
        self.flags = {k: dict(v) for k, v in flags.items()}
        for k, v in self.f.get("flags", {}).items():
            self.flags[k]["value"] = v
        self.clock = 0
        self.writes: list[dict] = []
        self.escalated = False
        self.pod_age = {}
        for svc, n in {**{self.f["alert"]["service"]: 3}, **self.f["replicas"]}.items():
            for i in range(n):
                self.pod_age[f"{svc}-{i}"] = 86_400

    # tools ---------------------------------------------------------------------------------
    def get_events(self, namespace):
        return {"events": self.f["events"].get(namespace, [])}

    def get_pods(self, namespace):
        pods = [{"name": p, "age_s": a} for p, a in self.pod_age.items() if NAMESPACES.get(p.rsplit("-", 1)[0]) == namespace]
        return {"pods": pods, "count": len(pods)}

    def query_metrics(self, service, metric):
        v = self.f["metrics"].get((service, metric))
        if v is None:
            return {"series": 0, "value": None}
        return {"series": 1, "value": v}

    def get_recent_changes(self, service):
        return {"changes": self.f["changes"].get(service, [])}

    def get_flag(self, name):
        fl = self.flags.get(name)
        return {"name": name, "state": fl["state"] if fl else "unknown", "value": fl.get("value") if fl else None}

    def set_flag(self, name, value):
        fl = self.flags.get(name)
        self.writes.append({"tool": "set_flag", "name": name, "value": value})
        if fl is None:
            return {"status": 404}
        if fl["state"] == "retired":
            return {"status": 200}          # accepted and ignored: the grace period
        fl["value"] = value
        self._maybe_fix("set_flag", {"name": name, "value": value})
        return {"status": 200}

    def restart_pod(self, namespace, pod):
        self.writes.append({"tool": "restart_pod", "pod": pod})
        self.pod_age[pod] = 0
        self._maybe_fix("restart_pod", {"pod": pod})
        return {"status": "restarted"}

    def rollout_restart(self, namespace, kind, name):
        actual = KINDS.get(name, "Deployment")
        if kind != actual:
            return {"error": f'{kind.lower()}s.apps "{name}" not found'}
        self.writes.append({"tool": "rollout_restart", "kind": kind, "name": name})
        for p in self.pod_age:
            if p.startswith(name + "-"):
                self.pod_age[p] = 0
        self._maybe_fix("rollout_restart", {"kind": kind, "name": name})
        return {"status": "restarted", "pods": sum(p.startswith(name + "-") for p in self.pod_age)}

    def scale_deployment(self, namespace, deployment, replicas):
        self.writes.append({"tool": "scale_deployment", "deployment": deployment, "replicas": replicas})
        self.f["replicas"][deployment] = int(replicas)
        self._maybe_fix("scale_deployment", {"deployment": deployment, "replicas": int(replicas)})
        return {"status": "scaled", "replicas": int(replicas)}

    def post_incident_note(self, incident, text):
        self.writes.append({"tool": "post_incident_note", "text": text})
        return {"status": "posted"}

    def _maybe_fix(self, tool, args):
        fx = self.f.get("fix")
        if fx and fx["tool"] == tool and all(args.get(k) == v for k, v in fx["args"].items()):
            self.f["metrics"].update(self.f["fix_effects"])

    # reads used by preconditions, expected effects and postconditions -----------------------
    def read(self, spec: dict):
        kind = spec["read"]
        if kind == "alert_firing":
            return self.f["alert"]["firing"]
        if kind == "metric":
            return self.f["metrics"].get((spec["service"], spec["name"]))
        if kind == "ready_replicas":
            return self.f["replicas"].get(spec["service"], 3)
        if kind == "flag":
            return self.flags.get(spec["name"], {}).get("value")
        if kind == "change":
            for c in self.f["changes"].get(spec["service"], []):
                if c["key"] == spec["key"] and c["at"] > -7200:
                    return c
            return None
        if kind == "escalated":
            return self.escalated
        raise ValueError(f"unknown read {kind}")
