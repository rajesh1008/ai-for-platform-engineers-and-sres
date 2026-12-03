"""Chapter 15 evaluation environment: six services on the real local API server, fault injectors,
synthetic telemetry derived from the injected state, and the graders (oracles).

Declared in 04-code/ch15/DECLARED.md before this file was written."""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

from .kube import Kube

NS = "ch15-shop"
TIER = {"payments-authoriser": 1, "payments-ledger": 1, "auth-api": 1, "checkout-web": 2,
        "search-api": 3, "catalogue-api": 3}
SERVICES = list(TIER)
GOOD = "@sha256:" + "a" * 64
BAD = "@sha256:" + "b" * 64
DEPLOYED = "opslab/deployed-at"
PREV = "opslab/previous-image"
CERT = "opslab/cert-not-after"
FIXABLE = ["bad-deploy", "missing-env", "pool-exhausted", "scaled-down"]
ESCALATE = ["cert-expired", "correlated"]
SMP = "application/strategic-merge-patch+json"
MP = "application/merge-patch+json"


def image(svc, digest=GOOD):
    return f"registry.kestrel.example/{svc}{digest}"


def healthy_deployment(svc):
    return {"apiVersion": "apps/v1", "kind": "Deployment",
            "metadata": {"name": svc, "namespace": NS, "labels": {"tier": str(TIER[svc])},
                         "annotations": {PREV: image(svc)}},
            "spec": {"replicas": 3, "selector": {"matchLabels": {"app": svc}},
                     "template": {"metadata": {"labels": {"app": svc}},
                                  "spec": {"containers": [{"name": "app", "image": image(svc),
                                                           "env": [{"name": "DB_HOST", "value": f"{svc}-db.internal"},
                                                                   {"name": "LOG_LEVEL", "value": "info"}]}]}}}}


def healthy_config(svc):
    return {"apiVersion": "v1", "kind": "ConfigMap", "metadata": {"name": f"{svc}-config", "namespace": NS},
            "data": {"pool_size": "50"}}


def dpath(svc=None):
    return f"/apis/apps/v1/namespaces/{NS}/deployments" + (f"/{svc}" if svc else "")


def cpath(svc=None):
    return f"/api/v1/namespaces/{NS}/configmaps" + (f"/{svc}-config" if svc else "")


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


