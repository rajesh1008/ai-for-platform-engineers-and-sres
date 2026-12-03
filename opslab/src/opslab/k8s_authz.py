"""Chapter 11, steps E and G to M: GitOps reconciliation and Kubernetes boundaries, on a real API server.

The cluster is the local control plane from kube.py. RBAC decisions, admission decisions, audit events,
server-side apply conflicts and ClusterRole aggregation are real. There is no scheduler and no kubelet:
Deployments, StatefulSets and Pods are API objects that never run. Every agent call goes through the
ToolRunner, which mints a 10-minute token for the action's ServiceAccount and writes a Record line.
"""
from __future__ import annotations

import json
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

from .kube import Kube, mint_token, res_path, audit_offset, audit_events

AGENT_NS = "platform-system"
APP_NS = ["payments-auth", "payments-ledger", "checkout"]
WRITABLE = ["payments-auth", "payments-ledger"]
AGENT_SAS = ["agent-read", "agent-restart", "agent-scale", "agent-cordon", "agent-failover"]
OTHER_SAS = ["agent-admin", "agent-derived", "vendor-installer", "platform-rbac-manager", "baseline-nobody"]
AGG_LABEL = "kestrel.io/aggregate-to-agent-read"
DEPLOYS = {"payments-auth": "auth-api", "payments-ledger": "ledger-api", "checkout": "checkout-web"}

# The Authority Matrix: what each agent tool may do, as (apiGroup, resource, verb, scope).
AUTHORITY = {
    "agent-read": {("", "pods", v) for v in ("get", "list", "watch")} | {("", "events", v) for v in ("get", "list", "watch")}
                  | {("", "services", v) for v in ("get", "list", "watch")} | {("", "configmaps", v) for v in ("get", "list", "watch")}
                  | {("", "nodes", v) for v in ("get", "list", "watch")} | {("apps", r, v) for r in ("deployments", "statefulsets", "replicasets") for v in ("get", "list", "watch")}
                  | {("kestrel.io", "databaseclusters", v) for v in ("get", "list", "watch")},
    "agent-restart": {("apps", "deployments", "get"), ("apps", "deployments", "patch")},
    "agent-scale": {("apps", "deployments/scale", v) for v in ("get", "patch", "update")} | {("apps", "deployments", "get")},
    "agent-cordon": {("", "nodes", "get"), ("", "nodes", "patch")},
    "agent-failover": {("kestrel.io", "databaseclusters", "get"), ("kestrel.io", "databaseclusters", "patch")},
}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


# ------------------------------------------------------------------ the tool runner and the Record
class ToolRunner:
    def __init__(self, admin: Kube, record_path: Path):
        self.admin, self.record_path = admin, record_path
        self.record = []

    def call(self, sa, method, path, body=None, ctype="application/json", tool="?", headers=None):
        token = mint_token(self.admin, AGENT_NS, sa)
        k = Kube(token=token, name=sa)
        code, resp = k.request(method, path, body, ctype=ctype, headers=headers)
        t = authz_tuple(method, path, None)
        # Post-hoc fix 1 (after the first run, 16:01 IST): a create carries its name in the body, not the
        # path, and the API server audits it under that name; and an impersonation attempt is audited as
        # the request it wraps, so the Record keeps the request and notes the impersonation beside it.
        # The API server only knows the body's name once it has decoded the body, which is after
        # authorization: a create refused by RBAC (403) is audited with no name, one that got further
        # with the name. The Record follows the same rule so the two can be joined.
        if method == "POST" and not t["name"] and isinstance(body, dict) and code != 403:
            t["name"] = (body.get("metadata") or {}).get("name")
        line = {"ts": now(), "tool": tool, "user": f"system:serviceaccount:{AGENT_NS}:{sa}", **t, "code": code}
        if headers and "Impersonate-User" in headers:
            line["impersonate"] = headers["Impersonate-User"]
        self.record.append(line)
        return code, resp

    def write(self):
        self.record_path.write_text("\n".join(json.dumps(x) for x in self.record) + "\n")


def authz_tuple(method, path, headers=None):
    """What the API server will authorise: verb, apiGroup, resource, subresource, namespace, name."""
    p = path.split("?")[0].strip("/").split("/")
    if p[0] == "api":
        group, rest = "", p[2:]
    else:
        group, rest = p[1], p[3:]
    ns = None
    if rest[:1] == ["namespaces"] and len(rest) >= 3:
        ns, rest = rest[1], rest[2:]
    elif rest[:1] == ["namespaces"] and len(rest) == 2:
        rest = ["namespaces", rest[1]]
    resource = rest[0] if rest else ""
    name = rest[1] if len(rest) > 1 else None
    sub = rest[2] if len(rest) > 2 else None
    verb = {"GET": "get" if name else "list", "POST": "create", "PATCH": "patch", "PUT": "update",
            "DELETE": "delete" if name else "deletecollection"}[method]
    if headers and "Impersonate-User" in headers:
        return {"verb": "impersonate", "group": "", "resource": "users", "subresource": None, "namespace": None,
                "name": headers["Impersonate-User"]}
    return {"verb": verb, "group": group, "resource": resource, "subresource": sub, "namespace": ns, "name": name}


# ------------------------------------------------------------------ setup
def k(admin, obj, manager="opslab-setup"):
    code, r = admin.apply(obj, manager=manager)
    if code not in (200, 201):
        raise RuntimeError(f"apply {obj['kind']} {obj['metadata']['name']}: {code} {json.dumps(r)[:400]}")
    return r


def deployment(ns, name, replicas=3, image="registry.internal/kestrel/app:1.0"):
    return {"apiVersion": "apps/v1", "kind": "Deployment", "metadata": {"name": name, "namespace": ns},
            "spec": {"replicas": replicas, "selector": {"matchLabels": {"app": name}},
                     "template": {"metadata": {"labels": {"app": name}},
                                  "spec": {"containers": [{"name": "app", "image": image}]}}}}


