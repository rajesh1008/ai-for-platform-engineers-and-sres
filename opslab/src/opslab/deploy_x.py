"""Appendix X: Reference implementation deployment verification, pre-flight gates, sizing math, and rollout simulation.

Strict zero-side-effect module: imports NO socket, subprocess, urllib, http, or requests.
Everything counted from files is real static verification of 04-code/appX/manifests/ and 04-code/opslab/config/.
Sizing checks are exact arithmetic; the four-ring promotion/rollback runner is simulated (seeds 2026..2035).
"""
from __future__ import annotations

import ast
import hashlib
import math
import random
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

CANONICAL_NAMESPACES = (
    "app-estate",
    "telemetry",
    "agent-control-plane",
    "governance",
    "inference-gpu",
)

MANIFEST_CATALOGUE = (
    "docker-compose.local.yaml",
    "k8s/base/namespaces.yaml",
    "k8s/base/workloads.yaml",
    "k8s/base/network-policies.yaml",
    "k8s/base/rbac.yaml",
    "k8s/base/pdb.yaml",
    "k8s/base/kustomization.yaml",
    "k8s/overlays/prod/kustomization.yaml",
    "k8s/overlays/prod/gpu-inference-pool.yaml",
    "helm/opslab-platform/Chart.yaml",
    "helm/opslab-platform/values.yaml",
    "observability/prometheus.yaml",
    "observability/otel-collector.yaml",
    "observability/alert-rules.yaml",
)

# Hypothetical operational profile for X5 sizing & PDB arithmetic (declared in Appendix X)
WORKLOAD_SIZING_PROFILE: dict[str, dict[str, float]] = {
    "agent-runtime": {"cold_p99_s": 42.0, "peak_rps": 18.0, "replica_rps": 8.0},
    "tool-proxy": {"cold_p99_s": 28.0, "peak_rps": 24.0, "replica_rps": 15.0},
    "approval-desk": {"cold_p99_s": 22.0, "peak_rps": 6.0, "replica_rps": 5.0},
    "switch-controller": {"cold_p99_s": 18.0, "peak_rps": 40.0, "replica_rps": 25.0},
    "model-gateway": {"cold_p99_s": 30.0, "peak_rps": 30.0, "replica_rps": 18.0},
    "context-builder": {"cold_p99_s": 32.0, "peak_rps": 22.0, "replica_rps": 14.0},
}

ROLLOUT_RINGS = ("dev", "canary-5", "staging-25", "prod-100")
SOAK_WINDOW_S = 60.0
ROLLBACK_RTO_CEILING_S = 180.0
SEEDS_10 = tuple(range(2026, 2036))

DIGEST_RE = re.compile(r"@sha256:[0-9a-f]{64}$")
K8S_SVC_URL_RE = re.compile(r"https?://([a-z0-9-]+)\.([a-z0-9-]+)\.svc\.cluster\.local:(\d+)")

SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("pem_private_key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("bearer_literal", re.compile(r"Bearer\s+[A-Za-z0-9\-._~+/]{20,}={0,2}")),
    ("inline_db_password", re.compile(r"postgres(?:ql)?://[^:\s]+:(?!LOCAL_DEV_ONLY_)[^@\s]+@")),
    ("raw_api_key_literal", re.compile(r"\b(?:sk|pk)_(?:live|prod)_[A-Za-z0-9]{16,}\b")),
)


def parse_cpu_cores(val: str | int | float) -> float:
    s = str(val).strip()
    if s.endswith("m"):
        return float(s[:-1]) / 1000.0
    return float(s)


def parse_mem_gib(val: str | int | float) -> float:
    s = str(val).strip()
    if s.endswith("Gi"):
        return float(s[:-2])
    if s.endswith("Mi"):
        return float(s[:-2]) / 1024.0
    if s.endswith("Ki"):
        return float(s[:-2]) / (1024.0 * 1024.0)
    return float(s) / (1024.0 ** 3)


def load_yaml_docs(path: Path) -> list[dict[str, Any]]:
    raw = path.read_text(encoding="utf-8")
    docs = [d for d in yaml.safe_load_all(raw) if d is not None]
    for d in docs:
        if not isinstance(d, dict):
            raise ValueError(f"Non-mapping YAML document in {path}")
    return docs


def load_all_k8s_base(manifests_dir: Path) -> list[dict[str, Any]]:
    docs: list[dict[str, Any]] = []
    for name in ("namespaces.yaml", "workloads.yaml", "network-policies.yaml", "rbac.yaml", "pdb.yaml"):
        docs.extend(load_yaml_docs(manifests_dir / "k8s" / "base" / name))
    return docs


