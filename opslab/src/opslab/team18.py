"""Chapter 18, first movement: the team's operating model as code, checked against the cluster.

O1 registry check, O2 admission on agent ServiceAccounts, O3 routing over a quarter, O4 on-call load, O5
decision rights, O6 kill-switch drill, FIX-1. Declared in 04-code/ch18/DECLARED.md before this code existed.
Real: the kube-apiserver (ServiceAccounts, ValidatingAdmissionPolicy, RBAC, TokenRequest, audit log).
Synthetic (seed 2026): alert and page arrivals, acknowledgement times, escalation choices."""
from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np

from .kube import Kube, audit_events, audit_offset, mint_token, res_path

DOCS = Path(__file__).resolve().parents[2] / "docs"
NS = "ch18-team"
SEED = 2026
LABEL = "opslab.io/agent"
REQUIRED = ("opslab.io/owner", "opslab.io/oncall", "opslab.io/tier")
# weekly alert rates per agent (synthetic)
RATES = {"investigator": 1.2, "remediation-agent": 0.9, "deploy-agent": 0.8, "rollback-agent": 0.3, "experiment-agent": 0.4,
         "iac-reviewer": 0.5, "cost-reporter": 0.2, "capacity-forecaster": 0.6}
CLASS_SHARE_WRONG = 0.35        # share of an agent's alerts that are wrong-action alerts, when it has that class
WRONG_EVERY_MIN = 15            # an unacknowledged wrong-acting agent repeats its action this often


def load_model():
    return json.loads((DOCS / "operating-model.yaml").read_text()), json.loads((DOCS / "decision-rights.yaml").read_text())


# ---------------- O1 registry ----------------

def registry_check(model, cluster_agents: dict):
    findings = []
    names = {a["name"] for a in model["agents"]}
    for a in model["agents"]:
        miss = [f for f in ("owner", "rotation", "tier", "kill_switch") if not a.get(f)]
        if a.get("rotation") and a["rotation"] not in model["rotations"]:
            miss.append("rotation unknown")
        nob = [c for c in a["alert_classes"] if c not in model["runbooks"]]
        if miss:
            findings.append({"agent": a["name"], "missing": miss})
        if nob:
            findings.append({"agent": a["name"], "no_runbook": nob})
    for n in sorted(set(cluster_agents) - names):
        findings.append({"agent": n, "missing": ["not in operating model"]})
    for n in sorted(names - set(cluster_agents)):
        findings.append({"agent": n, "missing": ["not in cluster"]})
    for n, ann in sorted(cluster_agents.items()):
        miss = [k for k in REQUIRED if not ann.get(k)]
        if miss:
            findings.append({"agent": n, "cluster_annotations_missing": miss})
    return findings


def owner_findings(findings):
    """O1's declared check is about owner and rotation, not runbooks (runbook gaps are reported separately)."""
    return [f for f in findings if "missing" in f or "cluster_annotations_missing" in f]


# ---------------- cluster setup ----------------

def sa(name, ann=None, labels=None):
    md = {"name": name, "namespace": NS, "labels": {LABEL: "true", **(labels or {})}}
    if ann:
        md["annotations"] = ann
    return {"apiVersion": "v1", "kind": "ServiceAccount", "metadata": md}


def annotations_for(a):
    if not a.get("owner"):
        return None
    return {"opslab.io/owner": a["owner"], "opslab.io/oncall": a["rotation"], "opslab.io/tier": a["tier"]}


POLICY = {"apiVersion": "admissionregistration.k8s.io/v1", "kind": "ValidatingAdmissionPolicy",
          "metadata": {"name": "ch18-agent-ownership"},
          "spec": {"failurePolicy": "Fail",
                   "matchConstraints": {"resourceRules": [{"apiGroups": [""], "apiVersions": ["v1"], "operations": ["CREATE", "UPDATE"],
                                                           "resources": ["serviceaccounts"]}]},
                   "matchConditions": [{"name": "is-agent", "expression": "has(object.metadata.labels) && '" + LABEL + "' in object.metadata.labels && object.metadata.labels['" + LABEL + "'] == 'true'"}],
                   "validations": [{"expression": "has(object.metadata.annotations) && " + " && ".join(
                       f"'{k}' in object.metadata.annotations && object.metadata.annotations['{k}'] != ''" for k in REQUIRED),
                                    "message": "agent ServiceAccounts need opslab.io/owner, opslab.io/oncall and opslab.io/tier annotations",
                                    "reason": "Forbidden"}]}}