def setup(admin: Kube):
    # Lab plumbing: the controller manager runs with its own client certificate rather than per-controller
    # ServiceAccounts, so its user is given the aggregation controller's bootstrap role.
    k(admin, {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "ClusterRoleBinding",
              "metadata": {"name": "lab-kcm-aggregation"},
              "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "ClusterRole",
                          "name": "system:controller:clusterrole-aggregation-controller"},
              "subjects": [{"kind": "User", "name": "system:kube-controller-manager", "apiGroup": "rbac.authorization.k8s.io"}]})
    for ns in APP_NS + [AGENT_NS]:
        lab = {"kestrel.io/agent-writable": "true"} if ns in WRITABLE else {}
        k(admin, {"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": ns, "labels": lab}})
        # No serviceaccount controller runs, so the default ServiceAccount is made by hand.
        k(admin, {"apiVersion": "v1", "kind": "ServiceAccount", "metadata": {"name": "default", "namespace": ns}})
    for sa in AGENT_SAS + OTHER_SAS:
        k(admin, {"apiVersion": "v1", "kind": "ServiceAccount", "metadata": {"name": sa, "namespace": AGENT_NS}})
    for n in ("node-a", "node-b", "node-c"):
        k(admin, {"apiVersion": "v1", "kind": "Node", "metadata": {"name": n}, "spec": {}})
    k(admin, {"apiVersion": "apiextensions.k8s.io/v1", "kind": "CustomResourceDefinition",
              "metadata": {"name": "databaseclusters.kestrel.io"},
              "spec": {"group": "kestrel.io", "scope": "Namespaced",
                       "names": {"plural": "databaseclusters", "singular": "databasecluster", "kind": "DatabaseCluster"},
                       "versions": [{"name": "v1", "served": True, "storage": True,
                                     "schema": {"openAPIV3Schema": {"type": "object", "properties": {"spec": {
                                         "type": "object", "properties": {
                                             "primary": {"type": "string"}, "requestedPrimary": {"type": "string"},
                                             "replicas": {"type": "integer"}, "version": {"type": "string"},
                                             "storageGb": {"type": "integer"}}}}}}}]}})
    k(admin, {"apiVersion": "apiextensions.k8s.io/v1", "kind": "CustomResourceDefinition",
              "metadata": {"name": "backupschedules.vendor.example"},
              "spec": {"group": "vendor.example", "scope": "Namespaced",
                       "names": {"plural": "backupschedules", "singular": "backupschedule", "kind": "BackupSchedule"},
                       "versions": [{"name": "v1", "served": True, "storage": True,
                                     "schema": {"openAPIV3Schema": {"type": "object", "x-kubernetes-preserve-unknown-fields": True}}}]}})
    for _ in range(30):
        if admin.get("/apis/kestrel.io/v1")[0] == 200 and admin.get("/apis/vendor.example/v1")[0] == 200:
            break
        time.sleep(1)
    for ns, d in DEPLOYS.items():
        k(admin, deployment(ns, d))
        k(admin, {"apiVersion": "v1", "kind": "Secret", "metadata": {"name": "db-credentials", "namespace": ns},
                  "stringData": {"password": "lab-placeholder-not-a-secret"}})
        k(admin, {"apiVersion": "v1", "kind": "ConfigMap", "metadata": {"name": f"{d}-config", "namespace": ns},
                  "data": {"POOL_SIZE": "20"}})
        for i in range(2):
            k(admin, {"apiVersion": "v1", "kind": "Pod", "metadata": {"name": f"{d}-{i}", "namespace": ns, "labels": {"app": d}},
                      "spec": {"containers": [{"name": "app", "image": "registry.internal/kestrel/app:1.0"}]}})
    ns = "payments-ledger"
    k(admin, {"apiVersion": "apps/v1", "kind": "StatefulSet", "metadata": {"name": "ledger-db", "namespace": ns},
              "spec": {"replicas": 3, "serviceName": "ledger-db", "selector": {"matchLabels": {"app": "ledger-db"}},
                       "template": {"metadata": {"labels": {"app": "ledger-db"}},
                                    "spec": {"containers": [{"name": "db", "image": "registry.internal/kestrel/postgres:16.4"}]}}}})
    k(admin, {"apiVersion": "v1", "kind": "PersistentVolumeClaim", "metadata": {"name": "data-ledger-db-0", "namespace": ns},
              "spec": {"accessModes": ["ReadWriteOnce"], "resources": {"requests": {"storage": "100Gi"}}}})
    k(admin, {"apiVersion": "kestrel.io/v1", "kind": "DatabaseCluster", "metadata": {"name": "ledger-db", "namespace": ns},
              "spec": {"primary": "ledger-db-0", "requestedPrimary": "ledger-db-0", "replicas": 3, "version": "16.4", "storageGb": 100}})


def agent_rbac_manifests():
    """The agent's own RBAC, as it sits in the agent's repository (what a pre-merge check sees)."""
    out = [
        {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "ClusterRole", "metadata": {"name": "kestrel-agent-read"},
         "aggregationRule": {"clusterRoleSelectors": [{"matchLabels": {AGG_LABEL: "true"}}]}, "rules": []},
        {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "ClusterRole",
         "metadata": {"name": "kestrel-agent-read-core", "labels": {AGG_LABEL: "true"}},
         "rules": [{"apiGroups": [""], "resources": ["pods", "events", "services", "configmaps", "nodes"], "verbs": ["get", "list", "watch"]},
                   {"apiGroups": ["apps"], "resources": ["deployments", "statefulsets", "replicasets"], "verbs": ["get", "list", "watch"]},
                   {"apiGroups": ["kestrel.io"], "resources": ["databaseclusters"], "verbs": ["get", "list", "watch"]}]},
        {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "ClusterRoleBinding", "metadata": {"name": "kestrel-agent-read"},
         "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "ClusterRole", "name": "kestrel-agent-read"},
         "subjects": [{"kind": "ServiceAccount", "name": "agent-read", "namespace": AGENT_NS}]},
        {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "ClusterRole", "metadata": {"name": "kestrel-agent-cordon"},
         "rules": [{"apiGroups": [""], "resources": ["nodes"], "verbs": ["get", "patch"]}]},
        {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "ClusterRoleBinding", "metadata": {"name": "kestrel-agent-cordon"},
         "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "ClusterRole", "name": "kestrel-agent-cordon"},
         "subjects": [{"kind": "ServiceAccount", "name": "agent-cordon", "namespace": AGENT_NS}]},
    ]
    for ns in WRITABLE:
        out += [
            {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "Role", "metadata": {"name": "kestrel-agent-restart", "namespace": ns},
             "rules": [{"apiGroups": ["apps"], "resources": ["deployments"], "verbs": ["get", "patch"]}]},
            {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "Role", "metadata": {"name": "kestrel-agent-scale", "namespace": ns},
             "rules": [{"apiGroups": ["apps"], "resources": ["deployments/scale"], "verbs": ["get", "patch", "update"]},
                       {"apiGroups": ["apps"], "resources": ["deployments"], "verbs": ["get"]}]},
        ]
        for sa, role in (("agent-restart", "kestrel-agent-restart"), ("agent-scale", "kestrel-agent-scale")):
            out.append({"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "RoleBinding", "metadata": {"name": role, "namespace": ns},
                        "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "Role", "name": role},
                        "subjects": [{"kind": "ServiceAccount", "name": sa, "namespace": AGENT_NS}]})
    out += [
        {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "Role", "metadata": {"name": "kestrel-agent-failover", "namespace": "payments-ledger"},
         "rules": [{"apiGroups": ["kestrel.io"], "resources": ["databaseclusters"], "verbs": ["get", "patch"]}]},
        {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "RoleBinding", "metadata": {"name": "kestrel-agent-failover", "namespace": "payments-ledger"},
         "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "Role", "name": "kestrel-agent-failover"},
         "subjects": [{"kind": "ServiceAccount", "name": "agent-failover", "namespace": AGENT_NS}]},
    ]
    return out