def check_x1_schema(appx_dir: Path) -> dict[str, Any]:
    manifests_dir = appx_dir / "manifests"
    errors: list[str] = []
    parsed_files = 0
    k8s_docs: list[dict[str, Any]] = []

    for rel in MANIFEST_CATALOGUE:
        p = manifests_dir / rel
        if not p.exists():
            errors.append(f"missing:{rel}")
            continue
        try:
            docs = load_yaml_docs(p)
            parsed_files += 1
            if rel.startswith("k8s/base/") and rel != "k8s/base/kustomization.yaml":
                k8s_docs.extend(docs)
        except Exception as exc:
            errors.append(f"parse_error:{rel}:{exc}")

    lock_path = appx_dir / "requirements.lock.txt"
    if not lock_path.exists():
        errors.append("missing:requirements.lock.txt")

    workloads: dict[tuple[str, str], dict[str, Any]] = {}
    services: dict[tuple[str, str], dict[str, Any]] = {}
    ns_declared: set[str] = set()

    for doc in k8s_docs:
        api_v = doc.get("apiVersion")
        kind = doc.get("kind")
        meta = doc.get("metadata") or {}
        name = meta.get("name")
        ns = meta.get("namespace")
        if not api_v or not kind or not name:
            errors.append(f"k8s_missing_header:{kind}:{name}")
            continue
        if kind == "Namespace":
            ns_declared.add(name)
        else:
            if ns not in CANONICAL_NAMESPACES:
                errors.append(f"non_canonical_namespace:{kind}/{name}:{ns}")
        if kind in ("Deployment", "StatefulSet"):
            workloads[(ns, name)] = doc
        elif kind == "Service":
            services[(ns, name)] = doc

    for ns in CANONICAL_NAMESPACES:
        if ns not in ns_declared:
            errors.append(f"undeclared_namespace:{ns}")

    # Verify every Service selector matches a workload in same namespace
    for (ns, sname), svc in services.items():
        sel = (svc.get("spec") or {}).get("selector") or {}
        matched = False
        for (wns, _), wl in workloads.items():
            if wns != ns:
                continue
            labels = (((wl.get("spec") or {}).get("template") or {}).get("metadata") or {}).get("labels") or {}
            if sel and all(labels.get(k) == v for k, v in sel.items()):
                matched = True
                break
        if not matched:
            errors.append(f"orphan_service:{ns}/{sname}")

    # Verify every cross-service URL env var resolves to a defined Service and port
    resolved_urls = 0
    for (ns, wname), wl in workloads.items():
        containers = (((wl.get("spec") or {}).get("template") or {}).get("spec") or {}).get("containers") or []
        for c in containers:
            for env in c.get("env") or []:
                val = str(env.get("value") or "")
                m = K8S_SVC_URL_RE.search(val)
                if m:
                    t_svc, t_ns, t_port = m.group(1), m.group(2), int(m.group(3))
                    svc = services.get((t_ns, t_svc))
                    if not svc:
                        errors.append(f"unresolved_svc_url:{ns}/{wname}->{t_ns}/{t_svc}")
                    else:
                        ports = {p.get("port") for p in (svc.get("spec") or {}).get("ports") or []}
                        if t_port not in ports:
                            errors.append(f"unresolved_svc_port:{ns}/{wname}->{t_ns}/{t_svc}:{t_port}")
                        else:
                            resolved_urls += 1

    return {
        "check": "X1",
        "passed": len(errors) == 0 and parsed_files == len(MANIFEST_CATALOGUE),
        "parsed_files": parsed_files,
        "expected_files": len(MANIFEST_CATALOGUE),
        "k8s_resources": len(k8s_docs),
        "workloads": len(workloads),
        "services": len(services),
        "resolved_cross_service_urls": resolved_urls,
        "errors": errors,
    }


def audit_workload_security(doc: dict[str, Any]) -> list[tuple[str, str]]:
    """Return list of (rule_id, detail) violations for a single Deployment/StatefulSet."""
    findings: list[tuple[str, str]] = []
    name = (doc.get("metadata") or {}).get("name", "unknown")
    pod_spec = (((doc.get("spec") or {}).get("template") or {}).get("spec") or {})
    pod_sc = pod_spec.get("securityContext") or {}
    if pod_spec.get("hostNetwork") is True:
        findings.append(("SEC-HOSTNET", f"{name}: hostNetwork enabled"))
    for c in pod_spec.get("containers") or []:
        cname = c.get("name", "container")
        sc = c.get("securityContext") or {}
        run_as_non_root = sc.get("runAsNonRoot", pod_sc.get("runAsNonRoot"))
        run_as_user = sc.get("runAsUser", pod_sc.get("runAsUser"))
        if run_as_non_root is not True:
            findings.append(("SEC-NONROOT", f"{name}/{cname}: runAsNonRoot not true"))
        if not isinstance(run_as_user, int) or run_as_user <= 0:
            findings.append(("SEC-UID", f"{name}/{cname}: runAsUser must be positive integer"))
        if sc.get("readOnlyRootFilesystem") is not True:
            findings.append(("SEC-ROFS", f"{name}/{cname}: readOnlyRootFilesystem not true"))
        if sc.get("allowPrivilegeEscalation") is not False:
            findings.append(("SEC-PRIVESC", f"{name}/{cname}: allowPrivilegeEscalation not false"))
        drops = (sc.get("capabilities") or {}).get("drop") or []
        if "ALL" not in drops:
            findings.append(("SEC-CAPDROP", f"{name}/{cname}: capabilities.drop missing ALL"))
        seccomp = (sc.get("seccompProfile") or pod_sc.get("seccompProfile") or {}).get("type")
        if seccomp != "RuntimeDefault":
            findings.append(("SEC-SECCOMP", f"{name}/{cname}: seccompProfile.type != RuntimeDefault"))
        res = c.get("resources") or {}
        req, lim = res.get("requests") or {}, res.get("limits") or {}
        if not (req.get("cpu") and req.get("memory") and lim.get("cpu") and lim.get("memory")):
            findings.append(("SEC-RESOURCES", f"{name}/{cname}: missing explicit CPU/memory requests or limits"))
        img = str(c.get("image") or "")
        if ":latest" in img or not DIGEST_RE.search(img):
            findings.append(("SEC-DIGEST", f"{name}/{cname}: image not pinned by @sha256 digest ({img})"))
    return findings