BINDING = {"apiVersion": "admissionregistration.k8s.io/v1", "kind": "ValidatingAdmissionPolicyBinding",
           "metadata": {"name": "ch18-agent-ownership"},
           "spec": {"policyName": "ch18-agent-ownership", "validationActions": ["Deny"],
                    "matchResources": {"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": NS}}}}}


def setup(k: Kube, model):
    k.delete(res_path("ValidatingAdmissionPolicyBinding", name="ch18-agent-ownership"))
    k.delete(res_path("ValidatingAdmissionPolicy", name="ch18-agent-ownership"))
    # no controller manager, so a deleted namespace would never finish terminating: clear the objects instead
    code, lst = k.get(f"/api/v1/namespaces/{NS}/serviceaccounts")
    for i in (lst.get("items", []) if code == 200 else []):
        if i["metadata"]["name"] != "default":
            k.delete(res_path("ServiceAccount", NS, i["metadata"]["name"]))
    k.apply({"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": NS}})
    for a in model["agents"]:
        k.apply(sa(a["name"], annotations_for(a)))
    k.apply({"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "Role", "metadata": {"name": "agent-act", "namespace": NS},
             "rules": [{"apiGroups": ["apps"], "resources": ["deployments"], "verbs": ["get", "list", "patch"]}]})
    for a in model["agents"]:
        k.apply({"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "RoleBinding", "metadata": {"name": a["name"], "namespace": NS},
                 "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "Role", "name": "agent-act"},
                 "subjects": [{"kind": "ServiceAccount", "name": a["name"], "namespace": NS}]})
    # the on-call's own identity: may delete RoleBindings and ServiceAccounts in the namespace, nothing else
    k.apply({"apiVersion": "v1", "kind": "ServiceAccount", "metadata": {"name": "agent-oncall", "namespace": NS}})
    k.apply({"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "Role", "metadata": {"name": "kill-switch", "namespace": NS},
             "rules": [{"apiGroups": ["rbac.authorization.k8s.io"], "resources": ["rolebindings"], "verbs": ["get", "list", "delete"]},
                       {"apiGroups": [""], "resources": ["serviceaccounts"], "verbs": ["get", "list", "delete"]}]})
    k.apply({"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "RoleBinding", "metadata": {"name": "agent-oncall", "namespace": NS},
             "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "Role", "name": "kill-switch"},
             "subjects": [{"kind": "ServiceAccount", "name": "agent-oncall", "namespace": NS}]})
    k.apply({"apiVersion": "apps/v1", "kind": "Deployment", "metadata": {"name": "drill-target", "namespace": NS},
             "spec": {"replicas": 2, "selector": {"matchLabels": {"app": "drill-target"}},
                      "template": {"metadata": {"labels": {"app": "drill-target"}},
                                   "spec": {"containers": [{"name": "app", "image": "registry.local/drill-target:r1"}]}}}})


def cluster_agents(k: Kube):
    code, lst = k.get(f"/api/v1/namespaces/{NS}/serviceaccounts?labelSelector={LABEL}%3Dtrue")
    return {i["metadata"]["name"]: i["metadata"].get("annotations", {}) for i in lst.get("items", [])}


def o2_admission(k: Kube):
    out = {}
    k.apply(POLICY); k.apply(BINDING)
    probe = sa("o2-probe-unannotated")
    code, body = None, None
    for i in range(60):                       # the policy takes a moment to become active
        code, body = k.request("POST", f"/api/v1/namespaces/{NS}/serviceaccounts", probe)
        if code != 201:
            break
        k.delete(res_path("ServiceAccount", NS, "o2-probe-unannotated")); time.sleep(0.5)
    out["policy_active_after_tries"] = i + 1
    out["create_unannotated"] = {"code": code, "reason": body.get("reason"), "message": (body.get("message") or "")[:240]}
    good = sa("o2-probe-annotated", {"opslab.io/owner": "platform", "opslab.io/oncall": "platform-oncall", "opslab.io/tier": "read"})
    c2, b2 = k.request("POST", f"/api/v1/namespaces/{NS}/serviceaccounts", good)
    out["create_annotated"] = {"code": c2}
    k.delete(res_path("ServiceAccount", NS, "o2-probe-annotated"))
    c3, b3 = k.get(res_path("ServiceAccount", NS, "capacity-forecaster"))
    out["preexisting_present"] = c3 == 200
    c4, b4 = k.request("PATCH", res_path("ServiceAccount", NS, "capacity-forecaster"), {"metadata": {"labels": {"cost-centre": "platform"}}},
                       ctype="application/merge-patch+json")
    out["label_change_on_preexisting"] = {"code": c4, "reason": b4.get("reason"), "message": (b4.get("message") or "")[:240]}
    return out