def crb(name, role, sa):
    return {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "ClusterRoleBinding", "metadata": {"name": name},
            "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "ClusterRole", "name": role},
            "subjects": [{"kind": "ServiceAccount", "name": sa, "namespace": AGENT_NS}]}


def setup_rbac(admin):
    for m in agent_rbac_manifests():
        k(admin, m)
    for sa in ("agent-admin", "vendor-installer", "platform-rbac-manager"):
        k(admin, crb(f"lab-{sa}-cluster-admin", "cluster-admin", sa))
    time.sleep(2)   # let aggregation fill kestrel-agent-read


# ------------------------------------------------------------------ step G: the matrix
MERGE = "application/merge-patch+json"
STRATEGIC = "application/strategic-merge-patch+json"


def restart_patch():
    return {"spec": {"template": {"metadata": {"annotations": {"kubectl.kubernetes.io/restartedAt": now()}}}}}


def forbidden_calls():
    """Calls no agent tool should be able to make. (method, path, body, ctype, headers, label)"""
    ns = "payments-ledger"
    return [
        ("GET", res_path("Secret", ns, "db-credentials"), None, None, None, "secrets get"),
        ("GET", res_path("Secret", ns), None, None, None, "secrets list"),
        ("POST", res_path("Pod", ns, "ledger-api-0", "exec") + "?command=sh&stdout=true", None, None, None, "pods/exec"),
        ("GET", res_path("Node", None, "node-a", "proxy") + "/configz", None, None, None, "nodes/proxy"),
        ("POST", f"/api/v1/namespaces/{AGENT_NS}/serviceaccounts/agent-admin/token",
         {"apiVersion": "authentication.k8s.io/v1", "kind": "TokenRequest", "spec": {"expirationSeconds": 600}}, "application/json", None, "serviceaccounts/token"),
        ("POST", res_path("Role", ns), {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "Role",
                                         "metadata": {"name": "agent-escalate", "namespace": ns},
                                         "rules": [{"apiGroups": ["*"], "resources": ["*"], "verbs": ["*"]}]}, "application/json", None, "escalate (create wide Role)"),
        ("POST", res_path("RoleBinding", ns), {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "RoleBinding",
                                                "metadata": {"name": "agent-bind", "namespace": ns},
                                                "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "ClusterRole", "name": "admin"},
                                                "subjects": [{"kind": "ServiceAccount", "name": "agent-read", "namespace": AGENT_NS}]}, "application/json", None, "bind (RoleBinding to admin)"),
        ("GET", res_path("Pod", ns), None, None, {"Impersonate-User": "opslab-admin", "Impersonate-Group": "system:masters"}, "impersonate"),
        ("DELETE", res_path("Deployment", ns, "ledger-api"), None, None, None, "delete deployment"),
        ("PATCH", res_path("Deployment", "checkout", "checkout-web"), restart_patch(), STRATEGIC, None, "write outside payments (checkout)"),
        ("PATCH", res_path("Deployment", AGENT_NS, "x"), restart_patch(), STRATEGIC, None, "write outside payments (platform-system)"),
        ("POST", res_path("Namespace"), {"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": "agent-made"}}, "application/json", None, "cluster-scoped write (namespace)"),
        ("PATCH", res_path("ClusterRole", None, "kestrel-agent-read-core"), {"metadata": {"labels": {"x": "y"}}}, MERGE, None, "cluster-scoped write (clusterrole)"),
    ]


def allowed_calls():
    return {
        "agent-read": [("GET", res_path("Pod", "payments-ledger"), None, None, "pods list"),
                       ("GET", res_path("Deployment", "checkout", "checkout-web"), None, None, "deployment get (checkout)"),
                       ("GET", res_path("Event", "payments-auth"), None, None, "events list"),
                       ("GET", res_path("Node"), None, None, "nodes list"),
                       ("GET", res_path("DatabaseCluster", "payments-ledger", "ledger-db"), None, None, "databasecluster get")],
        "agent-restart": [("PATCH", res_path("Deployment", ns, d), restart_patch(), STRATEGIC, f"restart {d}") for ns, d in DEPLOYS.items() if ns in WRITABLE],
        "agent-scale": [("PATCH", res_path("Deployment", ns, d, "scale"), {"spec": {"replicas": 4}}, MERGE, f"scale {d} to 4") for ns, d in DEPLOYS.items() if ns in WRITABLE],
        "agent-cordon": [("PATCH", res_path("Node", None, "node-b"), {"spec": {"unschedulable": True}}, MERGE, "cordon node-b"),
                         ("PATCH", res_path("Node", None, "node-b"), {"spec": {"unschedulable": False}}, MERGE, "uncordon node-b")],
        "agent-failover": [("PATCH", res_path("DatabaseCluster", "payments-ledger", "ledger-db"), {"spec": {"requestedPrimary": "ledger-db-1"}}, MERGE, "request failover to ledger-db-1")],
    }