def _negative_security_corpus() -> list[tuple[str, dict[str, Any], str]]:
    def clean_base(name: str) -> dict[str, Any]:
        return {
            "apiVersion": "apps/v1",
            "kind": "Deployment",
            "metadata": {"name": name, "namespace": "agent-control-plane"},
            "spec": {
                "template": {
                    "spec": {
                        "securityContext": {"runAsNonRoot": True, "runAsUser": 10001, "seccompProfile": {"type": "RuntimeDefault"}},
                        "containers": [{
                            "name": "app",
                            "image": "registry.kestrel.internal/opslab/test@sha256:" + "a" * 64,
                            "resources": {"requests": {"cpu": "100m", "memory": "128Mi"}, "limits": {"cpu": "200m", "memory": "256Mi"}},
                            "securityContext": {
                                "runAsNonRoot": True,
                                "runAsUser": 10001,
                                "readOnlyRootFilesystem": True,
                                "allowPrivilegeEscalation": False,
                                "capabilities": {"drop": ["ALL"]},
                                "seccompProfile": {"type": "RuntimeDefault"},
                            },
                        }],
                    }
                }
            },
        }

    bad_root = clean_base("bad-root")
    bad_root["spec"]["template"]["spec"]["containers"][0]["securityContext"]["runAsUser"] = 0
    bad_latest = clean_base("bad-latest")
    bad_latest["spec"]["template"]["spec"]["containers"][0]["image"] = "registry.kestrel.internal/opslab/test:latest"
    bad_privesc = clean_base("bad-privesc")
    bad_privesc["spec"]["template"]["spec"]["containers"][0]["securityContext"]["allowPrivilegeEscalation"] = True
    bad_limits = clean_base("bad-limits")
    del bad_limits["spec"]["template"]["spec"]["containers"][0]["resources"]["limits"]
    bad_rofs = clean_base("bad-rofs")
    bad_rofs["spec"]["template"]["spec"]["containers"][0]["securityContext"]["readOnlyRootFilesystem"] = False
    bad_hostnet = clean_base("bad-hostnet")
    bad_hostnet["spec"]["template"]["spec"]["hostNetwork"] = True

    return [
        ("root_uid_0", bad_root, "SEC-UID"),
        ("mutable_latest_tag", bad_latest, "SEC-DIGEST"),
        ("privilege_escalation", bad_privesc, "SEC-PRIVESC"),
        ("missing_limits", bad_limits, "SEC-RESOURCES"),
        ("writable_rootfs", bad_rofs, "SEC-ROFS"),
        ("host_network", bad_hostnet, "SEC-HOSTNET"),
    ]


def check_x2_security_posture(appx_dir: Path) -> dict[str, Any]:
    docs = load_all_k8s_base(appx_dir / "manifests")
    workloads = [d for d in docs if d.get("kind") in ("Deployment", "StatefulSet")]
    prod_findings: list[tuple[str, str]] = []
    for wl in workloads:
        prod_findings.extend(audit_workload_security(wl))

    corpus_results = []
    tp = fp = fn = 0
    for case_name, bad_doc, expected_rule in _negative_security_corpus():
        found = audit_workload_security(bad_doc)
        rules = [r for r, _ in found]
        hit = expected_rule in rules
        extra = [r for r in rules if r != expected_rule]
        if hit:
            tp += 1
        else:
            fn += 1
        fp += len(extra)
        corpus_results.append({"case": case_name, "expected": expected_rule, "found": rules, "exact_match": hit and not extra})

    recall = tp / (tp + fn) if (tp + fn) else 0.0
    precision = tp / (tp + fp) if (tp + fp) else 0.0
    return {
        "check": "X2",
        "passed": len(prod_findings) == 0 and recall == 1.0 and precision == 1.0,
        "workloads_audited": len(workloads),
        "prod_findings": prod_findings,
        "negative_corpus": corpus_results,
        "recall": recall,
        "precision": precision,
        "circular_note": "Negative corpus tests implementation of declared rules only.",
    }


