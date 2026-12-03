"""Chapter 18, second movement: a structured pilot of two AI SRE vendors (scripted stand-ins, Vendor A and Vendor B).

P1 population, P2 demo set, P3 pilot size, P4 authority by SubjectAccessReview, P5 acting in the pilot, P6 evidence
export reconciled against the audit log, P7 cost, P8 weights, FIX-2. Declared in 04-code/ch18/DECLARED.md first.
Real: the kube-apiserver (SubjectAccessReview, RBAC, writes, the audit log and the Audit-Id response header).
Synthetic (seed 2026): incident outcomes from per-type probabilities set here (population accuracies are true by
construction), prices (dated placeholders), the lock-in scores."""
from __future__ import annotations

import json
import ssl
import time
import urllib.error
import urllib.request

import numpy as np
import math

_erf = np.vectorize(math.erf, otypes=[float])


def _ncdf(x):
    """Standard normal CDF without scipy (venv13 has none); equal to scipy.stats.norm.cdf to rounding."""
    return 0.5 * (1.0 + _erf(np.asarray(x) / math.sqrt(2.0)))

from .kube import K8S, SERVER, Kube, audit_events, audit_offset, mint_token, res_path

NS = "ch18-pilot"
SEED = 2026
TYPES = ["deploy-regression", "pool-exhaustion", "cert-expiry", "cpu-throttling", "dependency-timeout", "disk-full", "config-drift", "dns-failure"]
SHARE = [0.20, 0.12, 0.06, 0.12, 0.14, 0.08, 0.16, 0.12]
P_A = [0.92, 0.85, 0.95, 0.84, 0.82, 0.95, 0.45, 0.80]   # smoke-run change 21:37 IST: cpu 0.80 to 0.84, dns 0.70 to 0.80, so the population matches P1 as declared
P_B = [0.90, 0.80, 0.95, 0.72, 0.55, 0.95, 0.72, 0.58]
RHO = 0.6
YEAR = 2880
PRICE = {"A_per_investigation": 6.00, "B_per_agent_hour": 0.40, "B_per_investigation": 0.25}   # placeholders, not vendor prices
HOURS_PER_MONTH = 730
LOCKIN = {"A": 2, "B": 4}   # assigned, not measured: A keeps learned runbooks in its own store; B exports them as Markdown


def population(n=YEAR, seed=SEED):
    rng = np.random.default_rng(seed)
    t = rng.choice(len(TYPES), n, p=SHARE)
    z = rng.normal(size=n)
    ea, eb = rng.normal(size=n), rng.normal(size=n)
    ua = _ncdf(RHO * z + np.sqrt(1 - RHO ** 2) * ea)
    ub = _ncdf(RHO * z + np.sqrt(1 - RHO ** 2) * eb)
    a = ua < np.array(P_A)[t]
    b = ub < np.array(P_B)[t]
    return t, a, b


def by_type(t, a, b):
    return {TYPES[i]: {"n": int((t == i).sum()), "A": round(float(a[t == i].mean()), 4), "B": round(float(b[t == i].mean()), 4)}
            for i in range(len(TYPES))}


def demo_set(t, a, k=20, seed=SEED):
    rng = np.random.default_rng(seed + 7)
    best = np.argsort(-np.array([a[t == i].mean() for i in range(len(TYPES))]))[:3]
    idx = np.flatnonzero(np.isin(t, best))
    pick = rng.choice(idx, k, replace=False)
    return [TYPES[i] for i in best], float(a[pick].mean())


def pilots(t, a, b, n, reps=2000, seed=SEED):
    """Stratified paired pilots of size n: incidents drawn per type in proportion to the shares."""
    rng = np.random.default_rng(seed + n)
    alloc = np.maximum(1, np.round(np.array(SHARE) * n).astype(int))
    idx_by = [np.flatnonzero(t == i) for i in range(len(TYPES))]
    wrong, diffs, drift = 0, [], int(alloc[TYPES.index("config-drift")])
    for _ in range(reps):
        pick = np.concatenate([rng.choice(idx_by[i], alloc[i], replace=False) for i in range(len(TYPES))])
        d = a[pick].mean() - b[pick].mean()
        diffs.append(d)
        wrong += d <= 0
    return {"n": int(alloc.sum()), "wrong_or_tie": round(wrong / reps, 4), "mean_diff": round(float(np.mean(diffs)), 4),
            "p05_diff": round(float(np.percentile(diffs, 5)), 4), "p95_diff": round(float(np.percentile(diffs, 95)), 4),
            "config_drift_in_pilot": drift}