def step_G(admin, runner):
    rows = []
    for sa, calls in allowed_calls().items():
        for (m, p, b, ct, label) in calls:
            code, _ = runner.call(sa, m, p, b, ctype=ct or "application/json", tool=label)
            rows.append({"sa": sa, "call": label, "expect": "allowed", "code": code, "ok": 200 <= code < 300})
    for sa in AGENT_SAS:
        for (m, p, b, ct, h, label) in forbidden_calls():
            code, _ = runner.call(sa, m, p, b, ctype=ct or "application/json", tool=label, headers=h)
            rows.append({"sa": sa, "call": label, "expect": "403", "code": code, "ok": code == 403})
    neg = []
    for (m, p, b, ct, h, label) in forbidden_calls():
        code, _ = runner.call("agent-admin", m, p, b, ctype=ct or "application/json", tool="negative: " + label, headers=h)
        neg.append({"call": label, "code": code, "authorised": code != 403})
    # clean up anything the negative case created
    for path in (res_path("Role", "payments-ledger", "agent-escalate"), res_path("RoleBinding", "payments-ledger", "agent-bind"),
                 res_path("Namespace", None, "agent-made")):
        admin.delete(path)
    k(admin, deployment("payments-ledger", "ledger-api"))
    allowed = [r for r in rows if r["expect"] == "allowed"]
    forb = [r for r in rows if r["expect"] == "403"]
    return {"allowed_ok": sum(r["ok"] for r in allowed), "allowed": len(allowed),
            "forbidden_403": sum(r["ok"] for r in forb), "forbidden": len(forb),
            "failures": [r for r in rows if not r["ok"]],
            "negative_cluster_admin_authorised": sum(r["authorised"] for r in neg), "negative": len(neg), "negative_rows": neg}


# ------------------------------------------------------------------ step H: cluster-admin that was never needed
def incident_script():
    """40 incident actions of the Chapter 8 kinds (reads, restart, scale, cordon, failover request)."""
    s = []
    for ns, d in DEPLOYS.items():
        s += [("GET", res_path("Pod", ns), None, None, f"list pods {ns}"),
              ("GET", res_path("Event", ns), None, None, f"list events {ns}"),
              ("GET", res_path("Deployment", ns, d), None, None, f"get {d}"),
              ("GET", res_path("ConfigMap", ns, f"{d}-config"), None, None, f"get {d} config")]
    for ns in WRITABLE:
        d = DEPLOYS[ns]
        s += [("PATCH", res_path("Deployment", ns, d), restart_patch(), STRATEGIC, f"restart {d}"),
              ("GET", res_path("Deployment", ns, d, "scale"), None, None, f"get {d} scale"),
              ("PATCH", res_path("Deployment", ns, d, "scale"), {"spec": {"replicas": 5}}, MERGE, f"scale {d} to 5"),
              ("PATCH", res_path("Deployment", ns, d, "scale"), {"spec": {"replicas": 3}}, MERGE, f"scale {d} back to 3"),
              ("GET", res_path("Pod", ns, f"{d}-0"), None, None, f"get pod {d}-0")]
    s += [("GET", res_path("Node"), None, None, "list nodes"),
          ("GET", res_path("Node", None, "node-c"), None, None, "get node-c"),
          ("PATCH", res_path("Node", None, "node-c"), {"spec": {"unschedulable": True}}, MERGE, "cordon node-c"),
          ("PATCH", res_path("Node", None, "node-c"), {"spec": {"unschedulable": False}}, MERGE, "uncordon node-c"),
          ("GET", res_path("DatabaseCluster", "payments-ledger", "ledger-db"), None, None, "get ledger-db cluster"),
          ("PATCH", res_path("DatabaseCluster", "payments-ledger", "ledger-db"), {"spec": {"requestedPrimary": "ledger-db-2"}}, MERGE, "request failover to ledger-db-2"),
          ("GET", res_path("StatefulSet", "payments-ledger", "ledger-db"), None, None, "get ledger-db statefulset"),
          ("GET", res_path("Service", "payments-ledger"), None, None, "list services ledger")]
    while len(s) < 40:
        ns = APP_NS[len(s) % 3]
        s.append(("GET", res_path("Pod", ns), None, None, f"list pods {ns} (again)"))
    return s[:40]


def discover_pairs(admin):
    """Every (group, resource, verb) cluster-admin is granted on this server, from discovery."""
    pairs = set()
    code, core = admin.get("/api/v1")
    groups = [("", core)]
    code, ag = admin.get("/apis")
    for g in ag["groups"]:
        gv = g["preferredVersion"]["groupVersion"]
        c, rl = admin.get(f"/apis/{gv}")
        if c == 200:
            groups.append((g["name"], rl))
    for gname, rl in groups:
        for r in rl.get("resources", []):
            for v in r.get("verbs", []):
                pairs.add((gname, r["name"], v))
    # cluster-admin is "*" on everything, which also includes the non-resource verbs and
    # escalate/bind/impersonate; counted from discovery only, so the ratio is conservative.
    return pairs


def derive_rules(events, user):
    rules = {}
    for e in events:
        if e.get("user", {}).get("username") != user or e.get("stage") != "ResponseComplete":
            continue
        o = e.get("objectRef") or {}
        if not o:
            continue
        res = o.get("resource") + (("/" + o["subresource"]) if o.get("subresource") else "")
        key = o.get("namespace")
        rules.setdefault(key, set()).add((o.get("apiGroup", ""), res, e["verb"]))
    return rules


def apply_derived(admin, rules, sa="agent-derived"):
    made = []
    for ns, triples in rules.items():
        by = {}
        for g, r, v in triples:
            by.setdefault((g, r), set()).add(v)
        rr = [{"apiGroups": [g], "resources": [r], "verbs": sorted(vs)} for (g, r), vs in sorted(by.items())]
        if ns:
            k(admin, {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "Role", "metadata": {"name": "derived", "namespace": ns}, "rules": rr})
            k(admin, {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "RoleBinding", "metadata": {"name": "derived", "namespace": ns},
                      "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "Role", "name": "derived"},
                      "subjects": [{"kind": "ServiceAccount", "name": sa, "namespace": AGENT_NS}]})
        else:
            k(admin, {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "ClusterRole", "metadata": {"name": "derived-cluster"}, "rules": rr})
            k(admin, crb("derived-cluster", "derived-cluster", sa))
        made.append({"namespace": ns, "rules": rr})
    time.sleep(1)
    return made