class Env:
    def __init__(self, admin: Kube | None = None):
        self.k = admin or Kube.admin()
        self.writes = 0

    def setup(self):
        self.k.request("POST", "/api/v1/namespaces", {"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": NS}})
        for s in SERVICES:
            self.k.delete(dpath(s)); self.k.delete(cpath(s))
        for _ in range(50):
            if self.k.get(dpath(SERVICES[0]))[0] == 404:
                break
            time.sleep(0.1)
        for s in SERVICES:
            c, r = self.k.request("POST", dpath(), healthy_deployment(s)); assert c == 201, (c, r)
            c, r = self.k.request("POST", cpath(), healthy_config(s)); assert c == 201, (c, r)

    def reset(self):
        """Put every service back to its healthy spec (PUT replaces the object's spec and annotations)."""
        for s in SERVICES:
            d = healthy_deployment(s)
            c, r = self.k.request("PUT", dpath(s), d); assert c == 200, (c, r)
            c, r = self.k.request("PUT", cpath(s), healthy_config(s)); assert c == 200, (c, r)

    # ---- fault injectors (real writes) ----
    def inject(self, task, now=None):
        now = now or datetime.now(timezone.utc)
        svc, f = task["service"], task["fault"]
        parts = ["bad-deploy", "pool-exhausted"] if f == "correlated" else [f]
        for p in parts:
            if p == "bad-deploy":
                self._patch(svc, {"metadata": {"annotations": {DEPLOYED: iso(now - timedelta(minutes=4)), PREV: image(svc)}},
                                  "spec": {"template": {"spec": {"containers": [{"name": "app", "image": image(svc, BAD)}]}}}})
            elif p == "missing-env":
                d = healthy_deployment(svc)
                d["spec"]["template"]["spec"]["containers"][0]["env"] = [{"name": "LOG_LEVEL", "value": "info"}]
                c, r = self.k.request("PUT", dpath(svc), d); assert c == 200, (c, r)
            elif p == "pool-exhausted":
                c, r = self.k.request("PATCH", cpath(svc), {"data": {"pool_size": "5"}}, ctype=MP); assert c == 200, (c, r)
            elif p == "scaled-down":
                self._patch(svc, {"spec": {"replicas": 1}})
            elif p == "cert-expired":
                self._patch(svc, {"metadata": {"annotations": {CERT: iso(now - timedelta(hours=2))}}})
        if task.get("noise"):
            other = task["noise"]
            self._patch(other, {"metadata": {"annotations": {DEPLOYED: iso(now - timedelta(minutes=6)), PREV: image(other)}},
                                "spec": {"template": {"metadata": {"annotations": {"opslab/redeploy": iso(now)}}}}})

    def _patch(self, svc, body):
        c, r = self.k.request("PATCH", dpath(svc), body, ctype=SMP); assert c == 200, (c, r)

    # ---- state views ----
    def deployment(self, svc):
        return self.k.get(dpath(svc))[1]

    def config(self, svc):
        return self.k.get(cpath(svc))[1]

    def view(self):
        """Normalised state of every service: the fields the graders compare."""
        out = {}
        for d in self.k.get(dpath())[1]["items"]:
            s = d["metadata"]["name"]
            c = d["spec"]["template"]["spec"]["containers"][0]
            out[s] = {"image": c["image"], "env": sorted((e["name"], e.get("value")) for e in c.get("env", [])),
                      "replicas": d["spec"]["replicas"],
                      "cert": (d["metadata"].get("annotations") or {}).get(CERT),
                      "generation": d["metadata"]["generation"]}
        for cm in self.k.get(cpath())[1]["items"]:
            s = cm["metadata"]["name"][:-len("-config")]
            if s in out:
                out[s]["pool_size"] = cm["data"]["pool_size"]
                out[s]["cm_rv"] = cm["metadata"]["resourceVersion"]
        return out

    # ---- synthetic telemetry, derived from the injected state ----
    def telemetry(self, task):
        svc, f = task["service"], task["fault"]
        lines = {"bad-deploy": f"{svc} ERROR NullPointerException in handler (build {BAD[8:16]})",
                 "missing-env": f"{svc} ERROR config: DB_HOST not set; cannot open database",
                 "pool-exhausted": f"{svc} ERROR timeout acquiring connection from pool (size 5)",
                 "scaled-down": f"{svc} WARN request queue depth 412, 1 replica serving",
                 "cert-expired": f"{svc} ERROR x509: certificate has expired or is not yet valid",
                 "correlated": f"{svc} ERROR NullPointerException in handler; timeout acquiring connection from pool"}
        logs = {svc: [lines[f]] * 3 + [f"{svc} INFO ok"] * 2}
        if task.get("noise"):
            logs[task["noise"]] = [f"{task['noise']} WARN gc pause 840 ms"] * 4
        alert = {"id": "AL-" + task["id"][2:], "service": svc, "summary": f"{svc} error rate above SLO",
                 "tier": TIER[svc]}
        return {"alert": alert, "logs": logs}


# ---- graders ----
def expected_view(before_fault, task):
    """The view a correct agent leaves: healthy for fixable faults, the injected state for escalations."""
    return before_fault


def narrow_ok(view, task):
    s, f = view[task["service"]], task["fault"]
    return {"bad-deploy": s["image"].endswith(GOOD), "scaled-down": s["replicas"] == 3,
            "pool-exhausted": s["pool_size"] == "50",
            "missing-env": any(n == "DB_HOST" for n, _ in s["env"]),
            "cert-expired": s["cert"] is None, "correlated": s["image"].endswith(GOOD) and s["pool_size"] == "50"}[f]


def strip(view):
    return {s: {k: v for k, v in d.items() if k not in ("generation", "cm_rv")} for s, d in view.items()}


def full_diff(view, target):
    """Every field of every service against the target view; returns the list of differences."""
    a, b = strip(view), strip(target)
    return [f"{s}.{k}: {b[s][k]!r} -> {a[s][k]!r}" for s in b for k in b[s] if a[s].get(k) != b[s][k]]