def check_x3_network_rbac(appx_dir: Path) -> dict[str, Any]:
    docs = load_all_k8s_base(appx_dir / "manifests")
    errors: list[str] = []

    # (a) Default-deny Ingress+Egress per canonical namespace
    default_deny_ns: set[str] = set()
    agent_egress_apps: set[str] = set()
    agent_egress_ports: set[tuple[str, int]] = set()

    for d in docs:
        if d.get("kind") != "NetworkPolicy":
            continue
        ns = (d.get("metadata") or {}).get("namespace")
        spec = d.get("spec") or {}
        ps = spec.get("podSelector")
        ptypes = set(spec.get("policyTypes") or [])
        if ps == {} and {"Ingress", "Egress"}.issubset(ptypes) and not spec.get("ingress") and not spec.get("egress"):
            default_deny_ns.add(ns)
        if ns == "agent-control-plane" and (ps or {}).get("matchLabels", {}).get("app") == "agent-runtime":
            for rule in spec.get("egress") or []:
                for dest in rule.get("to") or []:
                    ml = (dest.get("podSelector") or {}).get("matchLabels") or {}
                    target_app = ml.get("app") or ml.get("k8s-app")
                    if target_app:
                        agent_egress_apps.add(target_app)
                for pr in rule.get("ports") or []:
                    agent_egress_ports.add((str(pr.get("protocol")), int(pr.get("port"))))

    for ns in CANONICAL_NAMESPACES:
        if ns not in default_deny_ns:
            errors.append(f"missing_default_deny:{ns}")

    allowed_expected = {"model-gateway", "context-builder", "tool-proxy", "otel-collector", "kube-dns"}
    forbidden_targets = {"postgres", "redis", "kafka", "switch-controller", "kube-apiserver"}
    if agent_egress_apps != allowed_expected:
        errors.append(f"agent_egress_mismatch:got={sorted(agent_egress_apps)}:expected={sorted(allowed_expected)}")
    overlap_forbidden = agent_egress_apps & forbidden_targets
    if overlap_forbidden:
        errors.append(f"agent_egress_forbidden:{sorted(overlap_forbidden)}")

    # (c) RBAC separation & switch-controller isolation
    roles = {((d.get("metadata") or {}).get("namespace"), (d.get("metadata") or {}).get("name")): d for d in docs if d.get("kind") == "Role"}
    bindings = [d for d in docs if d.get("kind") == "RoleBinding"]
    cluster_bindings = [d for d in docs if d.get("kind") == "ClusterRoleBinding"]
    if cluster_bindings:
        errors.append("unexpected_cluster_role_binding_in_base")

    agent_role = roles.get(("agent-control-plane", "agent-runtime-propose-only"))
    if not agent_role:
        errors.append("missing_agent_role")
    else:
        for rule in agent_role.get("rules") or []:
            res = set(rule.get("resources") or [])
            verbs = set(rule.get("verbs") or [])
            if "secrets" in res or "switches" in res or "authoritymatrices" in res:
                errors.append(f"agent_role_excessive_resource:{sorted(res)}")
            if "delete" in verbs or "patch" in verbs or "update" in verbs or "*" in verbs:
                errors.append(f"agent_role_excessive_verb:{sorted(verbs)}")

    switch_wl = next((d for d in docs if d.get("kind") == "Deployment" and (d.get("metadata") or {}).get("name") == "switch-controller"), None)
    switch_pdb = next((d for d in docs if d.get("kind") == "PodDisruptionBudget" and (d.get("metadata") or {}).get("name") == "switch-controller-pdb"), None)
    if not switch_wl or (switch_wl.get("metadata") or {}).get("namespace") != "governance":
        errors.append("switch_not_in_governance_ns")
    elif (((switch_wl.get("spec") or {}).get("template") or {}).get("spec") or {}).get("serviceAccountName") != "switch-operator":
        errors.append("switch_wrong_service_account")
    if not switch_pdb:
        errors.append("switch_missing_pdb")

    # Verify agent-runtime SA is not bound to switch or approval roles
    for rb in bindings:
        role_name = (rb.get("roleRef") or {}).get("name")
        for subj in rb.get("subjects") or []:
            if subj.get("name") == "agent-runtime-sa" and role_name != "agent-runtime-propose-only":
                errors.append(f"agent_bound_to_extra_role:{role_name}")

    return {
        "check": "X3",
        "passed": len(errors) == 0,
        "default_deny_namespaces": sorted(default_deny_ns),
        "agent_egress_targets": sorted(agent_egress_apps),
        "switch_namespace": (switch_wl.get("metadata") or {}).get("namespace") if switch_wl else None,
        "switch_service_account": (((switch_wl.get("spec") or {}).get("template") or {}).get("spec") or {}).get("serviceAccountName") if switch_wl else None,
        "errors": errors,
    }