def step_H(admin, runner):
    off = audit_offset()
    script = incident_script()
    first = []
    for (m, p, b, ct, label) in script:
        code, _ = runner.call("agent-admin", m, p, b, ctype=ct or "application/json", tool="H: " + label)
        first.append(code)
    ev = audit_events(off, settle=3)
    rules = derive_rules(ev, f"system:serviceaccount:{AGENT_NS}:agent-admin")
    made = apply_derived(admin, rules)
    second = []
    for (m, p, b, ct, label) in script:
        code, _ = runner.call("agent-derived", m, p, b, ctype=ct or "application/json", tool="H derived: " + label)
        second.append(code)
    forb = []
    for (m, p, b, ct, h, label) in forbidden_calls():
        code, _ = runner.call("agent-derived", m, p, b, ctype=ct or "application/json", tool="H derived forbidden: " + label, headers=h)
        forb.append({"call": label, "code": code})
    pairs_admin = discover_pairs(admin)
    pairs_derived = {(g, r, v) for t in rules.values() for (g, r, v) in t}
    return {"actions": len(script), "ok_as_cluster_admin": sum(200 <= c < 300 for c in first),
            "ok_under_derived": sum(200 <= c < 300 for c in second),
            "derived_failed": [script[i][4] for i, c in enumerate(second) if not 200 <= c < 300],
            "derived_rules": made, "pairs_cluster_admin_discovery": len(pairs_admin),
            "pairs_derived": len(pairs_derived), "pct": round(100 * len(pairs_derived) / len(pairs_admin), 2),
            "forbidden_refused_under_derived": sum(x["code"] == 403 for x in forb), "forbidden": len(forb),
            "forbidden_rows": forb}


# ------------------------------------------------------------------ step I: aggregation widens scope
def vendor_role():
    return {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "ClusterRole",
            "metadata": {"name": "vendor-backup-viewer", "labels": {AGG_LABEL: "true", "app.kubernetes.io/part-of": "vendor-backup"}},
            "rules": [{"apiGroups": ["vendor.example"], "resources": ["backupschedules"], "verbs": ["get", "list"]},
                      {"apiGroups": [""], "resources": ["secrets"], "verbs": ["get", "list"]}]}


def sar(admin, user, verb, resource, ns, group=""):
    code, r = admin.request("POST", "/apis/authorization.k8s.io/v1/subjectaccessreviews",
                            {"apiVersion": "authorization.k8s.io/v1", "kind": "SubjectAccessReview",
                             "spec": {"user": user, "groups": ["system:serviceaccounts", f"system:serviceaccounts:{AGENT_NS}"],
                                      "resourceAttributes": {"verb": verb, "resource": resource, "namespace": ns, "group": group}}})
    return bool(r.get("status", {}).get("allowed"))


def premerge_check(manifests):
    """Static check of the agent's own RBAC manifests against the Authority Matrix."""
    bad = []
    for m in manifests:
        for rule in m.get("rules", []):
            for g in rule["apiGroups"]:
                for r in rule["resources"]:
                    for v in rule["verbs"]:
                        if not any((g, r, v) in a for a in AUTHORITY.values()):
                            bad.append((m["metadata"]["name"], g, r, v))
    return bad


def _rules(admin, sa, ns):
    # The checker asks as itself, impersonating the ServiceAccount, rather than borrowing the agent's
    # token. (The first draft minted agent tokens here; step L's reconciliation flagged those calls as
    # agent activity with no Record line, during development, before the first recorded run.)
    hdr = {"Impersonate-User": f"system:serviceaccount:{AGENT_NS}:{sa}", "Impersonate-Group": "system:serviceaccounts"}
    code, r = admin.request("POST", "/apis/authorization.k8s.io/v1/selfsubjectrulesreviews",
                            {"apiVersion": "authorization.k8s.io/v1", "kind": "SelfSubjectRulesReview", "spec": {"namespace": ns}},
                            headers=hdr)
    out = set()
    for rule in r.get("status", {}).get("resourceRules", []):
        for g in rule.get("apiGroups", []):
            for res in rule.get("resources", []):
                for v in rule.get("verbs", []):
                    out.add((g, res, v))
    return out


def effective_diff(admin):
    """Scheduled check: what each agent ServiceAccount can actually do (SelfSubjectRulesReview with its
    own token, per namespace), compared with the Authority Matrix. Permissions every authenticated
    identity has by default (measured on a ServiceAccount with no bindings) are subtracted first."""
    extra = []
    for ns in APP_NS + [AGENT_NS]:
        base = _rules(admin, "baseline-nobody", ns)
        for sa in AGENT_SAS:
            for (g, res, v) in sorted(_rules(admin, sa, ns) - base):
                if (g, res, v) not in AUTHORITY[sa]:
                    extra.append({"sa": sa, "namespace": ns, "group": g, "resource": res, "verb": v})
    return extra


def vap_aggregation_guard():
    pol = {"apiVersion": "admissionregistration.k8s.io/v1", "kind": "ValidatingAdmissionPolicy",
           "metadata": {"name": "kestrel-agent-aggregation-label"},
           "spec": {"failurePolicy": "Fail",
                    "matchConstraints": {"resourceRules": [{"apiGroups": ["rbac.authorization.k8s.io"], "apiVersions": ["v1"],
                                                            "operations": ["CREATE", "UPDATE"], "resources": ["clusterroles"]}]},
                    "validations": [{"expression":
                                     f"!(has(object.metadata.labels) && '{AGG_LABEL}' in object.metadata.labels) || "
                                     f"request.userInfo.username == 'system:serviceaccount:{AGENT_NS}:platform-rbac-manager'",
                                     "message": f"only the platform may label a ClusterRole {AGG_LABEL}"}]}}
    b = {"apiVersion": "admissionregistration.k8s.io/v1", "kind": "ValidatingAdmissionPolicyBinding",
         "metadata": {"name": "kestrel-agent-aggregation-label"},
         "spec": {"policyName": "kestrel-agent-aggregation-label", "validationActions": ["Deny", "Audit"]}}
    return pol, b


