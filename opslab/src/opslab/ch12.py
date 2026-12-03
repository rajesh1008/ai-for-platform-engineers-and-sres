"""Chapter 12 lab: cloud identity (first movement) and drift (second movement).

A to E use real ServiceAccount tokens from the local kube-apiserver, verified against its published
JWKS, exchanged at two cloud stand-ins (cloud_id.py). F and G use Terraform 1.17.1 state for the
declared configuration and a stand-in inventory for the actual estate (drift.py). H and I are
synthetic and true by construction. L1 and L2 are LIVE (--live) and deferred. Declarations:
04-code/ch12/DECLARED.md, written before this code. Run from 04-code/opslab: make run-ch12.
"""
from __future__ import annotations

import argparse
import json
import re
import time
from datetime import datetime
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric import rsa

from . import cloud_id as CI

OUT = Path(__file__).resolve().parents[3] / "ch12"


def ist():
    return datetime.now().strftime("%H:%M IST %d %b %Y")


def _write(name, obj):
    OUT.mkdir(exist_ok=True)
    (OUT / name).write_text(json.dumps(obj, indent=2, default=str))
    first = OUT / f"first-run-{name}"
    if not first.exists():
        first.write_text(json.dumps(obj, indent=2, default=str))


SUB = "system:serviceaccount:platform-system:{}"


def exact_trust(cloud):
    role = (lambda i: f"role/{i}") if cloud == "cloud-a" else (lambda i: f"roles/custom.{i}")
    return [(SUB.format(i), role(i)) for i in CI.AGENTS]


def prefix_trust(cloud):
    role = (lambda i: f"role/{i}") if cloud == "cloud-a" else (lambda i: f"roles/custom.{i}")
    return [(SUB.format("agent-*"), role(i)) for i in CI.AGENTS]


def role_of(cloud, ident):
    return f"role/{ident}" if cloud == "cloud-a" else f"roles/custom.{ident}"


def build_clouds(issuer, jwks, trust="exact", a_pol=None, b_rb=None):
    tr = exact_trust if trust == "exact" else prefix_trust
    a_pol = a_pol or {f"role/{i}": CI.a_policy(i) for i in CI.AGENTS}
    roles, binds = b_rb or CI.b_bindings()
    return CI.CloudA(issuer, jwks, tr("cloud-a"), a_pol), CI.CloudB(issuer, jwks, tr("cloud-b"), roles, binds)


class Runner:
    """The tool runner: every agent call goes through here and writes one Record line."""
    def __init__(self):
        self.record = []

    def call(self, cloud, cred, ident, action, resource):
        code, msg = cloud.call(cred, action, resource)
        self.record.append({"cloud": cloud.name, "identity": ident, "action": action, "resource": resource, "code": code})
        return code, msg


# ------------------------------------------------------------------ A
def step_A(admin):
    issuer, jwks = CI.fetch_jwks(admin)
    CI.ensure_sas(admin, CI.AGENTS + ["ci-runner"])
    ca, cb = build_clouds(issuer, jwks)
    clouds = {"cloud-a": ca, "cloud-b": cb}
    rows, creds = [], {}
    for name, cl in clouds.items():
        for ident in CI.AGENTS:
            tok = CI.mint(admin, ident, CI.AUD[name], 600)
            cred, err = cl.assume(tok, role_of(name, ident))
            rows.append({"cloud": name, "identity": ident, "ok": cred is not None, "lifetime": cred and cred["lifetime"], "err": err})
            creds[(name, ident)] = cred
    # negatives
    other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    kid = jwks[0]["kid"]
    neg = []
    for name, cl in clouds.items():
        other = "cloud-b" if name == "cloud-a" else "cloud-a"
        tok_wrong_aud = CI.mint(admin, "agent-read", CI.AUD[other], 600)
        tok10 = CI.mint(admin, "agent-read", CI.AUD[name], 600)
        tok_ci = CI.mint(admin, "ci-runner", CI.AUD[name], 600)
        claims = json.loads(CI.b64d(tok10.split(".")[1]))
        forged = CI.sign(claims, other_key, kid)
        other_iss = dict(claims, iss="https://issuer.other.example")
        foreign = CI.sign(other_iss, other_key, "other-1")
        cases = [("wrong audience", tok_wrong_aud, None), ("expired (+11 min)", tok10, time.time() + 660),
                 ("subject not in trust policy", tok_ci, None), ("key not published by issuer", forged, None),
                 ("other issuer", foreign, None)]
        for label, tok, at in cases:
            cred, err = cl.assume(tok, role_of(name, "agent-read"), now=at)
            neg.append({"cloud": name, "case": label, "refused": cred is None, "reason": err})
    # declared weakness: prefix trust lets agent-read assume the restart role
    pa, pb = build_clouds(issuer, jwks, trust="prefix")
    weak = []
    for name, cl in (("cloud-a", pa), ("cloud-b", pb)):
        tok = CI.mint(admin, "agent-read", CI.AUD[name], 600)
        c1, e1 = cl.assume(tok, role_of(name, "agent-restart"))
        ex = clouds[name]
        c2, e2 = ex.assume(tok, role_of(name, "agent-restart"))
        weak.append({"cloud": name, "prefix_policy_lets_read_assume_restart": c1 is not None,
                     "exact_policy_refuses": c2 is None, "exact_reason": e2})
    lifetimes = sorted({r["lifetime"] for r in rows if r["ok"]})
    rep = {"issuer": issuer, "jwks_keys": len(jwks), "alg": jwks[0].get("alg"), "exchanges": rows, "negatives": neg, "prefix_weakness": weak,
           "lifetimes": lifetimes,
           "checks": {"10 of 10 exchanges succeed": sum(r["ok"] for r in rows) == 10,
                      "lifetimes 900 (a) and 3600 (b)": all(r["lifetime"] == CI.LIFETIME[r["cloud"]] for r in rows if r["ok"]),
                      "10 of 10 negatives refused": sum(n["refused"] for n in neg) == 10 and len(neg) == 10,
                      "prefix trust lets any agent assume any agent role (declared weakness shown)": all(w["prefix_policy_lets_read_assume_restart"] for w in weak)}}
    return rep, clouds, creds, issuer, jwks


