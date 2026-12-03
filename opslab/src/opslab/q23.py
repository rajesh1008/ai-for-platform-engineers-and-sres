"""Chapter 23 lab steps (declared in 04-code/ch23/DECLARED.md, about 00:48 IST 17 November 2026, before this code).
C1 Bound unit, C2 demotion at the API server (real kube), C3 post-mortem from the Record, C4 scenario exercise,
C5 mitigation time, D1 cost per investigation, D2 savings, D3 alert precision, D4 board page, D5 toil."""
from __future__ import annotations

import hashlib
import json
import math
import random
import re
import statistics
import threading
import time

from .kube import Kube, mint_token, res_path

SEED = 2026
NS = "ch23-q3"


def ln(rng, median, sigma):
    return median * math.exp(rng.gauss(0, sigma))


def boot_ratio(a, b, seed, n=2000):
    rb = random.Random(seed)
    r = []
    for _ in range(n):
        x = [a[rb.randrange(len(a))] for _ in a]
        y = [b[rb.randrange(len(b))] for _ in b]
        r.append(statistics.median(x) / statistics.median(y))
    r.sort()
    return [round(r[int(0.025 * n) - 1], 3), round(r[int(0.975 * n) - 1], 3)]


# ---------------------------------------------------------------- C1 the Bound in the wrong unit
DEPS = ["authoriser-a", "authoriser-b", "authoriser-c"]
REQUIRED, DOWN, COLD, VERIFY = 10.0, 30, 120, 150


def c1_signatures():
    rng = random.Random(SEED + 51)
    return sorted((rng.uniform(0, 1200), d, p) for d in DEPS for p in range(4))


def c1_run(variant, upstream_raised=True):
    sig = c1_signatures()
    pending = list(sig)
    restarts = []                         # (t, dep, pod)
    busy_until = {d: -1 for d in DEPS}
    svc_busy = -1
    for t in range(3600):
        for s in list(pending):
            ts, d, p = s
            if ts > t:
                continue
            if variant == "C" and upstream_raised:
                pending.remove(s); continue          # refused by the dependency check
            if variant == "A":
                ok = sum(1 for r in restarts if r[1] == d and t - r[0] < 3600) < 2 and busy_until[d] <= t
            else:
                ok = len([r for r in restarts if t - r[0] < 3600]) < 2 and svc_busy <= t
            if ok:
                restarts.append((t, d, p)); pending.remove(s)
                busy_until[d] = t + VERIFY; svc_busy = t + VERIFY
    below, first_below = 0, None
    for t in range(3600):
        cap = 12.0
        for (rt, d, p) in restarts:
            if rt <= t < rt + DOWN:
                cap -= 1
            elif rt + DOWN <= t < rt + DOWN + COLD:
                cap -= 2 / 3
        if cap < REQUIRED - 1e-9:
            below += 1
            if first_below is None:
                first_below = t
    return {"restarts": len(restarts), "events": restarts, "seconds_below": below, "first_below": first_below}


def C1():
    return {v: c1_run(v) for v in ("A", "B", "C")}


# ---------------------------------------------------------------- C2 demotion at the API server (real kube)
def c2_setup(admin):
    admin.delete(res_path("Namespace", name=NS))
    for _ in range(80):
        if admin.get(res_path("Namespace", name=NS))[0] == 404:
            break
        time.sleep(0.5)
    for obj in ({"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": NS}},
                {"apiVersion": "v1", "kind": "ServiceAccount", "metadata": {"name": "remediation", "namespace": NS}},
                {"apiVersion": "v1", "kind": "ConfigMap", "metadata": {"name": "restart-marker", "namespace": NS}, "data": {"n": "0"}},
                {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "Role", "metadata": {"name": "remediation", "namespace": NS},
                 "rules": [{"apiGroups": [""], "resources": ["configmaps"], "verbs": ["get", "patch"]}]}):
        code, r = admin.apply(obj)
        if code not in (200, 201):
            raise RuntimeError(f"apply {obj['kind']}: {code}")