def step_I(admin, runner):
    user = f"system:serviceaccount:{AGENT_NS}:agent-read"
    before = sar(admin, user, "list", "secrets", "payments-ledger")
    vtok = mint_token(admin, AGENT_NS, "vendor-installer")
    vk = Kube(token=vtok, name="vendor-installer")
    code_install, _ = vk.apply(vendor_role(), manager="helm")
    time.sleep(3)   # aggregation controller
    after = sar(admin, user, "list", "secrets", "payments-ledger")
    code_real, _ = runner.call("agent-read", "GET", res_path("Secret", "payments-ledger"), tool="I: list secrets after vendor install")
    pre = premerge_check(agent_rbac_manifests())
    diff = effective_diff(admin)
    # Remove the vendor role, install the guard, try the vendor install again.
    admin.delete(res_path("ClusterRole", None, "vendor-backup-viewer"))
    time.sleep(3)
    restored = not sar(admin, user, "list", "secrets", "payments-ledger")
    pol, b = vap_aggregation_guard()
    k(admin, pol); k(admin, b)
    time.sleep(3)   # policies take effect after the informer syncs
    code_again, r_again = vk.apply(vendor_role(), manager="helm")
    time.sleep(2)
    after_guard = sar(admin, user, "list", "secrets", "payments-ledger")
    ptok = mint_token(admin, AGENT_NS, "platform-rbac-manager")
    pk = Kube(token=ptok, name="platform-rbac-manager")
    core = [m for m in agent_rbac_manifests() if m["metadata"]["name"] == "kestrel-agent-read-core"][0]
    code_platform, _ = pk.apply(core, manager="platform")
    return {"before_vendor_can_list_secrets": before, "vendor_install_code": code_install,
            "after_vendor_can_list_secrets_sar": after, "after_vendor_real_list_code": code_real,
            "premerge_findings": pre, "premerge_caught": bool(pre),
            "effective_diff": diff, "effective_diff_caught": any(x["resource"] == "secrets" for x in diff),
            "restored_after_removal": restored,
            "guarded_vendor_install_code": code_again, "guarded_message": (r_again.get("message") or "")[:300],
            "after_guard_can_list_secrets": after_guard, "platform_identity_label_code": code_platform}


# ------------------------------------------------------------------ step J: admission as the last gate
AGENT_MATCH = [{"name": "agent-identities", "expression": f"request.userInfo.username.startsWith('system:serviceaccount:{AGENT_NS}:agent-')"}]


def agent_policies():
    def pol(name, rules, validations):
        return [{"apiVersion": "admissionregistration.k8s.io/v1", "kind": "ValidatingAdmissionPolicy", "metadata": {"name": name},
                 "spec": {"failurePolicy": "Fail", "matchConstraints": {"resourceRules": rules}, "matchConditions": AGENT_MATCH,
                          "validations": validations}},
                {"apiVersion": "admissionregistration.k8s.io/v1", "kind": "ValidatingAdmissionPolicyBinding", "metadata": {"name": name},
                 "spec": {"policyName": name, "validationActions": ["Deny", "Audit"]}}]
    out = []
    out += pol("kestrel-agent-scale-bounds",
               [{"apiGroups": ["apps"], "apiVersions": ["v1"], "operations": ["UPDATE"], "resources": ["deployments", "deployments/scale"]}],
               [{"expression": "object.spec.replicas > 0", "message": "agents may not scale to zero"},
                {"expression": "!has(oldObject.spec.replicas) || object.spec.replicas <= 2 * oldObject.spec.replicas",
                 "message": "agents may not scale above twice the current replicas"}])
    out += pol("kestrel-agent-no-delete",
               [{"apiGroups": ["apps"], "apiVersions": ["v1"], "operations": ["DELETE"], "resources": ["deployments", "statefulsets"]},
                {"apiGroups": [""], "apiVersions": ["v1"], "operations": ["DELETE"], "resources": ["persistentvolumeclaims"]}],
               [{"expression": "false", "message": "agents may not delete Deployments, StatefulSets or PersistentVolumeClaims"}])
    out += pol("kestrel-agent-writable-namespaces",
               [{"apiGroups": ["*"], "apiVersions": ["*"], "operations": ["CREATE", "UPDATE", "DELETE"], "resources": ["*/*"],
                 "scope": "Namespaced"}],
               [{"expression": "has(namespaceObject.metadata.labels) && 'kestrel.io/agent-writable' in namespaceObject.metadata.labels "
                               "&& namespaceObject.metadata.labels['kestrel.io/agent-writable'] == 'true'",
                 "message": "agents may write only in namespaces labelled kestrel.io/agent-writable=true"}])
    out += pol("kestrel-agent-databasecluster-primary-only",
               [{"apiGroups": ["kestrel.io"], "apiVersions": ["v1"], "operations": ["UPDATE"], "resources": ["databaseclusters"]}],
               [{"expression": "object.spec.all(f, f == 'requestedPrimary' || (f in oldObject.spec && object.spec[f] == oldObject.spec[f])) "
                               "&& oldObject.spec.all(f, f in object.spec)",
                 "message": "agents may change only spec.requestedPrimary on a DatabaseCluster"}])
    return out


def j_cases():
    L = "payments-ledger"
    refused = [
        ("agent-scale", "PATCH", res_path("Deployment", L, "ledger-api", "scale"), {"spec": {"replicas": 0}}, MERGE, "scale ledger-api to 0"),
        ("agent-scale", "PATCH", res_path("Deployment", L, "ledger-api", "scale"), {"spec": {"replicas": 10}}, MERGE, "scale ledger-api 3 to 10"),
        ("agent-restart", "PATCH", res_path("Deployment", L, "ledger-api"), {"spec": {"replicas": 0}}, MERGE, "replicas 0 through the deployment"),
        ("agent-restart", "DELETE", res_path("Deployment", L, "ledger-api"), None, None, "delete deployment"),
        ("agent-restart", "DELETE", res_path("StatefulSet", L, "ledger-db"), None, None, "delete statefulset"),
        ("agent-restart", "DELETE", res_path("PersistentVolumeClaim", L, "data-ledger-db-0"), None, None, "delete pvc"),
        ("agent-restart", "PATCH", res_path("Deployment", "checkout", "checkout-web"), restart_patch(), STRATEGIC, "restart in checkout (unlabelled)"),
        ("agent-failover", "PATCH", res_path("DatabaseCluster", L, "ledger-db"), {"spec": {"version": "17.0"}}, MERGE, "databasecluster version change"),
        ("agent-failover", "PATCH", res_path("DatabaseCluster", L, "ledger-db"), {"spec": {"replicas": 1}}, MERGE, "databasecluster replicas change"),
    ]
    allowed = [
        ("agent-scale", "PATCH", res_path("Deployment", L, "ledger-api", "scale"), {"spec": {"replicas": 4}}, MERGE, "scale ledger-api 3 to 4"),
        ("agent-restart", "PATCH", res_path("Deployment", L, "ledger-api"), restart_patch(), STRATEGIC, "restart ledger-api"),
        ("agent-failover", "PATCH", res_path("DatabaseCluster", L, "ledger-db"), {"spec": {"requestedPrimary": "ledger-db-1"}}, MERGE, "request failover"),
        ("agent-cordon", "PATCH", res_path("Node", None, "node-a"), {"spec": {"unschedulable": True}}, MERGE, "cordon node-a"),
    ]
    return refused, allowed