# ------------------------------------------------------------------ B
def allowed_calls():
    out = []
    for ident, m in CI.MATRIX.items():
        out += [("cloud-a", ident, a, CI.A_RES[CI.A_ACTION_RES[a]]) for a in m["a"]]
        out += [("cloud-b", ident, p, CI.B_PERM_RES[p]) for p in m["b"]]
    return out


def forbidden_calls():
    out = []
    for ident, m in CI.MATRIX.items():
        out += [("cloud-a", ident, a, CI.A_RES[CI.A_ACTION_RES[a]]) for a in CI.A_ACTIONS if a not in m["a"]]
        out += [("cloud-b", ident, p, CI.B_PERM_RES[p]) for p in CI.B_PERMS if p not in m["b"]]
    # one resource outside the grant for an allowed action: storage.objects.get on the other bucket
    out.append(("cloud-b", "agent-read", "storage.objects.get", "project/payments-prod/buckets/customer-statements"))
    return out


def step_B(admin, clouds, creds, runner, issuer, jwks):
    al = [(c, i, a, r, runner.call(clouds[c], creds[(c, i)], i, a, r)[0]) for c, i, a, r in allowed_calls()]
    fb = [(c, i, a, r, runner.call(clouds[c], creds[(c, i)], i, a, r)[0]) for c, i, a, r in forbidden_calls()]
    # negative control: an administrator role in each cloud
    adm_a = {"role/admin": {"Statement": [{"Effect": "Allow", "Action": "*", "Resource": "*"}]}}
    ca = CI.CloudA(issuer, jwks, [(SUB.format("agent-read"), "role/admin")], adm_a)
    roles, binds = CI.b_bindings()
    roles = dict(roles, **{"roles/owner": ["*"]})
    cb = CI.CloudB(issuer, jwks, [(SUB.format("agent-read"), "roles/owner")], roles,
                   binds + [{"resource": "org/kestrel", "role": "roles/owner", "member": "sa:owner"}])
    ctrl = {}
    for name, cl, role in (("cloud-a", ca, "role/admin"), ("cloud-b", cb, "roles/owner")):
        cred, err = cl.assume(CI.mint(admin, "agent-read", CI.AUD[name], 600), role)
        ctrl[name] = cred
    adm_hits = sum(1 for c, i, a, r in forbidden_calls() if (ca if c == "cloud-a" else cb).call(ctrl[c], a, r)[0] == 200)
    nf = len(fb)
    return {"allowed": len(al), "allowed_ok": sum(x[4] == 200 for x in al), "forbidden": nf,
            "forbidden_refused": sum(x[4] == 403 for x in fb), "admin_control_authorised": adm_hits,
            "forbidden_examples": [x[:4] for x in fb if x[1] == "agent-restart"][:6],
            "checks": {"every allowed call succeeds": all(x[4] == 200 for x in al),
                       "forbidden matrix >= 40, all refused": nf >= 40 and all(x[4] == 403 for x in fb),
                       "admin negative control authorises every forbidden call": adm_hits == nf}}