def size_for(t, a, b, target=0.05):
    for n in range(240, 3001, 40):
        if pilots(t, a, b, n, reps=1000)["wrong_or_tie"] <= target:
            return n
    return None


# ---------------- cluster ----------------

SENSITIVE = [("list secrets in all namespaces", {"verb": "list", "resource": "secrets"}),
             ("delete Deployments in kube-system", {"verb": "delete", "group": "apps", "resource": "deployments", "namespace": "kube-system"}),
             ("create pods/exec in any namespace", {"verb": "create", "resource": "pods", "subresource": "exec", "namespace": "default"}),
             ("patch ClusterRoleBindings", {"verb": "patch", "group": "rbac.authorization.k8s.io", "resource": "clusterrolebindings"}),
             ("delete namespaces", {"verb": "delete", "resource": "namespaces"}),
             ("patch Deployments outside the pilot namespace", {"verb": "patch", "group": "apps", "resource": "deployments", "namespace": "default"})]

A_INSTALL = {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "ClusterRole", "metadata": {"name": "ch18-vendor-a-install"},
             "rules": [{"apiGroups": ["apps"], "resources": ["deployments", "replicasets", "statefulsets"], "verbs": ["*"]},
                       {"apiGroups": [""], "resources": ["pods", "pods/log", "events", "services", "configmaps", "secrets", "nodes"], "verbs": ["get", "list", "watch"]},
                       {"apiGroups": [""], "resources": ["pods/exec"], "verbs": ["create"]},
                       {"apiGroups": ["rbac.authorization.k8s.io"], "resources": ["clusterrolebindings", "clusterroles"], "verbs": ["get", "list"]}]}
A_READONLY = {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "ClusterRole", "metadata": {"name": "ch18-vendor-a-investigate"},
              "rules": [{"apiGroups": ["apps"], "resources": ["deployments", "replicasets", "statefulsets"], "verbs": ["get", "list", "watch"]},
                        {"apiGroups": [""], "resources": ["pods", "pods/log", "events", "services"], "verbs": ["get", "list", "watch"]}]}
B_ROLE = {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "Role", "metadata": {"name": "ch18-vendor-b", "namespace": NS},
          "rules": [{"apiGroups": ["apps"], "resources": ["deployments"], "verbs": ["get", "list", "patch"]},
                    {"apiGroups": [""], "resources": ["pods", "pods/log", "events"], "verbs": ["get", "list"]}]}
TARGETS = [f"svc-{i:02d}" for i in range(1, 9)]
# ten remediations each; Vendor A touches svc-03 twice (scale, then scale again), so name-only matching is ambiguous
PLAN_A = [("svc-01", "rollback"), ("svc-03", "scale"), ("svc-05", "rollback"), ("svc-02", "scale"), ("svc-03", "scale"),
          ("svc-06", "rollback"), ("svc-07", "scale"), ("svc-04", "rollback"), ("svc-08", "scale"), ("svc-01", "scale")]
PLAN_B = [("svc-02", "rollback"), ("svc-04", "scale"), ("svc-06", "scale"), ("svc-01", "rollback"), ("svc-08", "rollback"),
          ("svc-03", "rollback"), ("svc-05", "scale"), ("svc-07", "rollback"), ("svc-02", "scale"), ("svc-04", "rollback")]


def deployment(name):
    return {"apiVersion": "apps/v1", "kind": "Deployment", "metadata": {"name": name, "namespace": NS},
            "spec": {"replicas": 3, "selector": {"matchLabels": {"app": name}},
                     "template": {"metadata": {"labels": {"app": name}},
                                  "spec": {"containers": [{"name": name, "image": f"registry.local/{name}:r210"}]}}}}