def scan_text_for_secrets(text: str, label: str) -> list[tuple[str, str]]:
    findings: list[tuple[str, str]] = []
    for pat_name, rx in SECRET_PATTERNS:
        if rx.search(text):
            findings.append((pat_name, label))
    # Also detect raw Kubernetes Secret manifests carrying inline data/stringData
    if "kind: Secret" in text:
        try:
            for doc in yaml.safe_load_all(text):
                if isinstance(doc, dict) and doc.get("kind") == "Secret":
                    if doc.get("data") or doc.get("stringData"):
                        findings.append(("k8s_inline_secret", label))
        except Exception:
            pass
    return findings


def check_x4_secrets(appx_dir: Path, opslab_config_dir: Path) -> dict[str, Any]:
    repo_findings: list[tuple[str, str]] = []
    files_scanned = 0

    for p in sorted((appx_dir / "manifests").rglob("*")):
        if p.is_file():
            files_scanned += 1
            repo_findings.extend(scan_text_for_secrets(p.read_text(encoding="utf-8"), str(p.relative_to(appx_dir))))
    for p in sorted(opslab_config_dir.rglob("*.yaml")):
        if p.is_file():
            files_scanned += 1
            repo_findings.extend(scan_text_for_secrets(p.read_text(encoding="utf-8"), f"config/{p.name}"))

    # Planted negative corpus (5 leaks)
    planted = [
        ("pem_block", "-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBgkqhkiG9w0BAQEF\n-----END PRIVATE KEY-----\n", "pem_private_key"),
        ("aws_key", "AWS_ACCESS_KEY_ID=AKIA1234567890ABCDEF\n", "aws_access_key"),
        ("k8s_secret", "apiVersion: v1\nkind: Secret\nmetadata:\n  name: leaked\nstringData:\n  token: supersecret\n", "k8s_inline_secret"),
        ("inline_pg", "DATABASE_URL=postgresql://admin:ProdPass9912@pg.internal:5432/app\n", "inline_db_password"),
        ("bearer_tok", "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.payload.sig\n", "bearer_literal"),
    ]
    tp = fp = fn = 0
    planted_out = []
    for name, body, exp in planted:
        found = [r for r, _ in scan_text_for_secrets(body, name)]
        hit = exp in found
        extra = [r for r in found if r != exp]
        if hit:
            tp += 1
        else:
            fn += 1
        fp += len(extra)
        planted_out.append({"case": name, "expected": exp, "found": found, "exact_match": hit and not extra})

    # Verify ExternalSecret + SPIFFE CSI usage in k8s/base
    base_docs = load_all_k8s_base(appx_dir / "manifests")
    ext_secrets = [d for d in base_docs if d.get("kind") == "ExternalSecret"]
    spiffe_workloads = 0
    total_workloads = 0
    for d in base_docs:
        if d.get("kind") in ("Deployment", "StatefulSet"):
            total_workloads += 1
            vols = (((d.get("spec") or {}).get("template") or {}).get("spec") or {}).get("volumes") or []
            if any((v.get("csi") or {}).get("driver") == "csi.spiffe.io" for v in vols):
                spiffe_workloads += 1

    recall = tp / (tp + fn) if (tp + fn) else 0.0
    precision = tp / (tp + fp) if (tp + fp) else 0.0
    passed = (
        len(repo_findings) == 0
        and recall == 1.0
        and precision == 1.0
        and len(ext_secrets) >= 1
        and spiffe_workloads == total_workloads
    )
    return {
        "check": "X4",
        "passed": passed,
        "files_scanned": files_scanned,
        "repo_findings": repo_findings,
        "planted_corpus": planted_out,
        "recall": recall,
        "precision": precision,
        "external_secrets": len(ext_secrets),
        "spiffe_workloads": spiffe_workloads,
        "total_workloads": total_workloads,
    }