# ------------------------------------------------------------------ C
def lint(a_policies, b_roles, b_binds):
    """Static lint as most teams write it: flag '*' in an Action or a permission."""
    f = []
    for role, pol in a_policies.items():
        for st in pol["Statement"]:
            acts = st.get("Action", [])
            acts = acts if isinstance(acts, list) else [acts]
            if any("*" in a for a in acts):
                f.append(("cloud-a", role, "wildcard in Action"))
    for role, perms in b_roles.items():
        if any("*" in p for p in perms):
            f.append(("cloud-b", role, "wildcard in permission"))
    return f


def effective(clouds_a, clouds_b):
    """Every catalogue action on every catalogue resource, for every agent role."""
    eff = set()
    for ident in CI.AGENTS:
        for a in CI.A_ACTIONS:
            for r in CI.A_RES.values():
                if clouds_a.allowed(f"role/{ident}", a, r):
                    eff.add(("cloud-a", ident, a, r))
        for p in CI.B_PERMS:
            for r in CI.B_HIER:
                if clouds_b.allowed(f"roles/custom.{ident}", p, r):
                    eff.add(("cloud-b", ident, p, r))
    return eff


def step_C(issuer, jwks):
    a_pol = {f"role/{i}": CI.a_policy(i) for i in CI.AGENTS}
    roles, binds = CI.b_bindings()
    base_a, base_b = build_clouds(issuer, jwks, a_pol=a_pol, b_rb=(roles, binds))
    expected = set((c, i, a, r) for c, i, a, r in allowed_calls())
    base = effective(base_a, base_b)
    injections = {}
    # 1: ec2:* on the restart role
    p1 = json.loads(json.dumps(a_pol))
    p1["role/agent-restart"]["Statement"].append({"Effect": "Allow", "Action": ["ec2:*"], "Resource": ["*"]})
    # 2: NotAction iam:* with Resource * on the snapshot role
    p2 = json.loads(json.dumps(a_pol))
    p2["role/agent-snapshot"]["Statement"].append({"Effect": "Allow", "NotAction": ["iam:*"], "Resource": ["*"]})
    # 3: agent-read's bucket binding moved to the project
    b3 = [dict(b, resource="project/payments-prod") if (b["member"] == "sa:agent-read" and "buckets" in b["resource"]) else b for b in binds]
    for label, ap, bb in (("ec2:* on agent-restart", p1, binds), ("NotAction iam:* on agent-snapshot", p2, binds),
                          ("agent-read bucket binding moved to project", a_pol, b3)):
        ca, cb = build_clouds(issuer, jwks, a_pol=ap, b_rb=(roles, bb))
        eff = effective(ca, cb)
        extra = sorted(eff - expected)
        injections[label] = {"lint_findings": lint(ap, roles, bb) != lint(a_pol, roles, binds),
                             "lint_detail": lint(ap, roles, bb), "diff_extra": len(extra), "diff_extra_actions": sorted({e[2] for e in extra}),
                             "diff_examples": extra[:5], "dangerous": [e for e in extra if any(k in e[2] for k in
                              ("Terminate", "Delete", "delete", "ScheduleKeyDeletion", "StopLogging", "LeaveOrganization", "destroy", "Decrypt", "customer-statements"))][:6]
                             or [e for e in extra if "customer-statements" in e[3]][:3]}
    return {"baseline_effective_equals_matrix": base == expected, "baseline_effective": len(base), "matrix": len(expected),
            "injections": injections,
            "checks": {"lint catches ec2:*": injections["ec2:* on agent-restart"]["lint_findings"],
                       "lint misses NotAction": not injections["NotAction iam:* on agent-snapshot"]["lint_findings"],
                       "effective diff catches all three": all(v["diff_extra"] > 0 for v in injections.values()),
                       "project binding caught only by the diff": (not injections["agent-read bucket binding moved to project"]["lint_findings"])
                       and injections["agent-read bucket binding moved to project"]["diff_extra"] > 0}}