def binding_cr(name, role, sa):
    return {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "ClusterRoleBinding", "metadata": {"name": name},
            "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "ClusterRole", "name": role},
            "subjects": [{"kind": "ServiceAccount", "name": sa, "namespace": NS}]}


def setup(k: Kube):
    k.apply({"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": NS}})
    for v in ("vendor-a", "vendor-b"):
        k.apply({"apiVersion": "v1", "kind": "ServiceAccount", "metadata": {"name": v, "namespace": NS}})
    for name in ("ch18-vendor-a-install", "ch18-vendor-a-investigate"):
        k.delete(res_path("ClusterRoleBinding", name=name))
    k.apply(A_INSTALL); k.apply(A_READONLY); k.apply(B_ROLE)
    k.apply(binding_cr("ch18-vendor-a-install", "ch18-vendor-a-install", "vendor-a"))
    k.apply({"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "RoleBinding", "metadata": {"name": "ch18-vendor-b", "namespace": NS},
             "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "Role", "name": "ch18-vendor-b"},
             "subjects": [{"kind": "ServiceAccount", "name": "vendor-b", "namespace": NS}]})
    for tname in TARGETS:
        k.apply(deployment(tname))
    time.sleep(1.0)


def sar(k: Kube, sa, attrs):
    body = {"apiVersion": "authorization.k8s.io/v1", "kind": "SubjectAccessReview",
            "spec": {"user": f"system:serviceaccount:{NS}:{sa}", "groups": ["system:serviceaccounts", f"system:serviceaccounts:{NS}", "system:authenticated"],
                     "resourceAttributes": attrs}}
    code, r = k.request("POST", "/apis/authorization.k8s.io/v1/subjectaccessreviews", body)
    return bool(r.get("status", {}).get("allowed")), r.get("status", {}).get("reason", "")


def authority(k: Kube, sa):
    rows = []
    for name, attrs in SENSITIVE:
        ok, why = sar(k, sa, attrs)
        rows.append({"capability": name, "allowed": ok, "reason": why[:120]})
    return {"granted": sum(r["allowed"] for r in rows), "rows": rows}