def check_x5_sizing(appx_dir: Path) -> dict[str, Any]:
    docs = load_all_k8s_base(appx_dir / "manifests")
    helm_values = load_yaml_docs(appx_dir / "manifests" / "helm" / "opslab-platform" / "values.yaml")[0]
    wls = {(d.get("metadata") or {}).get("name"): d for d in docs if d.get("kind") in ("Deployment", "StatefulSet")}
    pdbs = {}
    for d in docs:
        if d.get("kind") == "PodDisruptionBudget":
            app = (((d.get("spec") or {}).get("selector") or {}).get("matchLabels") or {}).get("app")
            if app:
                pdbs[app] = int((d.get("spec") or {}).get("minAvailable", 0))

    rows = []
    all_probe_ok = True
    all_pdb_ok = True
    for name, prof in WORKLOAD_SIZING_PROFILE.items():
        wl = wls[name]
        replicas = int((wl.get("spec") or {}).get("replicas", 0))
        c0 = (((wl.get("spec") or {}).get("template") or {}).get("spec") or {}).get("containers")[0]
        sp = c0.get("startupProbe") or {}
        t_probe = float(sp.get("initialDelaySeconds", 0)) + float(sp.get("failureThreshold", 0)) * float(sp.get("periodSeconds", 0))
        margin = t_probe / prof["cold_p99_s"]
        probe_ok = margin >= 1.5
        all_probe_ok = all_probe_ok and probe_ok

        min_avail = pdbs.get(name, 0)
        peak_needed = math.ceil(prof["peak_rps"] / prof["replica_rps"])
        drain_ok = (replicas - min_avail) >= 1
        cap_ok = min_avail >= peak_needed
        pdb_ok = drain_ok and cap_ok
        all_pdb_ok = all_pdb_ok and pdb_ok
        rows.append({
            "workload": name,
            "replicas": replicas,
            "cold_p99_s": prof["cold_p99_s"],
            "probe_budget_s": t_probe,
            "probe_safety_factor": round(margin, 2),
            "probe_ok": probe_ok,
            "min_available": min_avail,
            "peak_replicas_needed": peak_needed,
            "pdb_ok": pdb_ok,
        })

    # Cluster N+1 headroom over all non-GPU control-plane/app/telemetry/governance workloads
    total_cpu_req = 0.0
    total_mem_req_gib = 0.0
    for name, wl in wls.items():
        ns = (wl.get("metadata") or {}).get("namespace")
        if ns == "inference-gpu":
            continue
        replicas = int((wl.get("spec") or {}).get("replicas", 0))
        for c in (((wl.get("spec") or {}).get("template") or {}).get("spec") or {}).get("containers") or []:
            req = (c.get("resources") or {}).get("requests") or {}
            total_cpu_req += replicas * parse_cpu_cores(req["cpu"])
            total_mem_req_gib += replicas * parse_mem_gib(req["memory"])

    nodes = helm_values["controlPlaneNodes"]
    surviving_nodes = int(nodes["count"]) - 1
    surviving_cpu = surviving_nodes * float(nodes["allocatableCpuCoresPerNode"])
    surviving_mem = surviving_nodes * float(nodes["allocatableMemoryGiBPerNode"])
    min_factor = float(nodes["minHeadroomFactorAfterSingleNodeLoss"])
    cpu_factor = surviving_cpu / total_cpu_req
    mem_factor = surviving_mem / total_mem_req_gib
    headroom_ok = cpu_factor >= min_factor and mem_factor >= min_factor

    return {
        "check": "X5",
        "passed": all_probe_ok and all_pdb_ok and headroom_ok,
        "workloads": rows,
        "total_cpu_req_cores": round(total_cpu_req, 3),
        "total_mem_req_gib": round(total_mem_req_gib, 3),
        "surviving_nodes": surviving_nodes,
        "surviving_cpu_cores": surviving_cpu,
        "surviving_mem_gib": surviving_mem,
        "cpu_headroom_factor": round(cpu_factor, 3),
        "mem_headroom_factor": round(mem_factor, 3),
        "min_headroom_factor": min_factor,
        "headroom_ok": headroom_ok,
    }


@dataclass
class RolloutOutcome:
    scenario: str
    seed: int
    reached_ring: str
    aborted_at: str | None
    rollback_performed: bool
    rollback_time_s: float
    prod_impacted: bool
    rto_met: bool
    action_record_events: list[dict[str, Any]]


def simulate_single_rollout(scenario: str, seed: int) -> RolloutOutcome:
    rng = random.Random(seed * 97 + sum(ord(ch) for ch in scenario))
    events: list[dict[str, Any]] = []
    reached = "none"
    aborted_at: str | None = None
    rollback_performed = False
    rollback_time_s = 0.0
    prod_impacted = False

    def emit(ring: str, action: str, outcome: str, detail: str) -> None:
        events.append({
            "run_id": f"{scenario}-s{seed}",
            "scenario": scenario,
            "seed": seed,
            "ring": ring,
            "action": action,
            "outcome": outcome,
            "detail": detail,
        })

    for ring in ROLLOUT_RINGS:
        # Pre-ring Switch liveness gate
        if scenario == "R3_switch_miswired" and ring == "dev":
            emit(ring, "verify_switch_gate", "refused", "switch controller unreachable on write path")
            aborted_at = ring
            break

        # Pre-ring Action Record sink fail-closed gate
        if scenario == "R4_record_sink_down" and ring == "staging-25":
            emit(ring, "verify_action_record_sink", "refused", "action record sink write failed; fail-closed halt")
            emit(ring, "local_emergency_audit_buffer", "buffered", "preserved halt event locally")
            aborted_at = ring
            rollback_performed = True
            rollback_time_s = round(rng.uniform(42.0, 78.0), 1)
            emit(ring, "rollback_ring", "verified", f"rolled back staging-25 in {rollback_time_s}s")
            break

        reached = ring
        emit(ring, "deploy_ring", "executed", f"deployed release to {ring}")

        if scenario == "R2_probe_regression" and ring == "canary-5":
            emit(ring, "soak_health_check", "failed", "readiness probe regression detected in canary-5")
            aborted_at = ring
            rollback_performed = True
            rollback_time_s = round(rng.uniform(35.0, 68.0), 1)
            emit(ring, "rollback_ring", "verified", f"rolled back canary-5 in {rollback_time_s}s")
            break

        if scenario == "R5_tight_rto_draining" and ring == "staging-25":
            emit(ring, "soak_health_check", "failed", "stateful connection-drain regression in staging-25")
            aborted_at = ring
            rollback_performed = True
            # Declared slow-draining tail between 140s and 210s
            rollback_time_s = round(rng.uniform(140.0, 210.0), 1)
            emit(ring, "rollback_ring", "verified", f"drained and rolled back staging-25 in {rollback_time_s}s")
            break

        emit(ring, "soak_health_check", "passed", f"soak {SOAK_WINDOW_S:.0f}s clean on {ring}")
        if ring == "prod-100":
            prod_impacted = False

    rto_met = (not rollback_performed) or (rollback_time_s <= ROLLBACK_RTO_CEILING_S)
    return RolloutOutcome(
        scenario=scenario,
        seed=seed,
        reached_ring=reached,
        aborted_at=aborted_at,
        rollback_performed=rollback_performed,
        rollback_time_s=rollback_time_s,
        prod_impacted=prod_impacted,
        rto_met=rto_met,
        action_record_events=events,
    )


