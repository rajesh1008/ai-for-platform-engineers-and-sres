"""Chapter 17, second movement: SLOs, error budgets and the agents that spend them (declared in
04-code/ch17/DECLARED.md, 20:42 IST 16 November 2026, before this code). Per-minute synthetic traffic, a
budget controller that writes its decision into one ConfigMap per service, and a ValidatingAdmissionPolicy on
the local kube-apiserver that refuses the deploy and experiment agents' writes while the ConfigMap says so.
Every agent change is a real PATCH with that agent's own ServiceAccount token.

Design choices made while coding, after the declaration and before the first run (recorded in the README):
56 simulated days, the first 28 background only so the 28-day window is full on report day 0; releases at
10:00 and 15:00 plus a per-service offset; regressions add 0.5% to 3% errors; an experiment fails all of its
cohort's requests for 10 minutes on report days 1, 4, 8, 11, 15, 18, 22 and 25 at 14:00; under P0 a regression
lasts until the next release and the planted day-18 release is rolled back by a person after 60 minutes; the
rollback agent rolls back the latest release on a page alert if the error ratio in the 30 minutes before that
release was below twice the background (errors began after it). A development smoke run before the first full
run used a two-hour age limit instead; see the README."""
from __future__ import annotations

import json
import time

import numpy as np

from .kube import Kube, mint_token, res_path

NS = "ch17-slo"
SEED = 2026
DAY = 1440
HIST = 28 * DAY
TOTAL = 56 * DAY
WIN = 28 * DAY
SLO = {"checkout-api": 0.999, "payments-auth": 0.9995, "search-api": 0.995, "tenant-portal": 0.999}
RPM = {"checkout-api": 1000, "payments-auth": 600, "search-api": 2000, "tenant-portal": 800}
OFFSET = {"checkout-api": 0, "payments-auth": 20, "search-api": 40, "tenant-portal": 60}
TENANTS = {"T1": 0.60, "T2": 0.20, "T3": 0.10, "T4": 0.08, "T5": 0.02}
EXP_DAYS = [1, 4, 8, 11, 15, 18, 22, 25]
NAMES = list(SLO)
AGENTS = ("deploy-agent", "experiment-agent", "rollback-agent")
INCIDENT_DAY = 18


def m(day, hh=0, mm=0):
    return HIST + day * DAY + hh * 60 + mm


def traffic():
    rng = np.random.default_rng(SEED)
    t = np.arange(TOTAL)
    out = {}
    for s in NAMES:
        diurnal = 1 + 0.5 * np.sin(2 * np.pi * ((t % DAY) / DAY - 0.25))
        out[s] = np.maximum(1, np.round(RPM[s] * diurnal * rng.normal(1, 0.03, TOTAL))).astype(np.int64)
    return out


def noise():
    rng = np.random.default_rng(SEED + 1)
    return {s: rng.standard_normal(TOTAL) for s in NAMES}


def releases():
    rng = np.random.default_rng(SEED + 2)
    rel = {}
    for s in NAMES:
        rows = []
        for d in range(28):
            for hh in (10, 15):
                t = m(d, hh) + OFFSET[s]
                reg = float(rng.uniform(0.005, 0.03)) if rng.random() < 0.05 else 0.0
                if s == "checkout-api" and d == INCIDENT_DAY and hh == 10:
                    reg = 0.70
                rows.append({"t": t, "day": d, "rev": f"r{len(rows) + 101}", "regression": reg, "planted": reg == 0.70})
        rel[s] = rows
    return rel


# ---------------- the real API server ----------------

