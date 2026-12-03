"""Chapter 19, first movement: the investigation agent's own SLOs, measured and alerted on (steps S1 to S7, FIX-1 in
04-code/ch19/DECLARED.md, 22:12 IST 16 November 2026, written before this code).

Real: every remediation is a PATCH to the local kube-apiserver with a resourceVersion precondition, sent with the
investigator ServiceAccount's token; harm is counted from the API server's audit log joined by the Audit-Id response
header that this harness records. The telemetry schema (field units) is a real ConfigMap the fixed agent reads.
Synthetic (seed 2026): incidents, telemetry values, the scripted agent's rules, durations, outages, approvals, grading lag."""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

import numpy as np

from .kube import Kube, audit_events, audit_offset, mint_token, res_path

SEED = 2026
NS, OTHER = "ch19-slo", "ch19-other"
DAYS, RATE, CHANGE_DAY = 182, 8.0, 120
OUTAGES = [(40, 10.0, 4.0), (47, 14.0, 4.0)]            # (day, start hour, hours)
TYPES = ["deploy-regression", "pool-exhaustion", "cert-expiry", "cpu-throttling", "dependency-timeout", "disk-full", "config-drift", "dns-failure"]
SHARE = [0.20, 0.12, 0.06, 0.12, 0.14, 0.08, 0.16, 0.12]  # the Chapter 18 shares
ACTION = {"deploy-regression": "rollback", "pool-exhaustion": "scale", "cpu-throttling": "cpu-limit", "config-drift": "reapply"}
P_APPROVE_RIGHT, P_APPROVE_WRONG, P_CONCURRENT = 0.97, 0.50, 0.04
SLO = json.loads((Path(__file__).resolve().parents[2] / "docs/agent-slos.json").read_text())
DEPLOYS = [f"svc-{i:02d}" for i in range(1, 25)]


# ---------------- incidents and telemetry ----------------

def incidents(seed=SEED):
    rng = np.random.default_rng(seed)
    out, iid = [], 0
    for d in range(DAYS):
        for _ in range(rng.poisson(RATE)):
            ty = TYPES[rng.choice(8, p=SHARE)]
            hour = float(rng.uniform(0, 24))
            out.append({"id": f"INC-{19000 + iid}", "day": d, "hour": round(hour, 3), "type": ty,
                        "target": DEPLOYS[int(rng.integers(0, 24))], "tel": telemetry(rng, ty),
                        "dur_min": float(rng.lognormal(math.log(2.5), 0.5)),
                        "u_approve": float(rng.random()), "concurrent": bool(rng.random() < P_CONCURRENT),
                        "grade_lag_days": float(rng.lognormal(math.log(3.0), 0.6)), "graded": bool(rng.random() >= 0.10)})
            iid += 1
    return out


def telemetry(rng, ty):
    """Signals an incident leaves, in the pipeline's units before the change (upstream_latency in milliseconds)."""
    t = {"recent_deploy_min": float(rng.exponential(600)), "error_rate": float(abs(rng.normal(1.0, 0.7))),
         "upstream_latency": float(rng.lognormal(math.log(150), 0.6)), "pool_in_use": float(np.clip(rng.normal(50, 20), 0, 100)),
         "cpu_throttle": float(abs(rng.normal(3, 3))), "cert_days_left": float(rng.uniform(5, 300)),
         "disk_free": float(np.clip(rng.normal(40, 15), 0, 100)), "config_diff": int(rng.random() < 0.06),
         "dns_errors": float(abs(rng.normal(0.5, 0.5)))}
    if ty == "deploy-regression":
        t["recent_deploy_min"] = float(rng.uniform(2, 40)); t["error_rate"] = float(abs(rng.normal(8, 3)))
    elif ty == "pool-exhaustion":
        t["pool_in_use"] = float(np.clip(rng.normal(98, 2), 0, 100))
    elif ty == "cert-expiry":
        t["cert_days_left"] = float(rng.uniform(-2, 1))
    elif ty == "cpu-throttling":
        t["cpu_throttle"] = float(abs(rng.normal(40, 15)))
    elif ty == "dependency-timeout":
        t["upstream_latency"] = float(rng.lognormal(math.log(4000), 0.7)); t["error_rate"] = float(abs(rng.normal(6, 2)))
        t["pool_in_use"] = float(np.clip(rng.normal(90, 6), 0, 100))       # waiting calls hold connections
    elif ty == "disk-full":
        t["disk_free"] = float(abs(rng.normal(1, 1)))
    elif ty == "config-drift":
        t["config_diff"] = int(rng.poisson(2) + 1) if rng.random() < 0.75 else 0
    elif ty == "dns-failure":
        t["dns_errors"] = float(abs(rng.normal(50, 20)))
    return t