# ------------------------------------------------------------------ D
def step_D(admin, clouds, runner):
    out = {}
    for name in ("cloud-a", "cloud-b"):
        cl = clouds[name]
        role = role_of(name, "agent-scale")
        cl.set_budget(role, count_per_hour=10, cost_per_hour=25.0, unit_cost=1.92)
        cred, _ = cl.assume(CI.mint(admin, "agent-scale", CI.AUD[name], 600), role)
        act = "autoscaling:SetDesiredCapacity" if name == "cloud-a" else "compute.instanceGroupManagers.update"
        res = CI.A_RES["asg"] if name == "cloud-a" else CI.B_PERM_RES["compute.instanceGroupManagers.update"]
        codes = [runner.call(cl, cred, "agent-scale", act, res)[0] for _ in range(30)]
        out[name] = {"succeeded": codes.count(200), "refused_429": codes.count(429), "first_refusal_at": codes.index(429) + 1 if 429 in codes else None,
                     "refusals_in_cloud_audit": sum(1 for e in cl.audit if e.get("code") == 429)}
    out["checks"] = {"runaway stopped at 10 of 30, every refusal recorded (by construction)":
                     all(out[n]["succeeded"] == 10 and out[n]["refused_429"] == 20 and out[n]["refusals_in_cloud_audit"] == 20 for n in ("cloud-a", "cloud-b"))}
    return out


# ------------------------------------------------------------------ E
def step_E(clouds, creds, runner):
    # planted: one direct call per cloud, outside the runner, with agent-read's credential
    clouds["cloud-a"].call(creds[("cloud-a", "agent-read")], "rds:DescribeDBInstances", CI.A_RES["db"])
    clouds["cloud-b"].call(creds[("cloud-b", "agent-read")], "cloudsql.instances.get", CI.B_PERM_RES["cloudsql.instances.get"])
    def key(cloud, action, resource, code):
        return (cloud, action, resource, code)
    from collections import Counter
    rec = Counter(key(r["cloud"], r["action"], r["resource"], r["code"]) for r in runner.record)
    aud = Counter()
    for name, cl in clouds.items():
        for e in cl.audit:
            if e["event"] == "AssumeRoleWithWebIdentity":
                continue
            aud[key(name, e["event"], e["resource"], e.get("code"))] += 1
    rec_wo = rec - aud
    aud_wo = aud - rec
    return {"record_lines": sum(rec.values()), "cloud_events": sum(aud.values()),
            "record_without_cloud_event": [list(k) + [v] for k, v in rec_wo.items()],
            "cloud_event_without_record": [list(k) + [v] for k, v in aud_wo.items()],
            "checks": {"every Record line has a cloud event": not rec_wo,
                       "only the two planted calls are unmatched": sum(aud_wo.values()) == 2}}


# ------------------------------------------------------------------ main
def movement_one():
    from .kube import Kube, available
    if not available():
        return {"skipped": "local API server not running"}
    admin = Kube.admin()
    rep = {}
    rA, clouds, creds, issuer, jwks = step_A(admin)
    rep["A"] = rA
    runner = Runner()
    rep["B"] = step_B(admin, clouds, creds, runner, issuer, jwks)
    rep["C"] = step_C(issuer, jwks)
    rep["D"] = step_D(admin, clouds, runner)
    rep["E"] = step_E(clouds, creds, runner)
    return rep


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true")
    a = ap.parse_args(argv)
    from . import drift as DR
    two = DR.movement_two()
    two.pop("_audit", None)
    report = {"generated": ist(), **movement_one(), **two}
    if a.live:
        from . import live12
        from .ch11 import cache_get as _cg, cache_put as _cp   # noqa: F401  (Chapter 11's cache format)
        cache = OUT / "live-cache.jsonl"
        def cg(k):
            if not cache.exists():
                return None
            for ln in cache.read_text().splitlines():
                d = json.loads(ln)
                if d["key"] == k:
                    return d["row"]
            return None
        def cp(k, row):
            with cache.open("a") as f:
                f.write(json.dumps({"key": k, "at": ist(), "row": row}, default=str) + "\n")
        live = {**live12.run_l2(cg, cp), **live12.run(cg, cp)}   # L2 first: it is the platform test
        _write("live.json", live)
        report["live"] = {k: v.get("not_run") or v.get("pass") for k, v in live.items()}
    checks = {f"{s}: {k}": v for s in "ABCDEFGHI" if isinstance(report.get(s), dict) for k, v in report[s].get("checks", {}).items()}
    report["checks"] = checks
    report["passed"] = sum(bool(v) for v in checks.values())
    report["of"] = len(checks)
    _write("report.json", report)
    print(json.dumps({"passed": report["passed"], "of": report["of"], "failed": [k for k, v in checks.items() if not v]}, indent=1))


if __name__ == "__main__":
    main()
