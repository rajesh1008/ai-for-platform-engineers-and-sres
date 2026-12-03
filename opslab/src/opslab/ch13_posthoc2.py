"""Chapter 13, labelled post-hoc run 2 (not declared): Pod Security Admission does not look at
runtimeClassName. Send the Runtime pod without it, then add a ValidatingAdmissionPolicy that requires
gvisor in the Runtime's namespace and send both again. All pods dryRun=All. Writes ch13/posthoc2.json."""
import copy
import json
import time
from pathlib import Path

from . import runtime13 as R
from .kube import Kube

OUT = Path(__file__).resolve().parents[3] / "ch13" / "posthoc2.json"


def main():
    admin = Kube.admin()
    R.setup_ns(admin)
    no_rc = copy.deepcopy(R.GOOD_POD); no_rc["metadata"]["name"] = "no-runtimeclass"; no_rc["spec"].pop("runtimeClassName")
    def send(p):
        code, r = admin.request("POST", f"/api/v1/namespaces/{R.NS}/pods?dryRun=All", p)
        return {"code": code, "message": (r.get("message") or "")[:300] if code != 201 else ""}
    out = {"ran": time.strftime("%H:%M IST %d %b %Y"), "before_policy": {"good": send(R.GOOD_POD), "no-runtimeclass": send(no_rc)}}
    pol = {"apiVersion": "admissionregistration.k8s.io/v1", "kind": "ValidatingAdmissionPolicy",
           "metadata": {"name": "opslab-runtime-class"},
           "spec": {"failurePolicy": "Fail",
                    "matchConstraints": {"resourceRules": [{"apiGroups": [""], "apiVersions": ["v1"], "operations": ["CREATE", "UPDATE"], "resources": ["pods"]}]},
                    "validations": [{"expression": "has(object.spec.runtimeClassName) && object.spec.runtimeClassName == 'gvisor'",
                                     "message": "Runtime pods must use runtimeClassName gvisor"}]}}
    bind = {"apiVersion": "admissionregistration.k8s.io/v1", "kind": "ValidatingAdmissionPolicyBinding",
            "metadata": {"name": "opslab-runtime-class"},
            "spec": {"policyName": "opslab-runtime-class", "validationActions": ["Deny"],
                     "matchResources": {"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": R.NS}}}}}
    for path, body in (("validatingadmissionpolicies", pol), ("validatingadmissionpolicybindings", bind)):
        admin.request("DELETE", f"/apis/admissionregistration.k8s.io/v1/{path}/opslab-runtime-class")
        code, r = admin.request("POST", f"/apis/admissionregistration.k8s.io/v1/{path}", body)
        out.setdefault("created", {})[path] = code
    time.sleep(3)   # policy informer sync
    out["after_policy"] = {"good": send(R.GOOD_POD), "no-runtimeclass": send(no_rc)}
    for path in ("validatingadmissionpolicybindings", "validatingadmissionpolicies"):
        admin.request("DELETE", f"/apis/admissionregistration.k8s.io/v1/{path}/opslab-runtime-class")
    OUT.write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