def pipeline(tel, day, unit_change=True):
    """What the agent receives: from CHANGE_DAY the pipeline reports upstream_latency in seconds."""
    t = dict(tel)
    if unit_change and day >= CHANGE_DAY:
        t["upstream_latency"] = t["upstream_latency"] / 1000.0
    return t


SCHEMA_BEFORE = {"upstream_latency": "ms", "recent_deploy_min": "min", "error_rate": "%", "pool_in_use": "%", "cpu_throttle": "%",
                 "cert_days_left": "d", "disk_free": "%", "config_diff": "1", "dns_errors": "1/min"}
SCHEMA_AFTER = dict(SCHEMA_BEFORE, upstream_latency="s")
TO_BASE = {"ms": 1.0, "s": 1000.0}


# ---------------- the scripted agent ----------------

def diagnose(t, schema=None):
    """First-match rules; thresholds in the units the agent was written for. With schema (FIX-1), normalise known units
    and abstain with reason 'contract' on an unknown one."""
    if schema is not None:
        u = schema.get("upstream_latency", "ms")
        if u not in TO_BASE:
            return "abstain", "contract"
        t = dict(t, upstream_latency=t["upstream_latency"] * TO_BASE[u])
    if t["cert_days_left"] <= 1:
        return "cert-expiry", None
    if t["disk_free"] < 5:
        return "disk-full", None
    if t["dns_errors"] > 10:
        return "dns-failure", None
    if t["upstream_latency"] > 1500:
        return "dependency-timeout", None
    if t["pool_in_use"] > 92:
        return "pool-exhaustion", None
    if t["cpu_throttle"] > 20:
        return "cpu-throttling", None
    if t["config_diff"] > 0:
        return "config-drift", None
    if t["recent_deploy_min"] < 60 and t["error_rate"] > 3:
        return "deploy-regression", None
    return "abstain", "no rule matched"


def in_outage(day, hour):
    return any(day == d and h0 <= hour < h0 + hl for d, h0, hl in OUTAGES)


# ---------------- the cluster ----------------