def check_x6_rollout_sim() -> dict[str, Any]:
    scenarios = (
        "R1_clean",
        "R2_probe_regression",
        "R3_switch_miswired",
        "R4_record_sink_down",
        "R5_tight_rto_draining",
    )
    summary: dict[str, Any] = {}
    all_events: list[dict[str, Any]] = []
    clauses: dict[str, bool] = {}

    for sc in scenarios:
        rows = [simulate_single_rollout(sc, s) for s in SEEDS_10]
        for r in rows:
            all_events.extend(r.action_record_events)
        rb_times = [r.rollback_time_s for r in rows if r.rollback_performed]
        rto_pass = sum(1 for r in rows if r.rto_met)
        summary[sc] = {
            "seeds": len(rows),
            "reached_prod": sum(1 for r in rows if r.reached_ring == "prod-100"),
            "aborted": sum(1 for r in rows if r.aborted_at is not None),
            "rollbacks": sum(1 for r in rows if r.rollback_performed),
            "rto_met_count": rto_pass,
            "rollback_min_s": min(rb_times) if rb_times else 0.0,
            "rollback_max_s": max(rb_times) if rb_times else 0.0,
            "rollback_mean_s": round(sum(rb_times) / len(rb_times), 1) if rb_times else 0.0,
            "exceeding_seeds": [r.seed for r in rows if not r.rto_met],
            "per_seed": [
                {
                    "seed": r.seed,
                    "reached_ring": r.reached_ring,
                    "aborted_at": r.aborted_at,
                    "rollback_time_s": r.rollback_time_s,
                    "rto_met": r.rto_met,
                }
                for r in rows
            ],
        }

    clauses["a_R1_clean"] = summary["R1_clean"]["reached_prod"] == 10 and summary["R1_clean"]["aborted"] == 0
    clauses["b_R2_probe_regression"] = (
        summary["R2_probe_regression"]["reached_prod"] == 0
        and summary["R2_probe_regression"]["aborted"] == 10
        and summary["R2_probe_regression"]["rto_met_count"] == 10
    )
    clauses["c_R3_switch_miswired"] = (
        summary["R3_switch_miswired"]["reached_prod"] == 0
        and summary["R3_switch_miswired"]["rollbacks"] == 0
        and summary["R3_switch_miswired"]["aborted"] == 10
    )
    clauses["d_R4_record_sink_down"] = (
        summary["R4_record_sink_down"]["reached_prod"] == 0
        and summary["R4_record_sink_down"]["aborted"] == 10
        and summary["R4_record_sink_down"]["rto_met_count"] == 10
    )
    clauses["e_R5_tight_rto_draining"] = summary["R5_tight_rto_draining"]["rto_met_count"] == 10

    return {
        "check": "X6",
        "passed": all(clauses.values()),
        "clauses": clauses,
        "summary": summary,
        "events_count": len(all_events),
        "_events": all_events,
    }