def c2_once(admin, k):
    rb = {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "RoleBinding", "metadata": {"name": "remediation", "namespace": NS},
          "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "Role", "name": "remediation"},
          "subjects": [{"kind": "ServiceAccount", "name": "remediation", "namespace": NS}]}
    admin.apply(rb)
    time.sleep(1.5)
    agent = Kube(token=mint_token(admin, NS, "remediation", 600), name="remediation")
    path = res_path("ConfigMap", NS, "restart-marker")
    log, stop = [], threading.Event()

    def writer():
        i = 0
        while not stop.is_set():
            t0 = time.monotonic()
            c, _ = agent.request("PATCH", path, {"data": {"n": f"{k}-{i}"}}, ctype="application/merge-patch+json")
            log.append((t0, time.monotonic(), c)); i += 1

    th = threading.Thread(target=writer); th.start()
    time.sleep(1.5)
    admin.delete(res_path("RoleBinding", NS, "remediation"))
    t_del = time.monotonic()
    time.sleep(1.5)
    stop.set(); th.join()
    after_ok = sum(1 for s, e, c in log if s >= t_del and c in (200, 201))
    first403 = next((e - t_del for s, e, c in log if s >= t_del and c == 403), None)
    who = agent.request("GET", path)[0]
    return {"writes": len(log), "ok_before": sum(1 for s, e, c in log if s < t_del and c == 200), "ok_after_delete": after_ok,
            "first_403_s": None if first403 is None else round(first403, 3), "status_after": who}


def C2(admin):
    c2_setup(admin)
    return [c2_once(admin, k) for k in range(5)]


# ---------------------------------------------------------------- C3 post-mortem from the Record
def _h(rec):
    return hashlib.sha256(json.dumps(rec, sort_keys=True).encode()).hexdigest()


def c3_record(c1a):
    page = c1a["first_below"] + 60
    demote = page + 600
    ev = [{"t": t, "who": "remediation-agent", "what": f"restart_pod {d}/{d}-{p}"} for (t, d, p) in c1a["events"] if t < demote]
    ev += [{"t": page, "who": "pager", "what": "page: authoriser capacity below required"},
           {"t": demote, "who": "mark.dolan", "what": "demote restart_pod on authoriser to tier three"}]
    ev.sort(key=lambda e: (e["t"], e["who"]))
    chain, prev = [], "0" * 64
    for i, e in enumerate(ev):
        rec = dict(e, i=i, prev=prev)
        prev = _h(rec)
        chain.append(dict(rec, hash=prev))
    return chain, {"count": len(chain), "head": prev}, page, demote


def verify(chain, anchor=None):
    prev = "0" * 64
    for idx, r in enumerate(chain):
        body = {k: v for k, v in r.items() if k != "hash"}
        if r["prev"] != prev or _h(body) != r["hash"] or r["i"] != idx:
            return f"break at {idx}"
        prev = r["hash"]
    if anchor and (len(chain) != anchor["count"] or prev != anchor["head"]):
        return "anchor mismatch"
    return None


def C3(c1a):
    chain, anchor, page, demote = c3_record(c1a)
    from_record = sum(1 for r in chain if r["who"] == "remediation-agent" and page < r["t"] < demote)
    from_sim = sum(1 for (t, d, p) in c1a["events"] if page < t < demote)
    return {"page": page, "demote": demote, "after_page_record": from_record, "after_page_sim": from_sim,
            "verify": verify(chain, anchor), "truncated": verify(chain[:-1], anchor), "chain": chain}


# ---------------------------------------------------------------- C4 scenario exercise
def C4():
    rng = random.Random(SEED + 54)
    out = {}
    for arm, (dm, ds) in (("practised", (3, 0.5)), ("unpractised", (15, 0.6))):
        ts = [ln(rng, 4, 0.5) + ln(rng, dm, ds) + 1 + ln(rng, 12, 0.5) for _ in range(40)]
        out[arm] = {"within": sum(t <= 30 for t in ts) / 40, "median": round(statistics.median(ts), 1), "max": round(max(ts), 1)}
    return out