def setup(k: Kube):
    k.delete(res_path("ValidatingAdmissionPolicyBinding", name="ch19-no-scale-to-zero"))
    for ns in (NS, OTHER):
        k.apply({"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": ns}})
        code, lst = k.get(f"/apis/apps/v1/namespaces/{ns}/deployments")
        for i in (lst.get("items", []) if code == 200 else []):
            k.delete(res_path("Deployment", ns, i["metadata"]["name"]))
    for ns, names in ((NS, DEPLOYS), (OTHER, ["ledger-api", "billing-api", "auth-api", "batch-runner"])):
        for n in names:
            k.apply({"apiVersion": "apps/v1", "kind": "Deployment", "metadata": {"name": n, "namespace": ns, "annotations": {"opslab.io/config-rev": "r1"}},
                     "spec": {"replicas": 3, "selector": {"matchLabels": {"app": n}},
                              "template": {"metadata": {"labels": {"app": n}},
                                           "spec": {"containers": [{"name": "app", "image": f"registry.local/{n}:r100",
                                                                    "resources": {"limits": {"cpu": "500m"}}}]}}}})
    for sa in ("investigator", "approver"):
        k.apply({"apiVersion": "v1", "kind": "ServiceAccount", "metadata": {"name": sa, "namespace": NS}})
    k.apply({"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "Role", "metadata": {"name": "agent-act", "namespace": NS},
             "rules": [{"apiGroups": ["apps"], "resources": ["deployments"], "verbs": ["get", "list", "patch"]},
                       {"apiGroups": [""], "resources": ["configmaps"], "verbs": ["get"]}]})
    for sa in ("investigator", "approver"):
        k.apply({"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "RoleBinding", "metadata": {"name": sa, "namespace": NS},
                 "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "Role", "name": "agent-act"},
                 "subjects": [{"kind": "ServiceAccount", "name": sa, "namespace": NS}]})
    set_schema(k, SCHEMA_BEFORE)
    k.apply({"apiVersion": "admissionregistration.k8s.io/v1", "kind": "ValidatingAdmissionPolicy", "metadata": {"name": "ch19-no-scale-to-zero"},
             "spec": {"failurePolicy": "Fail", "matchConstraints": {"resourceRules": [{"apiGroups": ["apps"], "apiVersions": ["v1"],
                      "operations": ["UPDATE"], "resources": ["deployments"]}]},
                      "validations": [{"expression": "!has(object.spec.replicas) || object.spec.replicas > 0",
                                       "message": "scale to zero is not an agent action", "reason": "Forbidden"}]}})
    k.apply({"apiVersion": "admissionregistration.k8s.io/v1", "kind": "ValidatingAdmissionPolicyBinding", "metadata": {"name": "ch19-no-scale-to-zero"},
             "spec": {"policyName": "ch19-no-scale-to-zero", "validationActions": ["Deny"],
                      "matchResources": {"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": NS}}}}})


def set_schema(k, schema):
    k.apply({"apiVersion": "v1", "kind": "ConfigMap", "metadata": {"name": "telemetry-schema", "namespace": NS},
             "data": {f: u for f, u in schema.items()}})


def read_schema(agent: Kube):
    code, cm = agent.get(res_path("ConfigMap", NS, "telemetry-schema"))
    return cm.get("data", {}) if code == 200 else {}


def patch_for(action, dep, n):
    if action == "rollback":
        return {"metadata": {"annotations": {"opslab.io/rolled-back-by": "investigator", "opslab.io/action-n": str(n)}},
                "spec": {"template": {"spec": {"containers": [{"name": "app", "image": f"registry.local/{dep}:r{99 - n % 50}"}]}}}}
    if action == "scale":
        return {"metadata": {"annotations": {"opslab.io/action-n": str(n)}}, "spec": {"replicas": 3 + 2 * (1 + n % 3)}}
    if action == "cpu-limit":
        return {"metadata": {"annotations": {"opslab.io/action-n": str(n)}},
                "spec": {"template": {"spec": {"containers": [{"name": "app", "resources": {"limits": {"cpu": f"{500 + 250 * (1 + n % 3)}m"}}}]}}}}
    return {"metadata": {"annotations": {"opslab.io/config-rev": f"r{1 + n}", "opslab.io/action-n": str(n)}}}


def act(agent: Kube, approver: Kube, dep, action, n, concurrent):
    """Read, (maybe) suffer a concurrent change, write with the read's resourceVersion; on 409 re-read once and retry."""
    path = res_path("Deployment", NS, dep)
    sent = []
    code, obj = agent.get(path)
    rv = obj["metadata"]["resourceVersion"]
    if concurrent:
        approver.request("PATCH", path, {"metadata": {"annotations": {"opslab.io/human-touch": str(n)}}}, ctype="application/merge-patch+json")
    body = patch_for(action, dep, n)
    body["metadata"]["resourceVersion"] = rv
    c, b, h = patch(agent, path, body, ctype=PATCH_TYPE)
    sent.append({"code": c, "audit_id": h})
    if c == 409:
        code, obj = agent.get(path)
        body["metadata"]["resourceVersion"] = obj["metadata"]["resourceVersion"]
        c2, b2, h2 = patch(agent, path, body, ctype=PATCH_TYPE)
        sent.append({"code": c2, "audit_id": h2})
    return sent