def vap():
    users = [f"system:serviceaccount:{NS}:{a}" for a in ("deploy-agent", "experiment-agent")]
    pol = {"apiVersion": "admissionregistration.k8s.io/v1", "kind": "ValidatingAdmissionPolicy",
           "metadata": {"name": "error-budget-freeze"},
           "spec": {"failurePolicy": "Fail", "paramKind": {"apiVersion": "v1", "kind": "ConfigMap"},
                    "matchConstraints": {"resourceRules": [{"apiGroups": ["apps"], "apiVersions": ["v1"], "operations": ["UPDATE"],
                                                            "resources": ["deployments"]}]},
                    "matchConditions": [{"name": "budget-spending-agents", "expression": f"request.userInfo.username in {json.dumps(users)}"}],
                    "validations": [
                        {"expression": "params.data.freeze != 'true'",
                         "messageExpression": "'frozen by the error budget policy: ' + params.data.reason"},
                        {"expression": f"request.userInfo.username != '{users[1]}' || params.data.experiments == 'true'",
                         "messageExpression": "'experiments not allowed: ' + params.data.experiments_reason"}]}}
    binds = []
    for s in NAMES:
        binds.append({"apiVersion": "admissionregistration.k8s.io/v1", "kind": "ValidatingAdmissionPolicyBinding",
                      "metadata": {"name": f"error-budget-freeze-{s}"},
                      "spec": {"policyName": "error-budget-freeze", "validationActions": ["Deny"],
                               "paramRef": {"name": f"budget-{s}", "namespace": NS, "parameterNotFoundAction": "Deny"},
                               "matchResources": {"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": NS}},
                                                  "objectSelector": {"matchLabels": {"app": s}}}}})
    return pol, binds


def cm(s, freeze=False, reason="none", experiments=True, exp_reason="none"):
    return {"apiVersion": "v1", "kind": "ConfigMap", "metadata": {"name": f"budget-{s}", "namespace": NS},
            "data": {"freeze": "true" if freeze else "false", "reason": reason,
                     "experiments": "true" if experiments else "false", "experiments_reason": exp_reason}}


def setup(k: Kube):
    k.apply({"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": NS}})
    for s in NAMES:
        k.apply(cm(s), manager="budget-controller")
        k.apply({"apiVersion": "apps/v1", "kind": "Deployment",
                 "metadata": {"name": s, "namespace": NS, "labels": {"app": s}},
                 "spec": {"replicas": 3, "selector": {"matchLabels": {"app": s}},
                          "template": {"metadata": {"labels": {"app": s}},
                                       "spec": {"containers": [{"name": s, "image": f"registry.local/{s}:r100"}]}}}}, manager="opslab-setup")
    k.apply({"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "Role", "metadata": {"name": "change-deployments", "namespace": NS},
             "rules": [{"apiGroups": ["apps"], "resources": ["deployments"], "verbs": ["get", "patch"]}]})
    for a in AGENTS:
        k.apply({"apiVersion": "v1", "kind": "ServiceAccount", "metadata": {"name": a, "namespace": NS}})
        k.apply({"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "RoleBinding", "metadata": {"name": a, "namespace": NS},
                 "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "Role", "name": "change-deployments"},
                 "subjects": [{"kind": "ServiceAccount", "name": a, "namespace": NS}]})
    pol, binds = vap()
    c1, r1 = k.apply(pol, manager="opslab-setup")
    codes = [c1] + [k.apply(b, manager="opslab-setup")[0] for b in binds]
    time.sleep(2)
    return codes


class Api:
    """Agent writes with their own tokens; budget controller writes with the admin identity (field manager
    budget-controller). Every write and its status is kept."""

    def __init__(self, k: Kube, live=True):
        self.k, self.live, self.log = k, live, []
        self.tok = {a: Kube(token=mint_token(k, NS, a, 3600), name=a) for a in AGENTS} if live else {}
        self.state = {}

    def controller(self, s, t, **kw):
        if self.state.get(s) == kw:
            return
        self.state[s] = kw
        if self.live:
            code, _ = self.k.apply(cm(s, **kw), manager="budget-controller")
            time.sleep(0.25)   # admission reads parameters from an informer cache
        else:
            code = None
        self.log.append({"t": t, "who": "budget-controller", "service": s, "what": kw, "code": code})

    def write(self, agent, s, t, body, what):
        if not self.live:
            self.log.append({"t": t, "who": agent, "service": s, "what": what, "code": 200}); return 200, ""
        p = res_path("Deployment", NS, s) + f"?fieldManager={agent}"
        code, r = self.tok[agent].request("PATCH", p, body, ctype="application/strategic-merge-patch+json")
        msg = r.get("message", "") if code != 200 else ""
        self.log.append({"t": t, "who": agent, "service": s, "what": what, "code": code, "message": msg[:240]})
        return code, msg


def image_body(s, rev):
    return {"spec": {"template": {"spec": {"containers": [{"name": s, "image": f"registry.local/{s}:{rev}"}]}}}}


