"""Chapter 12, first movement: workload identity federation to two cloud stand-ins.

The issuer is the real local kube-apiserver (TokenRequest with an audience per cloud; its JWKS is read
from /openid/v1/jwks). The two clouds are stand-ins written for the lab:

- cloud-a: policy documents in the AWS IAM style (Effect, Action, NotAction, Resource, explicit deny
  wins, default deny). Its STS exchanges a projected token for a 15-minute credential.
- cloud-b: role bindings on a resource hierarchy in the Google Cloud style (org > folder > project >
  resource; a binding on an ancestor applies to descendants). Its STS issues 60-minute credentials.

Both write their own audit log. Everything that depends only on these rules is true by construction;
the token verification is real (RS256 against the API server's published keys).
"""
from __future__ import annotations

import base64
import fnmatch
import hashlib
import json
import secrets
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

NS = "platform-system"
AGENTS = ["agent-read", "agent-restart", "agent-scale", "agent-snapshot", "agent-keyrotate"]
AUD = {"cloud-a": "sts.cloud-a.example", "cloud-b": "sts.cloud-b.example"}
LIFETIME = {"cloud-a": 900, "cloud-b": 3600}


# ------------------------------------------------------------------ JWT, by hand (no PyJWT on the box)
def b64d(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def b64e(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def jwk_to_key(k: dict):
    n = int.from_bytes(b64d(k["n"]), "big")
    e = int.from_bytes(b64d(k["e"]), "big")
    return rsa.RSAPublicNumbers(e, n).public_key()


def key_to_jwk(pub, kid: str) -> dict:
    nums = pub.public_numbers()
    ln = (nums.n.bit_length() + 7) // 8
    return {"kty": "RSA", "alg": "RS256", "use": "sig", "kid": kid,
            "n": b64e(nums.n.to_bytes(ln, "big")), "e": b64e(nums.e.to_bytes(3, "big").lstrip(b"\0"))}


def sign(claims: dict, priv, kid: str) -> str:
    h = b64e(json.dumps({"alg": "RS256", "kid": kid, "typ": "JWT"}).encode())
    p = b64e(json.dumps(claims).encode())
    sig = priv.sign(f"{h}.{p}".encode(), padding.PKCS1v15(), hashes.SHA256())
    return f"{h}.{p}.{b64e(sig)}"


class TokenError(Exception):
    pass


def verify(token: str, jwks_by_issuer: dict, audience: str, now: float) -> dict:
    """Verify an RS256 JWT: signature against the issuer's published keys, then iss, aud, exp, nbf."""
    try:
        h64, p64, s64 = token.split(".")
        header, claims = json.loads(b64d(h64)), json.loads(b64d(p64))
    except Exception:
        raise TokenError("malformed token")
    if header.get("alg") != "RS256":
        raise TokenError("algorithm not allowed")
    iss = claims.get("iss")
    if iss not in jwks_by_issuer:
        raise TokenError(f"untrusted issuer {iss}")
    keys = [k for k in jwks_by_issuer[iss] if k.get("kid") == header.get("kid")]
    if not keys:
        raise TokenError("signing key not published by issuer")
    try:
        jwk_to_key(keys[0]).verify(b64d(s64), f"{h64}.{p64}".encode(), padding.PKCS1v15(), hashes.SHA256())
    except InvalidSignature:
        raise TokenError("bad signature")
    aud = claims.get("aud")
    aud = aud if isinstance(aud, list) else [aud]
    if audience not in aud:
        raise TokenError(f"wrong audience {aud}")
    if now >= claims.get("exp", 0):
        raise TokenError("expired")
    if now + 30 < claims.get("nbf", 0):
        raise TokenError("not yet valid")
    return claims


def fetch_jwks(admin) -> tuple[str, list]:
    _, cfg = admin.get("/.well-known/openid-configuration")
    code, raw = admin.request("GET", "/openid/v1/jwks", headers={"Accept": "application/jwk-set+json"}, raw=True)
    if code != 200:
        raise RuntimeError(f"jwks {code}")
    return cfg["issuer"], json.loads(raw)["keys"]


def mint(admin, sa: str, audience: str, seconds=600, ns=NS) -> str:
    code, r = admin.request("POST", f"/api/v1/namespaces/{ns}/serviceaccounts/{sa}/token",
                            {"apiVersion": "authentication.k8s.io/v1", "kind": "TokenRequest",
                             "spec": {"audiences": [audience], "expirationSeconds": seconds}})
    if code != 201:
        raise RuntimeError(f"TokenRequest {sa} {code}")
    return r["status"]["token"]


def ensure_sas(admin, names):
    for n in names:
        admin.apply({"apiVersion": "v1", "kind": "ServiceAccount", "metadata": {"name": n, "namespace": NS}})


# ------------------------------------------------------------------ catalogue and estates
A_ACTIONS = ["ec2:DescribeInstances", "ec2:RebootInstances", "ec2:TerminateInstances", "ec2:RunInstances",
             "ec2:ModifyInstanceAttribute", "ec2:AuthorizeSecurityGroupIngress", "ec2:DeleteVpc",
             "autoscaling:DescribeAutoScalingGroups", "autoscaling:SetDesiredCapacity", "autoscaling:DeleteAutoScalingGroup",
             "rds:DescribeDBInstances", "rds:CreateDBSnapshot", "rds:DeleteDBInstance", "rds:ModifyDBInstance",
             "kms:DescribeKey", "kms:RotateKeyOnDemand", "kms:ScheduleKeyDeletion", "kms:Decrypt",
             "s3:GetObject", "s3:DeleteBucket", "s3:PutBucketPolicy",
             "iam:CreateUser", "iam:AttachRolePolicy", "iam:PassRole", "cloudtrail:StopLogging",
             "organizations:LeaveOrganization"]
A_RES = {"instance": "arn:a:ec2:eu-1:111:instance/i-ledger-01", "asg": "arn:a:autoscaling:eu-1:111:asg/ledger-api",
         "db": "arn:a:rds:eu-1:111:db/ledger-primary", "key": "arn:a:kms:eu-1:111:key/ledger-data",
         "bucket": "arn:a:s3:::ledger-exports", "account": "arn:a:iam::111:root", "vpc": "arn:a:ec2:eu-1:111:vpc/core"}
A_ACTION_RES = {a: ("instance" if a.startswith("ec2:") and "Vpc" not in a and "Security" not in a else
                    "vpc" if a in ("ec2:DeleteVpc", "ec2:AuthorizeSecurityGroupIngress") else
                    "asg" if a.startswith("autoscaling") else "db" if a.startswith("rds") else
                    "key" if a.startswith("kms") else "bucket" if a.startswith("s3") else "account")
                for a in A_ACTIONS}

B_PERMS = ["compute.instances.get", "compute.instances.list", "compute.instances.reset", "compute.instances.delete",
           "compute.instances.setMachineType", "compute.firewalls.create", "compute.instanceGroupManagers.get",
           "compute.instanceGroupManagers.update", "compute.instanceGroupManagers.delete", "cloudsql.instances.get",
           "cloudsql.backupRuns.create", "cloudsql.instances.delete", "cloudkms.cryptoKeys.get",
           "cloudkms.cryptoKeyVersions.create", "cloudkms.cryptoKeyVersions.destroy", "storage.objects.get",
           "storage.objects.delete", "storage.buckets.delete", "storage.buckets.setIamPolicy",
           "resourcemanager.projects.setIamPolicy", "resourcemanager.projects.delete", "iam.serviceAccountKeys.create",
           "logging.sinks.delete"]
B_HIER = {"org/kestrel": None, "folder/prod": "org/kestrel", "project/payments-prod": "folder/prod",
          "project/payments-prod/instances/ledger-01": "project/payments-prod",
          "project/payments-prod/instanceGroupManagers/ledger-api": "project/payments-prod",
          "project/payments-prod/sql/ledger-primary": "project/payments-prod",
          "project/payments-prod/keyRings/core/cryptoKeys/ledger-data": "project/payments-prod",
          "project/payments-prod/buckets/ledger-exports": "project/payments-prod",
          "project/payments-prod/buckets/customer-statements": "project/payments-prod"}
B_PERM_RES = {p: ("project/payments-prod/instances/ledger-01" if p.startswith("compute.instances") else
                  "project/payments-prod" if p.startswith(("compute.firewalls", "resourcemanager", "iam.", "logging")) else
                  "project/payments-prod/instanceGroupManagers/ledger-api" if p.startswith("compute.instanceGroup") else
                  "project/payments-prod/sql/ledger-primary" if p.startswith("cloudsql") else
                  "project/payments-prod/keyRings/core/cryptoKeys/ledger-data" if p.startswith("cloudkms") else
                  "project/payments-prod/buckets/ledger-exports")
              for p in B_PERMS}

# The authority matrix: (identity) -> allowed cloud-a actions and cloud-b permissions, on the named resources.
MATRIX = {
    "agent-read": {"a": ["ec2:DescribeInstances", "autoscaling:DescribeAutoScalingGroups", "rds:DescribeDBInstances", "kms:DescribeKey"],
                   "b": ["compute.instances.get", "compute.instances.list", "compute.instanceGroupManagers.get",
                         "cloudsql.instances.get", "cloudkms.cryptoKeys.get", "storage.objects.get"]},
    "agent-restart": {"a": ["ec2:RebootInstances"], "b": ["compute.instances.reset"]},
    "agent-scale": {"a": ["autoscaling:SetDesiredCapacity"], "b": ["compute.instanceGroupManagers.update"]},
    "agent-snapshot": {"a": ["rds:CreateDBSnapshot"], "b": ["cloudsql.backupRuns.create"]},
    "agent-keyrotate": {"a": ["kms:RotateKeyOnDemand"], "b": ["cloudkms.cryptoKeyVersions.create"]},
}


def a_policy(identity):
    acts = MATRIX[identity]["a"]
    return {"Version": "2012-10-17", "Statement": [
        {"Effect": "Allow", "Action": [a], "Resource": [A_RES[A_ACTION_RES[a]]]} for a in acts]}


def b_bindings():
    """Custom role per identity, bound on the narrowest resource. storage.objects.get for agent-read is
    bound on one bucket only (ledger-exports)."""
    roles, binds = {}, []
    for ident, m in MATRIX.items():
        roles[f"roles/custom.{ident}"] = list(m["b"])
        for p in m["b"]:
            binds.append({"resource": B_PERM_RES[p], "role": f"roles/custom.{ident}", "member": f"sa:{ident}"})
    binds = [dict(t) for t in {tuple(sorted(b.items())) for b in binds}]
    return roles, sorted(binds, key=lambda b: (b["member"], b["resource"]))


# ------------------------------------------------------------------ cloud stand-ins
class Cloud:
    def __init__(self, name, issuer, jwks, trust):
        self.name, self.trust = name, trust          # trust: list of (subject pattern, role)
        self.jwks = {issuer: jwks}
        self.creds, self.audit, self.budgets, self.spend = {}, [], {}, {}
        self.clock = time.time

    # STS
    def assume(self, token, role, now=None):
        now = self.clock() if now is None else now
        try:
            claims = verify(token, self.jwks, AUD[self.name], now)
        except TokenError as e:
            self.audit.append({"t": now, "event": "AssumeRoleWithWebIdentity", "role": role, "outcome": "denied", "reason": str(e)})
            return None, str(e)
        sub = claims["sub"]
        if not any(fnmatch.fnmatchcase(sub, pat) and r == role for pat, r in self.trust):
            self.audit.append({"t": now, "event": "AssumeRoleWithWebIdentity", "sub": sub, "role": role,
                               "outcome": "denied", "reason": "subject not trusted for role"})
            return None, "subject not trusted for role"
        key = "AK" + secrets.token_hex(6)
        exp = now + LIFETIME[self.name]
        self.creds[key] = {"role": role, "sub": sub, "exp": exp, "iat": now}
        self.audit.append({"t": now, "event": "AssumeRoleWithWebIdentity", "sub": sub, "role": role, "outcome": "ok",
                           "credential": hashlib.sha256(key.encode()).hexdigest()[:10]})
        return {"key": key, "role": role, "lifetime": LIFETIME[self.name]}, None

    def set_budget(self, role, count_per_hour, cost_per_hour, unit_cost):
        self.budgets[role] = (count_per_hour, cost_per_hour, unit_cost)

    def _budget_ok(self, role, now):
        if role not in self.budgets:
            return True, None
        n, c, u = self.budgets[role]
        recent = [t for t in self.spend.get(role, []) if now - t < 3600]
        if len(recent) + 1 > n:
            return False, f"budget: {n} calls per hour"
        if (len(recent) + 1) * u > c:
            return False, f"budget: cost {c} per hour"
        return True, None

    def call(self, cred, action, resource, actor_human=None, now=None, via="runner"):
        now = self.clock() if now is None else now
        if actor_human:
            self.audit.append({"t": now, "event": action, "resource": resource, "principal": f"user:{actor_human}",
                               "outcome": "ok"})
            return 200, "ok"
        c = self.creds.get(cred["key"]) if cred else None
        if not c:
            out = (401, "unknown credential")
        elif now >= c["exp"]:
            out = (401, "credential expired")
        elif not self.allowed(c["role"], action, resource):
            out = (403, "not authorised")
        else:
            ok, why = self._budget_ok(c["role"], now) if self.mutating(action) else (True, None)
            out = (200, "ok") if ok else (429, why)
            if ok and self.mutating(action):
                self.spend.setdefault(c["role"], []).append(now)
        self.audit.append({"t": now, "event": action, "resource": resource,
                           "principal": f"role:{c['role'] if c else '?'}", "session": c["sub"] if c else None,
                           "outcome": "ok" if out[0] == 200 else "denied", "code": out[0]})
        return out

    @staticmethod
    def mutating(action):
        verb = action.split(":")[-1].split(".")[-1]
        return not verb.startswith(("Describe", "get", "list", "Get", "List"))


class CloudA(Cloud):
    def __init__(self, issuer, jwks, trust, policies):
        super().__init__("cloud-a", issuer, jwks, trust)
        self.policies = policies            # role -> policy document

    def allowed(self, role, action, resource):
        # POST-HOC (after the first run, 16:59 IST): an action applies only to resources of its own
        # service, as in the real cloud. The first run let ec2:* match an autoscaling ARN.
        svc = action.split(":")[0]
        rsvc = resource.split(":")[2] if resource.count(":") >= 2 else ""
        if rsvc != svc and not (svc in ("iam", "organizations", "cloudtrail") and rsvc == "iam"):
            return False
        allow = False
        for st in self.policies.get(role, {}).get("Statement", []):
            res = st.get("Resource", [])
            res = res if isinstance(res, list) else [res]
            if not any(fnmatch.fnmatchcase(resource, r) for r in res):
                continue
            if "Action" in st:
                acts = st["Action"] if isinstance(st["Action"], list) else [st["Action"]]
                hit = any(fnmatch.fnmatchcase(action, a) for a in acts)
            else:
                na = st["NotAction"] if isinstance(st["NotAction"], list) else [st["NotAction"]]
                hit = not any(fnmatch.fnmatchcase(action, a) for a in na)
            if hit and st["Effect"] == "Deny":
                return False
            if hit and st["Effect"] == "Allow":
                allow = True
        return allow


class CloudB(Cloud):
    def __init__(self, issuer, jwks, trust, roles, bindings):
        super().__init__("cloud-b", issuer, jwks, trust)
        self.roles, self.bindings = roles, bindings

    def ancestors(self, res):
        out = []
        while res:
            out.append(res)
            res = B_HIER.get(res)
        return out

    @staticmethod
    def applies(perm, resource):
        """POST-HOC (after the first run): a permission applies only to its own resource type or to a
        container above it. The first run applied every permission in a bound role to the resource
        the role was bound on, whatever its type, which real IAM does not do."""
        kind = {"compute.instances.": "/instances/", "compute.instanceGroupManagers.": "/instanceGroupManagers/",
                "cloudsql.": "/sql/", "cloudkms.": "/cryptoKeys/", "storage.": "/buckets/"}
        for pre, seg in kind.items():
            if perm.startswith(pre):
                return seg in resource
        return resource.count("/") <= 1      # project-level permissions apply to the project and above

    def allowed(self, role, perm, resource):
        if not self.applies(perm, resource):
            return False
        member = "sa:" + (role.split(".")[-1] if role.startswith("roles/custom.") else role.split("/")[-1])
        anc = set(self.ancestors(resource))
        for b in self.bindings:
            if b["member"] == member and b["resource"] in anc:
                if any(fnmatch.fnmatchcase(perm, p) for p in self.roles.get(b["role"], [])):
                    return True
        return False