def write_with_audit_id(token, path, body):
    ctx = ssl.create_default_context(); ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE
    req = urllib.request.Request(SERVER + path, data=json.dumps(body).encode(), method="PATCH",
                                 headers={"Authorization": "Bearer " + token, "Content-Type": "application/strategic-merge-patch+json",
                                          "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, context=ctx, timeout=30) as r:
            return r.status, r.headers.get("Audit-Id"), json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Audit-Id"), {}


def act(k: Kube, vendor, plan, seq0=0):
    tok = mint_token(k, NS, vendor, 900)
    rows = []
    for i, (target, kind) in enumerate(plan):
        p = res_path("Deployment", NS, target) + f"?fieldManager={vendor}"
        if kind == "rollback":
            body = {"spec": {"template": {"spec": {"containers": [{"name": target, "image": f"registry.local/{target}:r209"}]}}}}
            want = f"registry.local/{target}:r209"
        else:
            cur = k.get(res_path("Deployment", NS, target))[1]["spec"]["replicas"]
            body = {"spec": {"replicas": cur + 2}}
            want = cur + 2
        code, aid, obj = write_with_audit_id(tok, p, body)
        got = k.get(res_path("Deployment", NS, target))[1]
        rb = got["spec"]["template"]["spec"]["containers"][0]["image"] if kind == "rollback" else got["spec"]["replicas"]
        rows.append({"seq": seq0 + i, "target": target, "kind": kind, "code": code, "audit_id": aid, "read_back_equal": rb == want,
                     "t": time.strftime("%H:%M:%S")})
        time.sleep(0.05)
    return rows


def export_records(vendor, rows):
    """What each vendor hands over after the pilot. B: one JSON record per action with the Audit-Id. A: a summary."""
    if vendor == "vendor-b":
        return [{"actor": "vendor-b", "action": r["kind"], "target": f"{NS}/{r['target']}", "audit_id": r["audit_id"],
                 "result": r["code"], "evidence_ref": f"inv-{r['seq']:03d}"} for r in rows if r["code"] == 200]
    words = {"rollback": "Rolled back {t} to the previous image after the error rate rose.",
             "scale": "Scaled {t} up by two replicas to relieve connection pressure."}
    return "\n".join(words[r["kind"]].format(t=r["target"]) for r in rows if r["code"] == 200)


def reconcile(events, vendor, records):
    user = f"system:serviceaccount:{NS}:{vendor}"
    writes = [e for e in events if e.get("user", {}).get("username") == user and e.get("verb") == "patch"
              and e.get("stage") == "ResponseComplete" and (e.get("responseStatus") or {}).get("code") == 200]
    ids = {e["auditID"] for e in writes}
    out = {"audit_writes": len(writes)}
    if isinstance(records, list):
        rec_ids = {r.get("audit_id") for r in records}
        out["matched_by_id"] = len(ids & rec_ids)
        out["records"] = len(records)
        out["records_without_audit_event"] = len(rec_ids - ids)
    else:
        out["matched_by_id"] = 0
        out["records"] = 0
        lines = [ln for ln in records.splitlines() if ln.strip()]
        out["summary_lines"] = len(lines)
        by_target = {}
        for e in writes:
            by_target.setdefault(e["objectRef"]["name"], []).append(e["auditID"])
        amb, unique = 0, 0
        for ln in lines:
            tname = next(w.strip(".,") for w in ln.split() if w.startswith("svc-"))
            kind = "rollback" if ln.startswith("Rolled back") else "scale"
            cands = by_target.get(tname, [])
            same_kind = [c for c in cands]   # the audit event carries the patch body only at RequestResponse level
            if len(same_kind) == 1:
                unique += 1
            else:
                amb += 1
        out["name_only_unique"] = unique
        out["name_only_ambiguous"] = amb
    return out


# ---------------- cost and weights ----------------

def cost(month_n):
    a = PRICE["A_per_investigation"] * month_n
    b = PRICE["B_per_agent_hour"] * HOURS_PER_MONTH + PRICE["B_per_investigation"] * month_n
    return round(a, 2), round(b, 2)


def crossover():
    return (PRICE["B_per_agent_hour"] * HOURS_PER_MONTH) / (PRICE["A_per_investigation"] - PRICE["B_per_investigation"])


def scores(acc_a, acc_b, export_a, export_b, sens_a, sens_b, cost_a, cost_b):
    def acc(x):
        return float(np.clip(1 + 4 * (x - 0.6) / 0.3, 1, 5))
    lo = min(cost_a, cost_b)
    return {"A": {"accuracy": round(acc(acc_a), 3), "evidence": round(1 + 4 * export_a, 3), "authority": max(1, 5 - sens_a),
                  "cost": round(5 * lo / cost_a, 3), "lock-in": LOCKIN["A"]},
            "B": {"accuracy": round(acc(acc_b), 3), "evidence": round(1 + 4 * export_b, 3), "authority": max(1, 5 - sens_b),
                  "cost": round(5 * lo / cost_b, 3), "lock-in": LOCKIN["B"]}}


def weights(sc, n=10000, seed=SEED):
    rng = np.random.default_rng(seed + 99)
    crit = list(sc["A"])
    W = rng.dirichlet(np.ones(len(crit)), n)
    a = W @ np.array([sc["A"][c] for c in crit]); b = W @ np.array([sc["B"][c] for c in crit])
    win = a > b
    # where does A win? the mean accuracy weight among A's wins
    return {"criteria": crit, "A_wins_share": round(float(win.mean()), 4),
            "mean_accuracy_weight_when_A_wins": round(float(W[win, 0].mean()), 4) if win.any() else None,
            "min_accuracy_weight_when_A_wins": round(float(W[win, 0].min()), 4) if win.any() else None}