# ---------------------------------------------------------------- C5 MTTM
def C5():
    rng = random.Random(SEED + 55)
    base = [ln(rng, 71, 0.7) for _ in range(156)]
    q3, agent = [], []
    for _ in range(158):
        u = rng.random()
        if u < 0.35:
            t = ln(rng, 9, 0.5); agent.append(t)
        elif u < 0.80:
            t = ln(rng, 38, 0.6); agent.append(t)
        else:
            t = ln(rng, 71, 0.7)
        q3.append(t)
    return {"base_median": round(statistics.median(base), 2), "q3_median": round(statistics.median(q3), 2),
            "ratio_ci": boot_ratio(base, q3, SEED + 56), "agent_median": round(statistics.median(agent), 2),
            "agent_n": len(agent), "q3_p90": round(sorted(q3)[int(0.9 * len(q3))], 1), "base_p90": round(sorted(base)[int(0.9 * len(base))], 1)}


# ---------------------------------------------------------------- D1 cost per investigation
def D1():
    rng = random.Random(SEED + 61)
    c = [rng.uniform(20, 40) if rng.random() < 0.01 else ln(rng, 0.9, 0.8) for _ in range(6000)]
    c = [min(x, 40.0) for x in c]
    s = sorted(c)
    tail = sum(x for x in c if x >= 20)
    return {"n": 6000, "median": round(statistics.median(c), 3), "p90": round(s[int(0.9 * 6000)], 2), "p99": round(s[int(0.99 * 6000)], 2),
            "p995": round(s[int(0.995 * 6000)], 2), "max": round(max(c), 2), "total": round(sum(c), 2), "tail_share": round(tail / sum(c), 4),
            "tail_n": sum(1 for x in c if x >= 20)}


# ---------------------------------------------------------------- D2 savings
CATS = [("rightsizing", 20, 30000, 0.85, 0.8, 1.0), ("scale-to-zero", 12, 35000, 0.9, 0.35, 1.0),
        ("commitments", 4, 150000, 1.0, 1.0, 0.85), ("storage tiering", 20, 14000, 0.7, 0.95, 1.0)]


def D2():
    rng = random.Random(SEED + 62)
    rows, by = [], {}
    for cat, n, amt, pi, pp, util in CATS:
        b = {"proposed": 0, "implemented": 0, "persisted": 0, "realised": 0.0, "n": n, "impl_n": 0, "pers_n": 0}
        for _ in range(n):
            imp = rng.random() < pi
            per = imp and rng.random() < pp
            b["proposed"] += amt
            if imp:
                b["implemented"] += amt; b["impl_n"] += 1
            if per:
                b["persisted"] += amt; b["pers_n"] += 1; b["realised"] += amt * util
        b["persisted_share"] = round(b["pers_n"] / b["impl_n"], 3) if b["impl_n"] else 0.0
        by[cat] = b
    tot = {k: sum(b[k] for b in by.values()) for k in ("proposed", "implemented", "persisted", "realised")}
    return {"by_category": by, "total": tot}


# ---------------------------------------------------------------- D3 alert precision
def D3():
    rng = random.Random(SEED + 63)
    act = auto = 0
    for _ in range(18000):
        if rng.random() < 0.44:
            act += 1
        elif rng.random() < 0.35:
            auto += 1
    return {"alerts": 18000, "actioned": act, "auto_resolved": auto, "precision": round(act / 18000, 4),
            "precision_without_auto": round(act / (18000 - auto), 4)}