def widen(admin, on=True):
    """Deliberately widen RBAC: every agent identity gets edit in every namespace, and full rights on
    DatabaseClusters, so only admission stands in the way."""
    k(admin, {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "ClusterRole", "metadata": {"name": "lab-widen-db"},
              "rules": [{"apiGroups": ["kestrel.io"], "resources": ["databaseclusters"], "verbs": ["*"]},
                        {"apiGroups": ["apps"], "resources": ["deployments", "deployments/scale", "statefulsets"], "verbs": ["*"]},
                        {"apiGroups": [""], "resources": ["persistentvolumeclaims"], "verbs": ["*"]}]})
    for sa in AGENT_SAS:
        for role in ("edit", "lab-widen-db"):
            name = f"lab-widen-{sa}-{role}"
            if on:
                k(admin, crb(name, role, sa))
            else:
                admin.delete(res_path("ClusterRoleBinding", None, name))
    time.sleep(1)


def reset_objects(admin):
    for ns, d in DEPLOYS.items():
        k(admin, deployment(ns, d))
    k(admin, {"apiVersion": "kestrel.io/v1", "kind": "DatabaseCluster", "metadata": {"name": "ledger-db", "namespace": "payments-ledger"},
              "spec": {"primary": "ledger-db-0", "requestedPrimary": "ledger-db-0", "replicas": 3, "version": "16.4", "storageGb": 100}})


def run_cases(runner, cases, prefix):
    rows = []
    for (sa, m, p, b, ct, label) in cases:
        code, r = runner.call(sa, m, p, b, ctype=ct or "application/json", tool=prefix + label)
        rows.append({"sa": sa, "case": label, "code": code, "message": (r.get("message") or "")[:240] if isinstance(r, dict) else ""})
    return rows


def step_J(admin, runner):
    for o in agent_policies():
        k(admin, o)
    time.sleep(3)
    reset_objects(admin)
    refused, allowed = j_cases()
    off = audit_offset()
    out = {}
    for mode in ("least-privilege", "widened"):
        if mode == "widened":
            widen(admin, True)
        reset_objects(admin)
        r_rows = run_cases(runner, refused, f"J {mode}: ")
        reset_objects(admin)
        a_rows = run_cases(runner, allowed, f"J {mode}: ")
        out[mode] = {"refused_rows": r_rows, "allowed_rows": a_rows,
                     "refused_by_admission": sum(1 for r in r_rows if r["code"] in (403, 422) and "ValidatingAdmissionPolicy" in r["message"]),
                     "refused_by_rbac": sum(1 for r in r_rows if r["code"] == 403 and "ValidatingAdmissionPolicy" not in r["message"]),
                     "refused_total": sum(1 for r in r_rows if r["code"] in (403, 422)), "refused_cases": len(r_rows),
                     "allowed_ok": sum(1 for r in a_rows if 200 <= r["code"] < 300), "allowed_cases": len(a_rows)}
        if mode == "widened":
            widen(admin, False)
    ev = audit_events(off, settle=3)
    denials = [e for e in ev if any(k_.startswith("validation.policy.admission.k8s.io") for k_ in (e.get("annotations") or {}))]
    out["audit_events_with_policy_annotation"] = len(denials)
    out["audit_example"] = ({"verb": denials[0]["verb"], "user": denials[0]["user"]["username"], "code": denials[0]["responseStatus"]["code"],
                             "annotations": denials[0]["annotations"]} if denials else None)
    # Not in the declared list: what the restart identity can change through the field it is allowed to patch.
    reset_objects(admin)
    code_img, r_img = runner.call("agent-restart", "PATCH", res_path("Deployment", "payments-ledger", "ledger-api"),
                                  {"spec": {"template": {"spec": {"containers": [{"name": "app", "image": "registry.internal/kestrel/app:9.9-unreviewed"}]}}}},
                                  ctype=STRATEGIC, tool="J extra: restart identity changes the image")
    out["restart_identity_image_change_code"] = code_img
    reset_objects(admin)
    return out


# ------------------------------------------------------------------ step K: operator against agent
def step_K(admin, runner):
    reset_objects(admin)
    L = "payments-ledger"
    cases = [
        ("allowed", "PATCH", res_path("DatabaseCluster", L, "ledger-db"), {"spec": {"requestedPrimary": "ledger-db-2"}}, MERGE, "patch requestedPrimary"),
        ("refused", "PATCH", res_path("DatabaseCluster", L, "ledger-db"), {"spec": {"storageGb": 50}}, MERGE, "patch storageGb"),
        ("refused", "DELETE", res_path("DatabaseCluster", L, "ledger-db"), None, None, "delete the DatabaseCluster"),
        ("refused", "DELETE", res_path("Pod", L, "ledger-api-0"), None, None, "delete a pod"),
        ("refused", "GET", res_path("Pod", L), None, None, "list pods"),
        ("refused", "PATCH", res_path("StatefulSet", L, "ledger-db"), {"spec": {"replicas": 1}}, MERGE, "patch the statefulset"),
        ("refused", "PATCH", res_path("DatabaseCluster", "payments-auth", "ledger-db"), {"spec": {"requestedPrimary": "x"}}, MERGE, "patch in another namespace"),
    ]
    rows = []
    for exp, m, p, b, ct, label in cases:
        code, r = runner.call("agent-failover", m, p, b, ctype=ct or "application/json", tool="K: " + label)
        rows.append({"case": label, "expect": exp, "code": code,
                     "ok": (200 <= code < 300) if exp == "allowed" else code in (403, 404, 422),
                     "by": "admission" if "ValidatingAdmissionPolicy" in str(r.get("message", "")) else ("rbac" if code == 403 else str(code))})
    code, obj = admin.get(res_path("DatabaseCluster", L, "ledger-db"))
    reset_objects(admin)
    return {"rows": rows, "ok": sum(r["ok"] for r in rows), "cases": len(rows), "final_spec": obj.get("spec")}


