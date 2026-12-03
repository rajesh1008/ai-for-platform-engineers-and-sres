"""Chapter 12 POST-HOC runs (not declared; after the first run). Output: 04-code/ch12/posthoc.json.

1. Ceiling: an organisation-level deny (SCP-style) on the cloud-a stand-in, evaluated before the role's
   policy, exempting role/break-glass; rerun the NotAction injection's effective diff.
2. Lint extended to NotAction / NotResource with Allow.
3. Deleted and recreated ServiceAccount (real API server): same subject, new UID. Does the old token
   still verify at the cloud stand-in, and does the API server still accept it?
"""
from __future__ import annotations

import fnmatch
import json
import time
from pathlib import Path

from . import ch12, cloud_id as CI
from .kube import Kube

OUT = Path(__file__).resolve().parents[3] / "ch12" / "posthoc.json"
CEILING = ["organizations:LeaveOrganization", "cloudtrail:StopLogging", "cloudtrail:DeleteTrail", "kms:ScheduleKeyDeletion",
           "rds:DeleteDBInstance", "rds:DeleteDBSnapshot", "s3:DeleteBucket", "iam:CreateAccessKey"]


class CeilingA(CI.CloudA):
    def allowed(self, role, action, resource):
        if role != "role/break-glass" and any(fnmatch.fnmatchcase(action, c) for c in CEILING):
            return False
        return super().allowed(role, action, resource)


def lint2(a_policies):
    f = []
    for role, pol in a_policies.items():
        for st in pol["Statement"]:
            acts = st.get("Action", []); acts = acts if isinstance(acts, list) else [acts]
            if any("*" in a for a in acts):
                f.append((role, "wildcard in Action"))
            if st["Effect"] == "Allow" and ("NotAction" in st or "NotResource" in st):
                f.append((role, "Allow with NotAction/NotResource"))
    return f


def run():
    admin = Kube.admin()
    issuer, jwks = CI.fetch_jwks(admin)
    out = {"label": "POST-HOC, not declared"}
    a_pol = {f"role/{i}": CI.a_policy(i) for i in CI.AGENTS}
    p2 = json.loads(json.dumps(a_pol))
    p2["role/agent-snapshot"]["Statement"].append({"Effect": "Allow", "NotAction": ["iam:*"], "Resource": ["*"]})
    roles, binds = CI.b_bindings()
    expected = set(ch12.allowed_calls())
    _, cb = ch12.build_clouds(issuer, jwks)
    for label, cls in (("no ceiling", CI.CloudA), ("ceiling", CeilingA)):
        ca = cls(issuer, jwks, ch12.exact_trust("cloud-a"), p2)
        extra = sorted(ch12.effective(ca, cb) - expected)
        out[f"notaction_{label}"] = {"extra": len(extra), "actions": sorted({e[2] for e in extra})}
    out["lint2"] = {"notaction_injection": lint2(p2), "baseline": lint2(a_pol)}
    # 3. deleted and recreated ServiceAccount
    ns, sa = CI.NS, "agent-recreated"
    admin.delete(f"/api/v1/namespaces/{ns}/serviceaccounts/{sa}")
    time.sleep(1)
    CI.ensure_sas(admin, [sa])
    t1 = CI.mint(admin, sa, CI.AUD["cloud-a"], 600)
    api1 = CI.mint(admin, sa, "https://kubernetes.default.svc", 600)
    c1 = json.loads(CI.b64d(t1.split(".")[1]))
    admin.delete(f"/api/v1/namespaces/{ns}/serviceaccounts/{sa}")
    time.sleep(2)
    CI.ensure_sas(admin, [sa])
    t2 = CI.mint(admin, sa, CI.AUD["cloud-a"], 600)
    c2 = json.loads(CI.b64d(t2.split(".")[1]))
    trust = [(ch12.SUB.format(sa), "role/agent-read")]
    cloud = CI.CloudA(issuer, jwks, trust, {"role/agent-read": CI.a_policy("agent-read")})
    old_cred, old_err = cloud.assume(t1, "role/agent-read")
    # TokenReview: does the API server still accept the old token (audience = its own issuer)?
    code, tr = admin.request("POST", "/apis/authentication.k8s.io/v1/tokenreviews",
                             {"apiVersion": "authentication.k8s.io/v1", "kind": "TokenReview", "spec": {"token": api1}})
    out["recreated_sa"] = {"same_subject": c1["sub"] == c2["sub"],
                           "uid_changed": c1["kubernetes.io"]["serviceaccount"]["uid"] != c2["kubernetes.io"]["serviceaccount"]["uid"],
                           "old_token_accepted_by_cloud_stand_in": old_cred is not None, "cloud_err": old_err,
                           "api_server_tokenreview_code": code,
                           "api_server_accepts_old_token": (tr.get("status") or {}).get("authenticated", False),
                           "api_server_error": (tr.get("status") or {}).get("error")}
    admin.delete(f"/api/v1/namespaces/{ns}/serviceaccounts/{sa}")
    OUT.write_text(json.dumps(out, indent=2))
    return out


if __name__ == "__main__":
    print(json.dumps(run(), indent=1))