# ---------------------------------------------------------------- D5 toil
def D5():
    rng = random.Random(SEED + 65)
    people = [rng.gauss(0, 6) for _ in range(24)]
    sheet, ticket = [], []
    for eff in people:
        for _ in range(13):
            t = 17 + eff + rng.gauss(0, 9)
            if rng.random() < (0.3 if t > 40 else 0.95):
                sheet.append(t)
            ticket.append(t + rng.gauss(0, 5))
    return {"ticket_mean": round(statistics.mean(ticket), 2), "survey_mean": round(statistics.mean(sheet), 2),
            "gap": round(statistics.mean(sheet) - statistics.mean(ticket), 3), "replies": len(sheet), "person_weeks": len(ticket)}


# ---------------------------------------------------------------- D4 board page
def artefacts(rep):
    """The year's artefact summary: Kestrel ledger numbers (worked scenario) and this lab's own results."""
    return {"kestrel_worked_scenario": {
                "mttd_minutes": {"baseline": 38, "q4": 14}, "mttm_minutes": {"baseline": 71, "q4": 34},
                "toil_percent": {"baseline": 34, "q4": 17}, "alert_precision_percent": {"baseline": 7, "q4": 44},
                "agent_caused_incidents": 1, "demotions": 2, "autonomous_actions": 3, "autonomous_executions": 1100,
                "cluster_admin_agent_identities": {"baseline": 4, "q4": 0}, "scoped_roles": 31,
                "savings_usd": {"proposed": 1900000, "realised": 1200000},
                "investigation_cost_usd": {"median": "0.90", "tail": 40}},
            "lab": {"C5_q3_mttm_median": rep["C5"]["q3_median"], "D2_realised_usd": round(rep["D2"]["total"]["realised"]),
                    "D3_precision": rep["D3"]["precision"], "D5_ticket_toil": rep["D5"]["ticket_mean"]}}


def board_page(a):
    k = a["kestrel_worked_scenario"]
    s = k["savings_usd"]
    return f"""# Kestrel Payments: SRE agent programme, year one (board page)

**Reliability.** Median time to detect fell from {k['mttd_minutes']['baseline']} to {k['mttd_minutes']['q4']} minutes and median time to mitigate from {k['mttm_minutes']['baseline']} to {k['mttm_minutes']['q4']}, both confirmed by engineers. Alert precision rose from {k['alert_precision_percent']['baseline']}% to {k['alert_precision_percent']['q4']}%. One incident was caused by an agent, in August, on the payments path; the action was demoted and the Bound corrected.

**Toil.** Toil fell from {k['toil_percent']['baseline']}% to {k['toil_percent']['q4']}% of SRE time, measured from tickets.

**Authority.** {k['autonomous_actions']} actions run autonomously within Bounds ({k['autonomous_executions']:,} executions); {k['demotions']} demotions this year. No agent identity holds cluster-admin ({k['cluster_admin_agent_identities']['baseline']} at the start); {k['scoped_roles']} scoped roles.

**Cost.** Savings proposed ${s['proposed']:,}; realised ${s['realised']:,}, measured on the bill. A median investigation costs ${k["investigation_cost_usd"]["median"]}; the spend contract caps one at ${k['investigation_cost_usd']['tail']}.

**Decisions requested.** (1) Approve the programme for year two at the current team size. (2) Approve the payments-path restart action returning to act within bounds only after it passes the shadow standard again. (3) Note that realised savings, not proposed, are the cost measure from now on.
"""


def numbers_in(s):
    return {n.rstrip(".,") for n in re.findall(r"\d[\d,\.]*", s or "")}


def D4(rep):
    a = artefacts(rep)
    page = board_page(a)
    m = json.dumps(a)
    allowed = numbers_in(m) | {n.replace(",", "") for n in numbers_in(m)}
    body = page.split("\n", 1)[1]
    nums = [n for n in numbers_in(body) if n not in allowed and n.replace(",", "") not in allowed and n not in ("1", "2", "3")]
    secs = [x for x in ("Reliability", "Toil", "Authority", "Cost", "Decisions requested") if f"**{x}.**" in page]
    return {"words": len(page.split()), "numbers_not_in_artefacts": sorted(nums), "sections": secs,
            "states_incident": "One incident was caused by an agent" in page, "page": page, "artefacts": a}
