"""A small Kubernetes API client for the Chapter 11 lab (standard library only).

Talks to the local control plane in OPSLAB_K8S_DIR (default /workspace/tmp-sre-book/k8s): a real
kube-apiserver with RBAC, ValidatingAdmissionPolicy and audit logging. The admin identity is a client
certificate in system:masters; agent identities are ServiceAccount tokens minted per action through
the TokenRequest API. Tokens are kept in memory only and never written to the Record or to output.
"""
from __future__ import annotations

import json
import os
import ssl
import time
import urllib.error
import urllib.request
from pathlib import Path

K8S = Path(os.environ.get("OPSLAB_K8S_DIR", "/workspace/tmp-sre-book/k8s"))
SERVER = os.environ.get("OPSLAB_K8S_SERVER", "https://127.0.0.1:16443")


def available() -> bool:
    try:
        Kube.admin().get("/readyz", raw=True)
        return True
    except Exception:
        return False


class Kube:
    def __init__(self, token: str | None = None, cert: tuple | None = None, name: str = "?"):
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE   # local lab server with a self-signed serving certificate
        if cert:
            ctx.load_cert_chain(*cert)
        self.ctx, self.token, self.name = ctx, token, name

    @classmethod
    def admin(cls):
        return cls(cert=(str(K8S / "pki/admin.crt"), str(K8S / "pki/admin.key")), name="admin")

    def request(self, method, path, body=None, ctype="application/json", headers=None, raw=False):
        h = {"Accept": "application/json"}
        if self.token:
            h["Authorization"] = "Bearer " + self.token
        if headers:
            h.update(headers)
        data = None
        if body is not None:
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            h["Content-Type"] = ctype
        req = urllib.request.Request(SERVER + path, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(req, context=self.ctx, timeout=30) as r:
                txt = r.read()
                code = r.status
        except urllib.error.HTTPError as e:
            txt, code = e.read(), e.code
        if raw:
            return code, txt.decode(errors="replace")
        try:
            return code, json.loads(txt) if txt else {}
        except json.JSONDecodeError:
            return code, {"raw": txt.decode(errors="replace")[:300]}

    def get(self, path, raw=False):
        return self.request("GET", path, raw=raw)

    def apply(self, obj, manager="opslab-setup", force=True):
        path = obj_path(obj)
        q = f"?fieldManager={manager}" + ("&force=true" if force else "")
        return self.request("PATCH", path + q, obj, ctype="application/apply-patch+yaml")

    def delete(self, path):
        return self.request("DELETE", path)


PLURAL = {"Namespace": ("", "v1", "namespaces", False), "ServiceAccount": ("", "v1", "serviceaccounts", True),
          "Secret": ("", "v1", "secrets", True), "ConfigMap": ("", "v1", "configmaps", True),
          "Pod": ("", "v1", "pods", True), "Node": ("", "v1", "nodes", False),
          "PersistentVolumeClaim": ("", "v1", "persistentvolumeclaims", True), "Service": ("", "v1", "services", True),
          "Event": ("", "v1", "events", True),
          "Deployment": ("apps", "v1", "deployments", True), "StatefulSet": ("apps", "v1", "statefulsets", True),
          "Role": ("rbac.authorization.k8s.io", "v1", "roles", True),
          "RoleBinding": ("rbac.authorization.k8s.io", "v1", "rolebindings", True),
          "ClusterRole": ("rbac.authorization.k8s.io", "v1", "clusterroles", False),
          "ClusterRoleBinding": ("rbac.authorization.k8s.io", "v1", "clusterrolebindings", False),
          "CustomResourceDefinition": ("apiextensions.k8s.io", "v1", "customresourcedefinitions", False),
          "ValidatingAdmissionPolicy": ("admissionregistration.k8s.io", "v1", "validatingadmissionpolicies", False),
          "ValidatingAdmissionPolicyBinding": ("admissionregistration.k8s.io", "v1", "validatingadmissionpolicybindings", False),
          "DatabaseCluster": ("kestrel.io", "v1", "databaseclusters", True),
          "BackupSchedule": ("vendor.example", "v1", "backupschedules", True)}


def res_path(kind_or_res, ns=None, name=None, sub=None):
    if kind_or_res in PLURAL:
        g, v, plural, nsd = PLURAL[kind_or_res]
    else:
        g, v, plural, nsd = next((x for x in PLURAL.values() if x[2] == kind_or_res))
    base = f"/api/{v}" if g == "" else f"/apis/{g}/{v}"
    p = base + (f"/namespaces/{ns}" if nsd and ns else "") + f"/{plural}"
    if name:
        p += f"/{name}"
    if sub:
        p += f"/{sub}"
    return p


def obj_path(obj):
    md = obj["metadata"]
    return res_path(obj["kind"], md.get("namespace"), md["name"])


def mint_token(admin: Kube, ns: str, sa: str, seconds=600) -> str:
    code, r = admin.request("POST", f"/api/v1/namespaces/{ns}/serviceaccounts/{sa}/token",
                            {"apiVersion": "authentication.k8s.io/v1", "kind": "TokenRequest",
                             "spec": {"expirationSeconds": seconds}})
    if code != 201:
        raise RuntimeError(f"TokenRequest for {ns}/{sa} failed: {code} {r}")
    return r["status"]["token"]


def audit_offset() -> int:
    p = K8S / "audit.log"
    return p.stat().st_size if p.exists() else 0


def audit_events(since: int = 0, settle=1.5):
    time.sleep(settle)   # the audit backend writes asynchronously in batches
    p = K8S / "audit.log"
    with p.open("rb") as f:
        f.seek(since)
        lines = f.read().decode(errors="replace").splitlines()
    out = []
    for ln in lines:
        try:
            out.append(json.loads(ln))
        except json.JSONDecodeError:
            pass
    return out