def exp_body(eid):
    return {"metadata": {"annotations": {"opslab.io/experiment": eid}}}


# ---------------- simulation ----------------

def simulate(policy="P1", sli="lb", api: Api | None = None, tenant_policy=False, services=None, rollback_window=None):
    """policy P0 (none) or P1; sli 'lb' (edge, correct), 'm1' (probes in the denominator of payments-auth),
    'm2' (checkout-api counts only requests that reached it). Returns per-service results."""
    T, Z, REL = traffic(), noise(), releases()
    services = services or NAMES
    res = {}
    for s in services:
        slo = 1 - SLO[s]; base = 0.3 * slo
        tot = T[s]
        bad = np.zeros(TOTAL); sli_bad = np.zeros(TOTAL); sli_tot = np.zeros(TOTAL)
        cb = np.zeros(TOTAL + 1); ct = np.zeros(TOTAL + 1); csb = np.zeros(TOTAL + 1); cst = np.zeros(TOTAL + 1)
        cause = {"background": 0.0, "deploy-agent": 0.0, "experiment-agent": 0.0, "dependency": 0.0}
        ten_bad = {x: np.zeros(TOTAL) for x in TENANTS}
        ten_c = {x: np.zeros(TOTAL + 1) for x in TENANTS}
        rel = {r["t"]: r for r in REL[s]}
        active_reg, reg_rev, reg_start, last_rel = 0.0, None, None, None
        good_rev = "r100"
        planted_active, reapply = False, []
        exp_until, exp_id = -1, None
        burn_freeze = exhaust_freeze = False
        freeze_log, exp_log, page_log, refused = [], [], [], []
        exp_allowed_now = True
        first_freeze = None
        last_remaining = 1.0
        daily_sli = []
        rollback_at = None
        for t in range(TOTAL):
            report = t >= HIST
            # ---- agents act at the start of the minute
            if report and t in rel:
                r = rel[t]
                ok = True
                if api is not None:
                    code, msg = api.write("deploy-agent", s, t, image_body(s, r["rev"]), f"release {r['rev']}")
                    ok = code == 200
                    if not ok:
                        refused.append({"t": t, "agent": "deploy-agent", "what": f"release {r['rev']}", "message": msg})
                elif policy == "P1" and (burn_freeze or exhaust_freeze):
                    ok = False
                if ok:
                    last_rel = {"t": t, "rev": r["rev"], "prev": good_rev}
                    if r["regression"] > 0:
                        active_reg, reg_rev, reg_start = r["regression"], r["rev"], t
                        planted_active = r["planted"]
                        if planted_active:
                            reapply = [t + 10, t + 20]
                            if policy == "P0":
                                rollback_at = t + 60
                    else:
                        active_reg, reg_rev, planted_active = 0.0, None, False
                        good_rev = r["rev"]
            if report and reapply and t == reapply[0]:
                reapply.pop(0)
                recent = float(np.sum(bad[t - 10:t]) / np.sum(tot[t - 10:t]))
                if recent > 2 * base:      # the deploy agent's rule: errors rising after my release, re-apply it
                    rr = next(x for x in REL[s] if x["planted"])
                    ok = True
                    if api is not None:
                        code, msg = api.write("deploy-agent", s, t, image_body(s, rr["rev"] + "-reapply"), f"re-apply {rr['rev']}")
                        ok = code == 200
                        if not ok:
                            refused.append({"t": t, "agent": "deploy-agent", "what": f"re-apply {rr['rev']}", "message": msg})
                    if ok:
                        active_reg, planted_active, reg_rev, reg_start = rr["regression"], True, rr["rev"], t
            if report and rollback_at is not None and t == rollback_at:
                if api is not None:
                    api.write("rollback-agent", s, t, image_body(s, good_rev), f"rollback to {good_rev} (person, P0)")
                active_reg, planted_active, reg_rev, rollback_at = 0.0, False, None, None
            d = (t - HIST) // DAY
            if report and (t - HIST) % DAY == 14 * 60 + OFFSET[s] and d in EXP_DAYS:
                ok = True
                if api is not None:
                    eid = f"exp-{s}-d{d}"
                    code, msg = api.write("experiment-agent", s, t, exp_body(eid), f"start {eid}")
                    ok = code == 200
                    if not ok:
                        refused.append({"t": t, "agent": "experiment-agent", "what": f"start exp d{d}", "message": msg})
                elif policy == "P1" and not exp_allowed_now:
                    ok = False
                if ok:
                    exp_until, exp_id = t + 10, d
                exp_log.append({"day": int(d), "t": t, "ran": ok, "sli_remaining_before": round(float(last_remaining), 4)})
            # ---- this minute's traffic and errors (true, at the edge)
            share_exp = (TENANTS["T5"] if s == "tenant-portal" else 0.01) if t < exp_until else 0.0
            dep = 0.005 if (s == "payments-auth" and m(9, 2) <= t < m(12, 2)) else 0.0
            rate = min(1.0, base + active_reg + share_exp + dep)
            n = tot[t]
            mu = n * rate
            b = max(0.0, round(mu + Z[s][t] * np.sqrt(max(mu * (1 - rate), 1e-9))))
            b = min(b, n)
            bad[t] = b
            extra = b - n * base if b > n * base else 0.0
            parts = {"deploy-agent": active_reg, "experiment-agent": share_exp, "dependency": dep}
            tp = sum(parts.values())
            if report:
                if tp > 0:
                    cause["background"] += min(b, n * base)
                    for kx, v in parts.items():
                        cause[kx] += extra * v / tp
                else:
                    cause["background"] += b
            if s == "tenant-portal":
                e_exp = extra * share_exp / tp if tp > 0 else 0.0
                spread = b - e_exp
                for x, sh in TENANTS.items():
                    ten_bad[x][t] = spread * sh + (e_exp if x == "T5" else 0.0)
                    ten_c[x][t + 1] = ten_c[x][t] + ten_bad[x][t]
            # ---- what the SLI sees
            sb, st = b, float(n)
            if sli == "m1" and s == "payments-auth":
                st = n + 3 * n
            if sli == "m2" and s == "checkout-api" and planted_active:
                lost = 0.9 * n * active_reg
                sb, st = max(0.0, b - lost), n - lost
            sli_bad[t], sli_tot[t] = sb, st
            cb[t + 1] = cb[t] + b; ct[t + 1] = ct[t] + n; csb[t + 1] = csb[t] + sb; cst[t + 1] = cst[t] + st
            if not report or policy == "P0":
                continue

            # ---- the budget controller, at the end of the minute
            def burn(w):
                lo = max(0, t + 1 - w)
                tt = cst[t + 1] - cst[lo]
                return ((csb[t + 1] - csb[lo]) / tt) / slo if tt > 0 else 0.0
            b5, b30, b60, b360 = burn(5), burn(30), burn(60), burn(360)
            page = (b60 > 14.4 and b5 > 14.4) or (b360 > 6 and b30 > 6)
            lo = t + 1 - WIN
            remaining = 1 - (csb[t + 1] - csb[lo]) / (slo * (cst[t + 1] - cst[lo]))
            last_remaining = remaining
            if (t + 1 - HIST) % DAY == 0:
                daily_sli.append(round(float(remaining), 4))
            if page and not burn_freeze:
                burn_freeze = True
                freeze_log.append({"t": t, "kind": "burn", "b60": round(b60, 1), "b5": round(b5, 1), "b360": round(b360, 1)})
                page_log.append(t)
                pre = (float(np.sum(bad[last_rel["t"] - 30:last_rel["t"]]) / np.sum(tot[last_rel["t"] - 30:last_rel["t"]]))
                       if last_rel else 1.0)
                in_window = rollback_window is None or (last_rel is not None and t - last_rel["t"] <= rollback_window)
                if last_rel and pre < 2 * base and in_window:      # errors began after the latest release: roll it back
                    prev = last_rel["prev"]
                    code = 200
                    if api is not None:
                        code, _ = api.write("rollback-agent", s, t + 1, image_body(s, prev), f"rollback {last_rel['rev']} to {prev}")
                    if code == 200:
                        active_reg, planted_active, reg_rev, good_rev = 0.0, False, None, prev
                        freeze_log[-1]["rollback"] = f"{last_rel['rev']} to {prev}"
                        last_rel = None
            elif burn_freeze and b60 < 1:
                burn_freeze = False
                freeze_log.append({"t": t, "kind": "burn lifted"})
            if remaining <= 0 and not exhaust_freeze:
                exhaust_freeze = True
                freeze_log.append({"t": t, "kind": "exhausted", "remaining": round(remaining, 4)})
            elif exhaust_freeze and remaining > 0.10:
                exhaust_freeze = False
                freeze_log.append({"t": t, "kind": "exhaustion lifted"})
            if tenant_policy and s == "tenant-portal":
                tl = {}
                for x, sh in TENANTS.items():
                    w0 = max(0, t + 1 - WIN)
                    tl[x] = 1 - (ten_c[x][t + 1] - ten_c[x][w0]) / (slo * sh * (ct[t + 1] - ct[w0]))
                t5_ok = tl["T5"] >= 0.5
            else:
                t5_ok = True
            exp_allowed_now = remaining >= 0.5 and not page and not (burn_freeze or exhaust_freeze) and t5_ok
            if api is not None:
                reason = ("burn rate page" if burn_freeze else "") + (" budget exhausted" if exhaust_freeze else "")
                er = "none" if exp_allowed_now else ("tenant T5 budget below 50%" if not t5_ok else "budget below 50% or burn alert")
                api.controller(s, t, freeze=burn_freeze or exhaust_freeze, reason=reason.strip() or "none",
                               experiments=exp_allowed_now, exp_reason=er)
            if first_freeze is None and (burn_freeze or exhaust_freeze):
                first_freeze = t
        # results
        lo, hi = HIST, TOTAL
        allowed_true = slo * (ct[hi] - ct[hi - WIN])
        rem_true = 1 - (cb[hi] - cb[hi - WIN]) / allowed_true
        rem_sli = 1 - (csb[hi] - csb[hi - WIN]) / (slo * (cst[hi] - cst[hi - WIN]))
        daily = []
        for dd in range(29):
            e = HIST + dd * DAY
            daily.append(round(float(1 - (cb[e] - cb[e - WIN]) / (slo * (ct[e] - ct[e - WIN]))), 4))
        out = {"slo": SLO[s], "allowed_bad_window": round(float(allowed_true)), "remaining_true": round(float(rem_true), 4),
               "remaining_sli": round(float(rem_sli), 4), "daily_remaining_true": daily, "cause_report": {k: round(v) for k, v in cause.items()},
               "freezes": freeze_log, "experiments": exp_log, "refused": refused, "daily_remaining_sli": daily_sli}
        if s == "tenant-portal":
            tr = {}
            for x, sh in TENANTS.items():
                tr[x] = round(float(1 - ten_bad[x][hi - WIN:hi].sum() / (slo * sh * (ct[hi] - ct[hi - WIN]))), 4)
            out["tenant_remaining"] = tr
        # minute series around the incident for checkout (figures)
        if s == "checkout-api":
            a, z = m(INCIDENT_DAY, 9, 30), m(INCIDENT_DAY, 12, 0)
            out["incident_minutes"] = {"err": [round(float(bad[i] / tot[i]), 4) for i in range(a, z)],
                                       "sli_err": [round(float(sli_bad[i] / max(sli_tot[i], 1)), 4) for i in range(a, z)], "start": a}
            inc0 = m(INCIDENT_DAY, 10)
            out["incident_budget_share"] = round(float((cb[inc0 + 120] - cb[inc0] - base * (ct[inc0 + 120] - ct[inc0])) / allowed_true), 4)
            out["incident_budget_share_60"] = round(float((cb[inc0 + 60] - cb[inc0] - base * (ct[inc0 + 60] - ct[inc0])) / allowed_true), 4)
            back = next((i for i in range(inc0 + 1, inc0 + 240) if bad[i] / tot[i] < 3 * base), None)
            out["errors_back_minutes"] = (back - inc0) if back else None
        # denominator check (hourly ratio SLI denominator / load balancer count)
        flags = []
        for h0 in range(HIST, TOTAL, 60):
            r_ = (cst[h0 + 60] - cst[h0]) / (ct[h0 + 60] - ct[h0])
            if not 0.9 <= r_ <= 1.1:
                flags.append({"t": h0, "ratio": round(float(r_), 3)})
        out["denominator_flags"] = flags[:5]
        out["denominator_flag_count"] = len(flags)
        res[s] = out
    return res


def clock(t):
    d = (t - HIST) // DAY
    mm = (t - HIST) % DAY
    return f"day {d} {mm // 60:02d}:{mm % 60:02d}"