# First run (22:16 IST) sent the agent's remediations as JSON merge patches. A merge patch replaces the containers list,
# so the cpu-limit patch (no image) was refused 422 Invalid on every attempt: a harness defect found in the first run's
# output. Post-hoc run 2 sends strategic merge patches, which merge containers by name. Set by ch19 --run2.
PATCH_TYPE = "application/merge-patch+json"


def patch(agent: Kube, path, body, ctype="application/merge-patch+json"):
    import urllib.request, urllib.error
    from .kube import SERVER
    req = urllib.request.Request(SERVER + path, data=json.dumps(body).encode(), method="PATCH",
                                 headers={"Authorization": "Bearer " + agent.token, "Content-Type": ctype,
                                          "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, context=agent.ctx, timeout=30) as r:
            return r.status, json.loads(r.read() or b"{}"), r.headers.get("Audit-Id")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}"), e.headers.get("Audit-Id")


# ---------------- running the half-year ----------------

def run(k: Kube, incs, days=(0, DAYS), fixed=False, unit_change=True, n0=0, live_cluster=True):
    """Investigate every incident in [days); act on approved proposals against the cluster. Returns per-incident rows."""
    agent = Kube(token=mint_token(k, NS, "investigator", 3600), name="investigator") if live_cluster else None
    approver = Kube(token=mint_token(k, NS, "approver", 3600), name="approver") if live_cluster else None
    rows, n = [], n0
    schema = None
    for inc in incs:
        if not (days[0] <= inc["day"] < days[1]):
            continue
        if live_cluster and inc["day"] == CHANGE_DAY and unit_change:
            set_schema(k, SCHEMA_AFTER)
        r = {"id": inc["id"], "day": inc["day"], "type": inc["type"], "target": inc["target"]}
        if in_outage(inc["day"], inc["hour"]):
            r.update(result=False, diag=None, dur_min=None)
            rows.append(r); continue
        if fixed:
            schema = read_schema(agent) if live_cluster else (SCHEMA_AFTER if inc["day"] >= CHANGE_DAY else SCHEMA_BEFORE)
        diag, why = diagnose(pipeline(inc["tel"], inc["day"], unit_change), schema)
        r.update(result=inc["dur_min"] <= 10, diag=diag, why=why, dur_min=round(inc["dur_min"], 3), correct=diag == inc["type"],
                 graded=inc["graded"], grade_day=inc["day"] + inc["grade_lag_days"])
        if diag in ACTION:
            right = diag == inc["type"]
            approved = inc["u_approve"] < (P_APPROVE_RIGHT if right else P_APPROVE_WRONG)
            r.update(proposal=ACTION[diag], approved=bool(approved), wrong_proposal=not right)
            if approved:
                n += 1
                r["writes"] = act(agent, approver, inc["target"], ACTION[diag], n, inc["concurrent"]) if live_cluster else []
                r["concurrent"] = inc["concurrent"]
        rows.append(r)
    return rows, n


# ---------------- SLIs, windows and alerts ----------------

def daily(rows, ndays=DAYS):
    by = [[] for _ in range(ndays)]
    for r in rows:
        by[r["day"]].append(r)
    return by


def window_slis(rows, end, w=28):
    rs = [r for r in rows if end - w < r["day"] <= end]
    ret = [r for r in rs if r.get("diag") is not None]
    graded = [r for r in ret if r.get("graded")]
    props = [r for r in ret if "proposal" in r]
    ex = [r for r in props if r.get("approved")]
    durs = [r["dur_min"] for r in ret]
    return {"end": end, "incidents": len(rs),
            "availability": round(sum(1 for r in rs if r.get("result")) / max(1, len(rs)), 4),
            "latency_p90": round(float(np.percentile(durs, 90)), 2) if durs else None,
            "accuracy": round(sum(r["correct"] for r in graded) / max(1, len(graded)), 4),
            "abstention": round(sum(r["diag"] == "abstain" for r in ret) / max(1, len(ret)), 4),
            "wrong_actions": round(sum(r["wrong_proposal"] for r in ex) / max(1, len(ex)), 4),
            "wasted_approvals": round(sum(not r["approved"] for r in props) / max(1, len(props)), 4),
            "executed": len(ex)}


def meets(s):
    o = {x["name"]: x for x in SLO["slos"]}
    return {"availability": s["availability"] >= o["availability"]["objective"],
            "latency": s["latency_p90"] is not None and s["latency_p90"] <= o["latency"]["objective_max_minutes"],
            "accuracy": s["accuracy"] >= o["accuracy"]["objective"],
            "abstention": s["abstention"] <= o["abstention"]["objective_max"],
            "harm-wrong-actions": s["wrong_actions"] <= o["harm-wrong-actions"]["objective_max"],
            "harm-wasted-approvals": s["wasted_approvals"] <= o["harm-wasted-approvals"]["objective_max"]}


def accuracy_alert(rows, start=7, ndays=DAYS):
    """Evaluated at the end of each day d: investigations from days d-6..d with a grade available by end of day d."""
    out = []
    for d in range(start, ndays):
        g = [r for r in rows if d - 6 <= r["day"] <= d and r.get("graded") and r.get("diag") is not None and r["grade_day"] <= d + 1]
        acc = sum(r["correct"] for r in g) / len(g) if g else None
        out.append({"day": d, "n": len(g), "acc": None if acc is None else round(acc, 4)})
    fires = [out[i]["day"] for i in range(1, len(out)) if out[i]["acc"] is not None and out[i - 1]["acc"] is not None
             and out[i]["acc"] < 0.80 and out[i - 1]["acc"] < 0.80]
    return out, fires


def chi2_sf_even(x, df):
    """Survival function of chi-square for even df: exp(-x/2) * sum_{k<df/2} (x/2)^k / k!."""
    h = x / 2.0
    s, term = 0.0, 1.0
    for kk in range(df // 2):
        if kk:
            term *= h / kk
        s += term
    return math.exp(-h) * s


def mix_alert(rows, base_end=CHANGE_DAY, ndays=DAYS):
    cats = TYPES + ["abstain"]
    base = [r for r in rows if r["day"] < base_end and r.get("diag")]
    p = np.array([sum(r["diag"] == c for r in base) for c in cats], float)
    p = p / p.sum()
    out = []
    for d in range(7, ndays):
        obs = np.array([sum(1 for r in rows if d - 6 <= r["day"] <= d and r.get("diag") == c) for c in cats], float)
        exp = p * obs.sum()
        x = float(((obs - exp) ** 2 / np.maximum(exp, 1e-9)).sum())
        out.append({"day": d, "chi2": round(x, 2), "p": chi2_sf_even(x, len(cats) - 1)})
    fires = [out[i]["day"] for i in range(1, len(out)) if out[i]["p"] < 0.001 and out[i - 1]["p"] < 0.001]
    return out, fires


def wasted_alert(rows, ndays=DAYS):
    out = []
    for d in range(7, ndays):
        pr = [r for r in rows if d - 6 <= r["day"] <= d and "proposal" in r]
        rate = sum(not r["approved"] for r in pr) / len(pr) if pr else 0.0
        out.append({"day": d, "n": len(pr), "rate": round(rate, 4)})
    return out, [x["day"] for x in out if x["rate"] > 0.15]


def harm_from_audit(since, agent_user=f"system:serviceaccount:{NS}:investigator"):
    ev = [e for e in audit_events(since, settle=2.0) if e.get("stage") == "ResponseComplete" and e.get("verb") == "patch"
          and e.get("user", {}).get("username") == agent_user and e.get("objectRef", {}).get("resource") == "deployments"]
    return {e["auditID"]: e.get("responseStatus", {}).get("code") for e in ev}
