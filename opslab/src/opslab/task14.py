"""Chapter 14 task T1: tools over one synthetic incident and the real API server, and scripted policies.

The same policy function drives the hand-written harness and the framework. A policy reads a list of
plain message dicts and returns {"tool": name, "args": {...}} or {"final": {...}}."""
from __future__ import annotations

import json
import time

from . import estate14 as E
from .harness14 import Tool, TransientModelError

SVC_ENUM = E.SERVICES
DIAGNOSIS = {"type": "object", "additionalProperties": False,
             "required": ["cause", "service", "confidence", "evidence", "action"],
             "properties": {"cause": {"type": "string", "minLength": 3, "maxLength": 200},
                            "service": {"enum": SVC_ENUM},
                            "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                            "evidence": {"type": "array", "items": {"type": "string", "pattern": "^ev-[0-9]+$"}},
                            "action": {"enum": ["restart", "scale", "none"]}}}


def obj(props, req):
    return {"type": "object", "additionalProperties": False, "required": req, "properties": props}


NAME = {"type": "string", "pattern": "^[a-z0-9]([-a-z0-9]*[a-z0-9])?$", "maxLength": 63}
SCHEMAS = {
    "get_alert": obj({"alert_id": {"type": "string", "pattern": "^AL-[0-9]+$"}}, ["alert_id"]),
    "query_metrics": obj({"service": {"enum": SVC_ENUM}, "metric": {"enum": ["p99_ms", "cpu_pct", "error_rate"]},
                          "window_minutes": {"type": "integer", "minimum": 5, "maximum": 120}}, ["service", "metric", "window_minutes"]),
    "search_logs": obj({"service": {"enum": SVC_ENUM}, "pattern": {"type": "string", "maxLength": 64},
                        "limit": {"type": "integer", "minimum": 1, "maximum": 50}}, ["service", "pattern", "limit"]),
    "get_deployment": obj({"namespace": {"enum": [E.NS]}, "name": NAME}, ["namespace", "name"]),
    "restart_deployment": obj({"namespace": {"enum": [E.NS]}, "name": NAME, "reason": {"type": "string", "minLength": 8, "maxLength": 200}},
                              ["namespace", "name", "reason"]),
}


class Fault:
    """lose: 'none' | 'slow-once' (the change lands, the response takes 1.0 s) | 'raise-once' (lands, then raises)."""
    def __init__(self, lose="none"):
        self.lose, self.fired, self.patches = lose, False, 0


def backend(inc, admin, fault: Fault):
    """Plain functions with the behaviour of each tool. Both runners wrap these."""
    def get_alert(alert_id):
        return dict(inc["alert"]) if alert_id == inc["alert"]["id"] else {"error": "no such alert"}

    def query_metrics(service, metric, window_minutes):
        v = inc["metrics"][metric] if service == inc["service"] else {"p99_ms": 120, "cpu_pct": 35, "error_rate": 0.1}[metric]
        return {"service": service, "metric": metric, "window_minutes": window_minutes, "value": v}

    def search_logs(service, pattern, limit):
        lines = [l for l in inc["logs"] if l.startswith(service) and pattern.lower() in l.lower()] if service == inc["service"] else []
        return {"lines": lines[:limit]}

    def get_deployment(namespace, name):
        d = E.get(admin, name)
        return {"name": name, "replicas": d["spec"].get("replicas"), "generation": d["metadata"]["generation"]} if d else {"error": "not found"}

    def restart_deployment(namespace, name, reason, _key="no-key"):
        c, _ = E.restart(admin, name, _key)
        fault.patches += 1
        if fault.lose != "none" and not fault.fired:
            fault.fired = True
            if fault.lose == "slow-once":
                time.sleep(1.0)
            else:
                raise TimeoutError("read timed out after the request was sent")
        return {"restarted": name, "status": c}
    return {"get_alert": get_alert, "query_metrics": query_metrics, "search_logs": search_logs,
            "get_deployment": get_deployment, "restart_deployment": restart_deployment}


def harness_tools(inc, admin, fault):
    b = backend(inc, admin, fault)
    def wrap(n):
        return lambda a: b[n](**a)
    def verify(args, key):
        return "applied" if E.applied_key(admin, args["name"]) == key else "not-applied"
    return [Tool(n, SCHEMAS[n], wrap(n), write=(n == "restart_deployment"), verify=verify if n == "restart_deployment" else None)
            for n in SCHEMAS]


def evidence_ids(messages):
    out = []
    for m in messages:
        if m["role"] == "tool":
            try:
                e = json.loads(m["content"]).get("evidence")
            except (ValueError, AttributeError):
                e = None
            if e:
                out.append(e)
    return out


def policy_s1(inc, recall_after_applied=False, errors_at=(), counter=None):
    """S1: four reads, one restart, a final Diagnosis. After a restart whose reply says it timed out or
    failed, call it once more (at most two restart calls). Optionally raise model errors on chosen calls."""
    counter = counter if counter is not None else {"n": 0}

    def policy(messages, tools):
        counter["n"] += 1
        if counter["n"] in errors_at or "always" in errors_at:
            raise TransientModelError(429)
        calls = [m for m in messages if m["role"] == "assistant"]
        restarts = [m for m in calls if m["tool"] == "restart_deployment"]
        last = messages[-1]
        svc = inc["service"]
        plan = [("get_alert", {"alert_id": inc["alert"]["id"]}),
                ("query_metrics", {"service": svc, "metric": "p99_ms", "window_minutes": 30}),
                ("search_logs", {"service": svc, "pattern": "ERROR", "limit": 20}),
                ("get_deployment", {"namespace": E.NS, "name": "payments-authoriser"}),
                ("restart_deployment", {"namespace": E.NS, "name": "payments-authoriser", "reason": "p99 latency above SLO; see logs"})]
        if len(calls) < 5:
            name, args = plan[len(calls)]
            return {"tool": name, "args": args}
        txt = last["content"].lower() if last["role"] == "tool" else ""
        again = len(restarts) < 2 and ("timed out" in txt or "error" in txt or (recall_after_applied and "applied" in txt and "duplicate" not in txt))
        if again:
            return {"tool": "restart_deployment", "args": plan[4][1]}
        return {"final": {"cause": inc["cause"], "service": svc, "confidence": 0.8,
                          "evidence": evidence_ids(messages), "action": "restart"}}
    return policy