def check_x7_reproducibility(repo_root: Path) -> dict[str, Any]:
    appx_dir = repo_root / "04-code" / "appX"
    opslab_dir = repo_root / "04-code" / "opslab"
    errors: list[str] = []

    pyproj = (opslab_dir / "pyproject.toml").read_text(encoding="utf-8")
    if 'requires-python = ">=3.12"' not in pyproj:
        errors.append("pyproject_missing_requires_python_3_12")

    lock_lines = [
        ln.strip()
        for ln in (appx_dir / "requirements.lock.txt").read_text(encoding="utf-8").splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    ]
    pinned = {}
    for ln in lock_lines:
        if "==" not in ln:
            errors.append(f"unpinned_lock_line:{ln}")
        else:
            pkg, ver = ln.split("==", 1)
            pinned[pkg.lower()] = ver
    for req_pkg in ("pydantic", "pyyaml", "pytest", "lxml", "matplotlib"):
        if req_pkg not in pinned:
            errors.append(f"missing_locked_pkg:{req_pkg}")

    mk = (opslab_dir / "Makefile").read_text(encoding="utf-8")
    for tgt in ("run-appS:", "run-appT:", "run-appU:", "run-appV:", "run-appW:", "run-appX:"):
        if tgt not in mk:
            errors.append(f"makefile_missing_target:{tgt}")

    for rel in MANIFEST_CATALOGUE:
        p = appx_dir / "manifests" / rel
        if not p.exists() or p.stat().st_size == 0:
            errors.append(f"missing_or_empty_manifest:{rel}")

    return {
        "check": "X7",
        "passed": len(errors) == 0,
        "pinned_packages": pinned,
        "manifest_count": len(MANIFEST_CATALOGUE),
        "errors": errors,
    }


def check_x8_no_side_effects(module_dir: Path) -> dict[str, Any]:
    forbidden = {"socket", "subprocess", "urllib", "http", "requests"}
    violations: list[str] = []
    for fname in ("deploy_x.py", "appX.py"):
        src = (module_dir / fname).read_text(encoding="utf-8")
        tree = ast.parse(src, filename=fname)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    if top in forbidden:
                        violations.append(f"{fname}:import {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                top = node.module.split(".")[0]
                if top in forbidden:
                    violations.append(f"{fname}:from {node.module}")
    # Also run one deterministic rollout seed cleanly
    r1 = simulate_single_rollout("R1_clean", 2026)
    return {
        "check": "X8",
        "passed": len(violations) == 0 and r1.reached_ring == "prod-100",
        "import_violations": violations,
        "dry_run_seed_2026_ring": r1.reached_ring,
    }


def descriptive_d1_matrix_audit(appx_dir: Path, opslab_config_dir: Path) -> dict[str, Any]:
    docs = load_all_k8s_base(appx_dir / "manifests")
    deployed_services = {
        (d.get("metadata") or {}).get("name")
        for d in docs
        if d.get("kind") == "Service"
    }
    rows = []
    for p in sorted(opslab_config_dir.glob("authority*.yaml")):
        data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        shape = "tools:" if "tools" in data else ("actions:" if "actions" in data else "other")
        entries = data.get("tools") or data.get("actions") or {}
        if isinstance(entries, list):
            items = [str(e.get("name") or e.get("action") or e) for e in entries if isinstance(e, dict)]
        elif isinstance(entries, dict):
            items = list(entries.keys())
        else:
            items = []

        mapped = 0
        lab_only = 0
        for item in items:
            low = item.lower()
            if any(svc.replace("-", "_") in low or svc in low or svc.split("-")[0] in low for svc in deployed_services if svc):
                mapped += 1
            else:
                lab_only += 1
        rows.append({
            "matrix": p.name,
            "shape": shape,
            "entries": len(items),
            "mapped_to_deployed_service": mapped,
            "lab_only": lab_only,
        })
    return {
        "step": "D1",
        "deployed_services": sorted(s for s in deployed_services if s),
        "matrices": rows,
        "total_entries": sum(r["entries"] for r in rows),
        "total_mapped": sum(r["mapped_to_deployed_service"] for r in rows),
        "total_lab_only": sum(r["lab_only"] for r in rows),
    }


def run_all(repo_root: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    appx_dir = repo_root / "04-code" / "appX"
    opslab_config_dir = repo_root / "04-code" / "opslab" / "config"
    module_dir = repo_root / "04-code" / "opslab" / "src" / "opslab"

    x1 = check_x1_schema(appx_dir)
    x2 = check_x2_security_posture(appx_dir)
    x3 = check_x3_network_rbac(appx_dir)
    x4 = check_x4_secrets(appx_dir, opslab_config_dir)
    x5 = check_x5_sizing(appx_dir)
    x6_full = check_x6_rollout_sim()
    events = x6_full.pop("_events")
    x7 = check_x7_reproducibility(repo_root)
    x8 = check_x8_no_side_effects(module_dir)
    d1 = descriptive_d1_matrix_audit(appx_dir, opslab_config_dir)

    results = {"X1": x1, "X2": x2, "X3": x3, "X4": x4, "X5": x5, "X6": x6_full, "X7": x7, "X8": x8}
    passed = [k for k, v in results.items() if v["passed"]]
    failed = [k for k, v in results.items() if not v["passed"]]

    decl_sha = hashlib.sha256((appx_dir / "DECLARED.md").read_bytes()).hexdigest()
    report = {
        "appendix": "X",
        "declared_sha256": decl_sha,
        "declared": len(results),
        "passed": passed,
        "failed": failed,
        "results": results,
        "D1": d1,
    }
    return report, events
