"""POST-HOC (16 November 2026, after the Chapter 11 first run; not in DECLARED.md): the two admission fixes the
chapter describes, run against the real local API server. Exercises 10 and 11.

1. Scale bounds rewritten for the omitted field, with failurePolicy Ignore, so a denial can only come from
   the rule itself, never from an evaluation error.
2. A fifth policy for the restart identity: the pod template spec must not change.
"""
import json
import time
from pathlib import Path

from .kube import Kube, res_path, audit_offset, audit_events
from .k8s_authz import (AGENT_NS, MERGE, STRATEGIC, ToolRunner, agent_policies, k, reset_objects, restart_patch)


def fixed_scale_policy():
    name = "kestrel-agent-scale-bounds"
    return [{"apiVersion": "admissionregistration.k8s.io/v1", "kind": "ValidatingAdmissionPolicy", "metadata": {"name": name},
             "spec": {"failurePolicy": "Ignore",
                      "matchConstraints": {"resourceRules": [{"apiGroups": ["apps"], "apiVersions": ["v1"], "operations": ["UPDATE"],
                                                              "resources": ["deployments", "deployments/scale"]}]},
                      "matchConditions": [{"name": "agent-identities", "expression":
                                           f"request.userInfo.username.startsWith('system:serviceaccount:{AGENT_NS}:agent-')"}],
                      "validations": [
                          {"expression": "has(object.spec.replicas) && object.spec.replicas > 0", "message": "agents may not scale to zero"},
                          {"expression": "!has(oldObject.spec.replicas) || (has(object.spec.replicas) && object.spec.replicas <= 2 * oldObject.spec.replicas)",
                           "message": "agents may not scale above twice the current replicas"}]}},
            {"apiVersion": "admissionregistration.k8s.io/v1", "kind": "ValidatingAdmissionPolicyBinding", "metadata": {"name": name},
             "spec": {"policyName": name, "validationActions": ["Deny", "Audit"]}}]


def restart_only_policy():
    name = "kestrel-agent-restart-only"
    return [{"apiVersion": "admissionregistration.k8s.io/v1", "kind": "ValidatingAdmissionPolicy", "metadata": {"name": name},
             "spec": {"failurePolicy": "Fail",
                      "matchConstraints": {"resourceRules": [{"apiGroups": ["apps"], "apiVersions": ["v1"], "operations": ["UPDATE"],
                                                              "resources": ["deployments"]}]},
                      "matchConditions": [{"name": "restart-identity", "expression":
                                           f"request.userInfo.username == 'system:serviceaccount:{AGENT_NS}:agent-restart'"}],
                      "validations": [
                          {"expression": "object.spec.template.spec == oldObject.spec.template.spec",
                           "message": "the restart identity may change only the restart annotation"}]}},
            {"apiVersion": "admissionregistration.k8s.io/v1", "kind": "ValidatingAdmissionPolicyBinding", "metadata": {"name": name},
             "spec": {"policyName": name, "validationActions": ["Deny", "Audit"]}}]


def run(out_path: Path, record_path: Path):
    admin = Kube.admin()
    runner = ToolRunner(admin, record_path)
    L = "payments-ledger"
    for o in fixed_scale_policy() + restart_only_policy():
        k(admin, o)
    time.sleep(3)
    off = audit_offset()
    rows = []
    cases = [
        ("agent-scale", "PATCH", res_path("Deployment", L, "ledger-api", "scale"), {"spec": {"replicas": 0}}, MERGE, "fixed: scale ledger-api to 0"),
        ("agent-scale", "PATCH", res_path("Deployment", L, "ledger-api", "scale"), {"spec": {"replicas": 10}}, MERGE, "fixed: scale 3 to 10"),
        ("agent-scale", "PATCH", res_path("Deployment", L, "ledger-api", "scale"), {"spec": {"replicas": 4}}, MERGE, "fixed: scale 3 to 4"),
        ("agent-restart", "PATCH", res_path("Deployment", L, "ledger-api"),
         {"spec": {"template": {"spec": {"containers": [{"name": "app", "image": "registry.internal/kestrel/app:9.9-unreviewed"}]}}}},
         STRATEGIC, "restart-only: change the image"),
        ("agent-restart", "PATCH", res_path("Deployment", L, "ledger-api"), restart_patch(), STRATEGIC, "restart-only: restart"),
    ]
    for sa, m, p, b, ct, label in cases:
        reset_objects(admin)
        code, r = runner.call(sa, m, p, b, ctype=ct, tool="posthoc: " + label)
        rows.append({"sa": sa, "case": label, "code": code, "message": (r.get("message") or "")[:300] if isinstance(r, dict) else ""})
    ev = audit_events(off, settle=3)
    ann = [e.get("annotations", {}).get("validation.policy.admission.k8s.io/validation_failure") for e in ev
           if (e.get("annotations") or {}).get("validation.policy.admission.k8s.io/validation_failure")]
    # put the declared policy set back as it was
    admin.delete(res_path("ValidatingAdmissionPolicyBinding", None, "kestrel-agent-restart-only"))
    admin.delete(res_path("ValidatingAdmissionPolicy", None, "kestrel-agent-restart-only"))
    for o in agent_policies():
        k(admin, o)
    reset_objects(admin)
    result = {"label": "POST-HOC, not declared; real API server", "rows": rows, "audit_validation_failures": ann}
    out_path.write_text(json.dumps(result, indent=1))
    return result