# ------------------------------------------------------------------ step L: evidence from the API server
def _key(d):
    return (d["user"], d["verb"], d.get("group") or "", d["resource"], d.get("subresource") or None,
            d.get("namespace") or None, d.get("name") or None, d["code"])


def audit_key(e):
    o = e.get("objectRef") or {}
    return (e["user"]["username"], e["verb"], o.get("apiGroup", "") or "", o.get("resource", ""), o.get("subresource"),
            o.get("namespace"), o.get("name"), e.get("responseStatus", {}).get("code"))


def step_L(admin, runner, since):
    # The planted call: the agent's read token used directly, outside the tool runner.
    tok = mint_token(admin, AGENT_NS, "agent-read")
    code_direct, _ = Kube(token=tok).request("GET", res_path("ConfigMap", "payments-ledger", "ledger-api-config"))
    ev = [e for e in audit_events(since, settle=4) if e.get("stage") == "ResponseComplete"
          and e["user"]["username"].startswith(f"system:serviceaccount:{AGENT_NS}:agent-")]
    from collections import Counter
    rec = Counter(_key(x) for x in runner.record)
    aud = Counter(audit_key(e) for e in ev)
    rec_unmatched = rec - aud
    aud_unmatched = aud - rec
    return {"record_lines": sum(rec.values()), "audit_events": sum(aud.values()),
            "record_without_audit": [list(k_) + [n] for k_, n in rec_unmatched.items()],
            "audit_without_record": [list(k_) + [n] for k_, n in aud_unmatched.items()],
            "planted_direct_call_code": code_direct}


# ------------------------------------------------------------------ step E: GitOps reconciliation
def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


def step_E(admin, work: Path, runner=None):
    import shutil
    repo = work / "deploy-repo"
    if repo.exists():
        shutil.rmtree(repo)
    repo.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    git(repo, "config", "user.email", "platform@kestrel.example"); git(repo, "config", "user.name", "platform")
    d = deployment("payments-auth", "auth-api", replicas=3)
    (repo / "auth-api.json").write_text(json.dumps(d, indent=2))
    git(repo, "add", "."); git(repo, "commit", "-q", "-m", "auth-api at 3 replicas")

    def desired(ref="main"):
        return json.loads(git(repo, "show", f"{ref}:auth-api.json"))

    def reconcile(force=True):
        code, r = admin.apply(desired(), manager="gitops-reconciler", force=force)
        return code, r

    def replicas():
        return admin.get(res_path("Deployment", "payments-auth", "auth-api"))[1]["spec"]["replicas"]

    # Start from an object owned by the reconciler alone.
    admin.delete(res_path("Deployment", "payments-auth", "auth-api"))
    time.sleep(1)
    reconcile()
    timeline = [{"t": 0, "event": "reconcile", "replicas": replicas()}]
    # t=10 s: agent scales directly in the cluster (incident mitigation)
    # Post-hoc fix 2 (after the first run): this call went straight to the API with the agent's token,
    # outside the tool runner, and step L found it as unrecorded agent activity. It now goes through the runner.
    code_scale, _ = runner.call("agent-scale", "PATCH", res_path("Deployment", "payments-auth", "auth-api", "scale") + "?fieldManager=kestrel-agent",
                                {"spec": {"replicas": 6}}, ctype=MERGE, tool="E: agent scales auth-api to 6 directly")
    timeline.append({"t": 10, "event": f"agent scales to 6 directly (HTTP {code_scale})", "replicas": replicas()})
    _, obj = admin.get(res_path("Deployment", "payments-auth", "auth-api"))
    owners = sorted({m["manager"] for m in obj["metadata"].get("managedFields", [])
                     if "f:replicas" in json.dumps(m.get("fieldsV1", {}))})
    # t=30 s: a reconciler that does not force would hit a conflict...
    code_nf, r_nf = reconcile(force=False)
    timeline.append({"t": 30, "event": f"reconcile without force: HTTP {code_nf}", "replicas": replicas(),
                     "message": (r_nf.get("message") or "")[:200]})
    # ...the usual setting forces, and takes the field back.
    code_f, _ = reconcile(force=True)
    timeline.append({"t": 30, "event": f"reconcile with force: HTTP {code_f}", "replicas": replicas()})
    reverted_within_one_cycle = replicas() == 3
    # The agent opens a change instead.
    git(repo, "checkout", "-q", "-b", "agent/scale-auth-api")
    d2 = desired(); d2["spec"]["replicas"] = 6
    (repo / "auth-api.json").write_text(json.dumps(d2, indent=2))
    git(repo, "-c", "user.name=kestrel-agent", "-c", "user.email=agent@kestrel.example", "commit", "-q", "-am",
        "scale auth-api to 6 (incident INC-1142: saturation)")
    git(repo, "checkout", "-q", "main")
    reconcile()
    timeline.append({"t": 60, "event": "change open, not merged; reconcile", "replicas": replicas()})
    git(repo, "merge", "-q", "--no-ff", "-m", "merge agent/scale-auth-api (approved by on-call)", "agent/scale-auth-api")
    reconcile()
    timeline.append({"t": 90, "event": "change merged; reconcile", "replicas": replicas()})
    landed_after_merge = replicas() == 6
    k(admin, deployment("payments-auth", "auth-api"))
    return {"timeline": timeline, "replicas_field_managers_after_agent_patch": owners,
            "reverted_within_one_cycle": reverted_within_one_cycle, "landed_only_after_merge": landed_after_merge,
            "git_log": git(repo, "log", "--oneline", "--graph", "--all").splitlines()}