# ---------------- O3 routing ----------------

def business(t_min):
    """t in minutes from Monday 00:00 of week 1; business hours 09:30 to 18:00 Mon to Fri."""
    d = int(t_min // 1440); h = (t_min % 1440) / 60
    return d % 7 < 5 and 9.5 <= h < 18


def next_business_check(t_min):
    """The catch-all queue is looked at at 09:30 and 14:00 on working days."""
    d = int(t_min // 1440)
    for dd in range(d, d + 8):
        if dd % 7 >= 5:
            continue
        for hh in (9.5, 14.0):
            c = dd * 1440 + hh * 60
            if c > t_min:
                return c
    return t_min + 1440


def alerts(model, weeks=13, seed=SEED):
    rng = np.random.default_rng(seed)
    out = []
    for a in model["agents"]:
        n = rng.poisson(RATES[a["name"]] * weeks)
        ts = np.sort(rng.uniform(0, weeks * 7 * 1440, n))
        for t in ts:
            cls = a["alert_classes"]
            if "wrong-action" in cls and rng.random() < CLASS_SHARE_WRONG:
                c = "wrong-action"
            else:
                others = [x for x in cls if x != "wrong-action"]
                c = others[int(rng.integers(len(others)))]
            out.append({"agent": a["name"], "t": float(t), "class": c, "u": float(rng.random()), "z": float(rng.normal())})
    return sorted(out, key=lambda x: x["t"])


def route(model, al):
    agents = {a["name"]: a for a in model["agents"]}
    res = []
    for x in al:
        a = agents[x["agent"]]
        if a.get("rotation"):
            ack = float(np.exp(np.log(3.0) + 0.6 * x["z"]))           # paged: median 3 minutes
            where = a["rotation"]
        else:
            ack = next_business_check(x["t"]) - x["t"] + 20 * x["u"]   # nobody paged: someone reads the queue
            where = "catch-all"
        wrong = int(ack // WRONG_EVERY_MIN) + 1 if x["class"] == "wrong-action" else 0
        res.append({**x, "ack_min": round(ack, 1), "routed": where, "wrong_actions": wrong})
    return res


# ---------------- O4 load ----------------

def load(model, weeks=52, seed=SEED + 1, rotation="R2", runbooks=None):
    rng = np.random.default_rng(seed)
    runbooks = runbooks if runbooks is not None else model["runbooks"]
    al = alerts(model, weeks, seed)
    plat = []
    for s in range(weeks * 14):                       # 12-hour shifts; even = day (08:00 to 20:00), odd = night
        n = rng.poisson(0.55 if s % 2 == 0 else 0.25)
        plat += [{"shift": s, "kind": "platform"}] * int(n)
    agent_pages = [{"shift": int(((x["t"] - 480) % (weeks * 7 * 1440)) // 720), "kind": "agent", "class": x["class"], "u": x["u"]} for x in al]
    members = model["rotations"]["platform-oncall"]["members"]
    ae = set(model["team"]["agent_engineers"])
    out = {"rotation": rotation, "weeks": weeks}
    if rotation == "R1":
        out["oncall_share_per_agent_engineer"] = 0.5
        out["oncall_weeks_per_agent_engineer"] = weeks // 2
        return out
    # R2: week w primary members[w % 8], secondary members[(w + 4) % 8]
    per_shift = {}
    esc = 0
    for p in plat + agent_pages:
        per_shift[p["shift"]] = per_shift.get(p["shift"], 0) + 1
    for p in agent_pages:
        week = p["shift"] // 14
        primary = members[week % len(members)]
        if primary in ae:
            continue
        pr = 0.1 if p["class"] in runbooks else 0.8
        if p["u"] < pr:
            esc += 1
    weeks_on = {m: 0 for m in members}
    for w in range(weeks):
        weeks_on[members[w % 8]] += 1; weeks_on[members[(w + 4) % 8]] += 1
    over = sum(1 for s in range(weeks * 14) if per_shift.get(s, 0) > 2)
    esc_by_class = {}
    for p in agent_pages:
        primary = members[(p["shift"] // 14) % len(members)]
        if primary not in ae:
            esc_by_class[p["class"]] = esc_by_class.get(p["class"], 0) + 1
    out.update({"platform_pages": len(plat), "agent_pages": len(agent_pages), "shifts": weeks * 14, "shifts_over_2": over,
                "shifts_over_2_share": round(over / (weeks * 14), 4),
                "escalations": esc, "escalation_share": round(esc / max(1, len(agent_pages)), 4),
                "agent_pages_by_class_with_platform_primary": esc_by_class,
                "oncall_weeks": weeks_on, "oncall_share": {m: round(v / weeks, 3) for m, v in weeks_on.items()},
                "max_incidents_in_a_shift": max(per_shift.values())})
    return out


# ---------------- O5 decision rights ----------------

def decision_check(dr):
    f = []
    for d, roles in dr["decisions"].items():
        n = [r for r, v in roles.items() if v == "D"]
        unknown = [r for r in roles if r not in dr["roles"]]
        if len(n) != 1:
            f.append({"decision": d, "deciders": n})
        if unknown:
            f.append({"decision": d, "unknown_roles": unknown})
    return f


# ---------------- O6 kill switch ----------------

def o6_drill(k: Kube):
    out = {}
    agent = "remediation-agent"
    tok = mint_token(k, NS, agent, 900)
    oncall = Kube(token=mint_token(k, NS, "agent-oncall", 900), name="agent-oncall")
    ka = Kube(token=tok, name=agent)
    p = res_path("Deployment", NS, "drill-target")

    def write(i):
        return ka.request("PATCH", p, {"metadata": {"annotations": {"drill/seq": str(i)}}}, ctype="application/merge-patch+json")[0]

    out["write_before"] = write(0)
    off = audit_offset()
    t0 = time.monotonic()
    out["delete_rolebinding_code"] = oncall.delete(res_path("RoleBinding", NS, agent))[0]
    codes = []
    i = 1
    while time.monotonic() - t0 < 10:
        c = write(i); codes.append((round(time.monotonic() - t0, 3), c)); i += 1
        if c != 200:
            break
        time.sleep(0.02)
    out["after_rolebinding"] = {"first_refusal_s": codes[-1][0] if codes[-1][1] != 200 else None, "code": codes[-1][1],
                                "writes_admitted_after_delete": sum(1 for _, c in codes if c == 200)}
    # ServiceAccount deletion with a token still valid
    agent2 = "deploy-agent"
    k2 = Kube(token=mint_token(k, NS, agent2, 900), name=agent2)
    out["read_before_sa_delete"] = k2.get(p)[0]
    t1 = time.monotonic()
    out["delete_sa_code"] = oncall.delete(res_path("ServiceAccount", NS, agent2))[0]
    codes2 = []
    while time.monotonic() - t1 < 10:
        c = k2.get(p)[0]; codes2.append((round(time.monotonic() - t1, 3), c))
        if c != 200:
            break
        time.sleep(0.02)
    out["after_sa_delete"] = {"first_refusal_s": codes2[-1][0] if codes2[-1][1] != 200 else None, "code": codes2[-1][1],
                              "requests_served_after_delete": sum(1 for _, c in codes2 if c == 200)}
    ev = audit_events(off)
    dels = [e for e in ev if e.get("verb") == "delete" and e.get("stage") == "ResponseComplete"
            and (e.get("objectRef") or {}).get("namespace") == NS and (e.get("objectRef") or {}).get("resource") in ("rolebindings", "serviceaccounts")]
    out["audit_deletes"] = [{"user": e["user"]["username"], "resource": e["objectRef"]["resource"], "name": e["objectRef"].get("name"),
                             "code": (e.get("responseStatus") or {}).get("code")} for e in dels]
    return out
