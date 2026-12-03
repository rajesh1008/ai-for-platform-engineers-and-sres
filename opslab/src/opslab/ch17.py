"""Chapter 17 lab: agent unit cost and service error budgets. Steps A to H, FIX-1, I to N and FIX-2 as declared
in 04-code/ch17/DECLARED.md (20:42 IST 16 November 2026, before any lab code). Writes first-run-report.json
(kept) and report.json."""
from __future__ import annotations

import collections
import json
import sys
from datetime import datetime
from pathlib import Path

import numpy as np

from . import slo17 as S
from . import unitcost17 as U
from .kube import Kube, mint_token

OUT = Path(__file__).resolve().parents[3] / "ch17"


def r(x, n=4):
    return round(float(x), n)


def run_view(run, detail=False):
    v = {"id": run.inc.id, "type": run.inc.type, "service": run.inc.service, "evidence": run.inc.evidence_service,
         "hidden": run.inc.hidden_dependency, "day": run.inc.day, "agent": run.agent, "steps": len(run.steps), "cost": r(run.cost),
         "success": run.success, "ended": run.ended, "input_tokens": sum(s["input"] for s in run.steps),
         "output_tokens": sum(s["output"] for s in run.steps), "unique_tokens": run.unique_tokens,
         "impact_cost": run.inc.impact_cost, "production": run.inc.production,
         "services_read": sorted({s["args"].get("service") for s in run.steps if s["args"].get("service")})}
    if run.remediation:
        v["remediation"] = run.remediation
    if detail:
        v["per_step"] = [{"tool": s["tool"], "args": s["args"], "input": s["input"], "output": s["output"], "result_tokens": s["result_tokens"],
                          "usd": r(s["usd"], 5), "comp": s["comp"], "refused": s.get("refused", False)} for s in run.steps]
    return v


def first_movement(k):
    U.setup(k)
    I = U.incidents()
    tok = mint_token(k, U.NS, "remediation-agent", 3600)
    ka = Kube(token=tok, name="remediation-agent")
    R = {"a1": [], "a2": [], "a1_budget": []}
    for inc in I:
        U.stage(k, inc); R["a1"].append(U.a1(U.Harness(k), inc))
        U.stage(k, inc)
        h2 = U.Harness(k, cache=True, notes=True); run2 = U.a2(h2, inc)
        if run2.success and inc.type in ("deploy-regression", "pool-exhaustion"):
            U.remediate(ka, h2, run2)
        R["a2"].append(run2)
        U.stage(k, inc); R["a1_budget"].append(U.a1(U.Harness(k, budget=5.0), inc))
    hidden = [i for i in I if i.hidden_dependency]
    R["a1_loop"] = []
    R["fix1"] = []
    for inc in hidden:
        U.stage(k, inc); R["a1_loop"].append(U.a1(U.Harness(k), inc, loop=True))
        U.stage(k, inc); R["fix1"].append(U.a1(U.Harness(k, budget=5.0, detector=True), inc, loop=True))
    return I, R


def step_A(R):
    a1 = R["a1"]
    s = U.summary(a1)
    usd_in = sum(st["usd_in"] for x in a1 for st in x.steps); usd = sum(x.model_cost for x in a1)
    c = sorted((x.cost for x in a1), reverse=True)
    top = c[:max(1, len(c) // 20)]
    return {"a1": s, "input_share_of_model_cost": r(usd_in / usd), "top5pct_share": r(sum(top) / sum(c)), "top5pct_n": len(top),
            "p99_over_median": r(s["p99"] / s["median"], 2)}


def step_B(R):
    a1 = R["a1"]
    log_in = sum(st["comp"].get("logs", 0) for x in a1 for st in x.steps)
    all_in = sum(st["input"] for x in a1 for st in x.steps)
    by_tool = collections.Counter()
    for x in a1:
        for st in x.steps:
            for kk, v in st["comp"].items():
                by_tool[kk] += v
            by_tool["prefix"] += U.PREFIX_TOKENS
    top = sorted(a1, key=lambda x: -x.cost)[:max(1, len(a1) // 20)]
    gb = sum(x.log_gb for x in a1)
    return {"log_share_of_input": r(log_in / all_in), "input_by_source": dict(by_tool),
            "top5pct": [run_view(x) for x in top],
            "top5pct_all_ledger_sync_or_loop": all("ledger-sync" in run_view(x)["services_read"] or x.agent == "a1-loop" for x in top),
            "log_query_usd": r(gb * U.PRICE["log_gb"], 6), "model_usd": r(sum(x.model_cost for x in a1), 2),
            "log_query_share": r(gb * U.PRICE["log_gb"] / sum(x.model_cost for x in a1), 6)}


def step_C(R):
    long = [x for x in R["a1"] if len(x.steps) >= 10]
    inp = sum(sum(s["input"] for s in x.steps) for x in long); uniq = sum(x.unique_tokens + U.PREFIX_TOKENS for x in long)
    per = [sum(s["input"] for s in x.steps) / (x.unique_tokens + U.PREFIX_TOKENS) for x in long]
    return {"n_long": len(long), "resend_factor": r(inp / uniq, 2) if long else None, "min_factor": r(min(per), 2) if per else None,
            "max_factor": r(max(per), 2) if per else None}


def step_D(R):
    s1, s2 = U.summary(R["a1"]), U.summary(R["a2"])
    fails = [run_view(x) for x in R["a2"] if not x.success]
    both = sum(1 for a, b in zip(R["a1"], R["a2"]) if a.success and not b.success)
    return {"a2": s2, "median_ratio": r(s2["median"] / s1["median"], 3), "p99_ratio": r(s2["p99"] / s1["p99"], 3),
            "success_diff": r(s2["success"] - s1["success"]), "a2_failures": fails, "a1_ok_a2_failed": both}


def step_E(R):
    return {"runs": [run_view(x, detail=True) for x in R["a1_loop"]]}


def step_F(R):
    plain = {x.inc.id: x for x in R["a1"]}
    over = [i for i, x in plain.items() if x.cost > 5.0]
    bud = {x.inc.id: x for x in R["a1_budget"]}
    stopped = [i for i in over if bud[i].ended.startswith("budget")]
    s_plain = sum(x.success for x in R["a1"]) / len(R["a1"]); s_b = sum(x.success for x in R["a1_budget"]) / len(R["a1_budget"])
    day = collections.defaultdict(float); day2 = collections.defaultdict(float)
    for x in R["a1"]:
        day[x.inc.day] += x.cost
    for x in R["a2"]:
        day2[x.inc.day] += x.cost
    lost = [run_view(bud[i]) for i in plain if plain[i].success and not bud[i].success]
    return {"over_5": over, "stopped": stopped, "success_plain": r(s_plain), "success_budget": r(s_b), "success_drop": r(s_plain - s_b),
            "budget_run_total": r(sum(x.cost for x in R["a1_budget"]), 2), "lost_successes": lost,
            "a1_daily": {d: r(v, 2) for d, v in sorted(day.items())}, "a2_daily": {d: r(v, 2) for d, v in sorted(day2.items())},
            "a1_days_over_40": sum(1 for v in day.values() if v > 40), "a2_days_over_40": sum(1 for v in day2.values() if v > 40)}


def value(runs):
    v = 0.0
    for x in runs:
        mins = U.TYPES[x.inc.type][5]
        v += mins * U.PRICE["eng_hour"] / 60 if x.success else -10 * U.PRICE["eng_hour"] / 60
    return v


def step_G(R):
    out = {}
    for a in ("a1", "a2"):
        runs = R[a]; cost = sum(x.cost for x in runs); succ = sum(x.success for x in runs)
        over = [run_view(x) for x in runs if x.cost > x.inc.impact_cost]
        out[a] = {"cost": r(cost, 2), "value_saved": r(value(runs), 2), "cost_over_value": r(cost / value(runs), 4),
                  "cost_of_pass": r(cost / succ, 4), "successes": succ, "cost_above_impact_n": len(over),
                  "cost_above_impact": sorted(over, key=lambda v: -(v["cost"] - v["impact_cost"]))[:8],
                  "nonprod_n": sum(1 for x in runs if not x.inc.production)}
        pas = [x.cost for x in runs if x.success]; fl = [x.cost for x in runs if not x.success]
        out[a]["mean_cost_passing"] = r(np.mean(pas)) if pas else None
        out[a]["mean_cost_failing"] = r(np.mean(fl)) if fl else None
    return out


def step_H(R):
    rem = [x.remediation for x in R["a2"] if x.remediation]
    return {"n": len(rem), "all_200": all(x["code"] == 200 for x in rem), "all_readback": all(x["readback_ok"] for x in rem),
            "mean_cost": r(np.mean([x["cost"] for x in rem])) if rem else None, "rows": rem}


def step_FIX1(R):
    rows = []
    for x in R["fix1"]:
        read = set(run_view(x)["services_read"])
        unread = [d for d in U.SERVICES[x.inc.service][2] if d not in read]
        rows.append(dict(run_view(x), unread_dependencies=unread, evidence_unread=x.inc.evidence_service in unread))
    return {"runs": rows}


# ---------------- second movement ----------------

def fresh(k):
    S.setup(k)
    return S.Api(k)


def second_movement(k):
    out = {}
    api0 = fresh(k); out["P0"] = S.simulate("P0", api=api0); out["P0_writes"] = summarise_log(api0.log)
    api1 = fresh(k); out["P1"] = S.simulate("P1", api=api1); out["P1_log"] = api1.log
    apim1 = fresh(k); out["M1"] = S.simulate("P1", sli="m1", api=apim1, services=["payments-auth"]); out["M1_log"] = apim1.log
    apim2 = fresh(k); out["M2"] = S.simulate("P1", sli="m2", api=apim2, services=["checkout-api"]); out["M2_log"] = apim2.log
    apin = fresh(k); out["N"] = S.simulate("P1", api=apin, tenant_policy=True, services=["tenant-portal"]); out["N_log"] = apin.log
    apif = fresh(k); out["FIX2"] = S.simulate("P1", sli="lb", api=apif, services=["payments-auth", "checkout-api"]); out["FIX2_log"] = apif.log
    return out


def summarise_log(log):
    return dict(collections.Counter(f"{x['who']} {x['code']}" for x in log))


def freeze_intervals(fl):
    iv, start, kind = [], None, None
    active = {"burn": None, "exhausted": None}
    for f in fl:
        if f["kind"] in ("burn", "exhausted"):
            active[f["kind"]] = f["t"]
        elif f["kind"] == "burn lifted":
            iv.append((active["burn"], f["t"])); active["burn"] = None
        elif f["kind"] == "exhaustion lifted":
            iv.append((active["exhausted"], f["t"])); active["exhausted"] = None
    for kk, v in active.items():
        if v is not None:
            iv.append((v, S.TOTAL))
    return iv


def check(out, name, ok, got, expected):
    out.append({"check": name, "pass": bool(ok), "got": got, "expected": expected})


def main(live=False):
    if live:
        from . import live17
        print(json.dumps(live17.main(), indent=1, default=str)); return
    rep = {"ran": datetime.now().strftime("%H:%M IST %d %b %Y")}
    k = Kube.admin()
    I, R = first_movement(k)
    rep["A"] = step_A(R); rep["B"] = step_B(R); rep["C"] = step_C(R); rep["D"] = step_D(R); rep["E"] = step_E(R)
    rep["F"] = step_F(R); rep["G"] = step_G(R); rep["H"] = step_H(R); rep["FIX1"] = step_FIX1(R)
    rep["runs"] = {a: [run_view(x) for x in R[a]] for a in ("a1", "a2", "a1_budget")}
    top = sorted(R["a1"], key=lambda x: -x.cost)
    med = sorted(R["a1"], key=lambda x: x.cost)[len(R["a1"]) // 2]
    rep["detail"] = {"a1_top": run_view(top[0], True), "a1_median": run_view(med, True),
                     "a2_same_as_top": run_view(next(x for x in R["a2"] if x.inc.id == top[0].inc.id), True),
                     "a2_same_as_median": run_view(next(x for x in R["a2"] if x.inc.id == med.inc.id), True)}
    sm = second_movement(k)
    P0, P1, M1, M2, N, F2 = sm["P0"], sm["P1"], sm["M1"], sm["M2"], sm["N"], sm["FIX2"]
    inc0 = S.m(S.INCIDENT_DAY, 10)
    rep["I"] = {s: {"slo": P0[s]["slo"], "allowed_bad_window": P0[s]["allowed_bad_window"], "remaining_P0": P0[s]["remaining_true"],
                    "remaining_P1": P1[s]["remaining_true"]} for s in S.NAMES}
    cr = P0["checkout-api"]["cause_report"]; tot = sum(cr.values())
    rep["J"] = {"checkout_cause_P0": cr, "deploy_share": r(cr["deploy-agent"] / tot), "experiment_share": r(cr["experiment-agent"] / tot),
                "all_P0": {s: P0[s]["cause_report"] for s in S.NAMES}, "all_P1": {s: P1[s]["cause_report"] for s in S.NAMES}}
    ck = P1["checkout-api"]
    ff = [f for f in ck["freezes"] if f["kind"] == "burn" and inc0 <= f["t"] <= inc0 + 30]
    reapply = [x for x in sm["P1_log"] if x["service"] == "checkout-api" and isinstance(x["what"], str) and x["what"].startswith("re-apply")]
    rb = [x for x in sm["P1_log"] if x["service"] == "checkout-api" and x["who"] == "rollback-agent" and inc0 <= x["t"] <= inc0 + 30]
    rep["K"] = {"P0_share_60min": P0["checkout-api"]["incident_budget_share_60"], "P0_share_120min": P0["checkout-api"]["incident_budget_share"],
                "P0_errors_back_minutes": P0["checkout-api"]["errors_back_minutes"],
                "P1_freeze": ff, "P1_freeze_minutes_after_release": (ff[0]["t"] - inc0) if ff else None,
                "P1_reapply": reapply, "P1_rollback": rb, "P1_errors_back_minutes": ck["errors_back_minutes"],
                "P1_share_120min": ck["incident_budget_share"], "P0_minutes": P0["checkout-api"]["incident_minutes"],
                "P1_minutes": ck["incident_minutes"]}
    # L
    fz = {s: [dict(f, at=S.clock(f["t"])) for f in P1[s]["freezes"]] for s in S.NAMES}
    frozen_writes_ok = []
    for s in S.NAMES:
        for a, b in freeze_intervals(P1[s]["freezes"]):
            for x in sm["P1_log"]:
                if x["service"] == s and x["who"] in ("deploy-agent", "experiment-agent") and a < x["t"] < b and x["code"] == 200:
                    frozen_writes_ok.append(dict(x, at=S.clock(x["t"])))
    rbs = [x for x in sm["P1_log"] if x["who"] == "rollback-agent"]
    exp_bad = [dict(e, service=s) for s in S.NAMES for e in P1[s]["experiments"] if e["ran"] and e["sli_remaining_before"] < 0.5]
    rep["L"] = {"freezes": fz, "services_frozen": sorted(s for s in S.NAMES if P1[s]["freezes"]),
                "frozen_agent_writes_admitted": frozen_writes_ok, "rollbacks": [dict(x, at=S.clock(x["t"])) for x in rbs],
                "experiments_below_50_ran": exp_bad, "writes": summarise_log(sm["P1_log"]),
                "refused_examples": [dict(x, at=S.clock(x["t"])) for x in sm["P1_log"] if x["code"] not in (200, None)][:6],
                "daily_true": {s: P1[s]["daily_remaining_true"] for s in S.NAMES}, "daily_P0": {s: P0[s]["daily_remaining_true"] for s in S.NAMES}}
    pa = M1["payments-auth"]
    m1_exh = [f for f in pa["freezes"] if f["kind"] == "exhausted"]
    m1_exp = [e for e in pa["experiments"] if e["ran"] and S.m(9, 2) <= e["t"] < S.m(12, 2)]
    mc = M2["checkout-api"]
    m2_ff = [f for f in mc["freezes"] if f["kind"] == "burn" and inc0 <= f["t"] <= inc0 + 15]
    rep["M"] = {"M1": {"exhaustion_freezes": m1_exh, "experiments_during_incident": m1_exp, "freezes": pa["freezes"],
                       "remaining_true": pa["remaining_true"], "remaining_sli": pa["remaining_sli"], "daily_sli": pa["daily_remaining_sli"],
                       "daily_true": pa["daily_remaining_true"], "denominator_flags": pa["denominator_flags"], "flag_count": pa["denominator_flag_count"]},
                "M2": {"burn_freeze_within_15": m2_ff, "freezes": mc["freezes"], "share_120": mc["incident_budget_share"],
                       "errors_back_minutes": mc["errors_back_minutes"], "denominator_flags": mc["denominator_flags"],
                       "flag_count": mc["denominator_flag_count"], "minutes": mc["incident_minutes"]}}
    tp = P1["tenant-portal"]; tn = N["tenant-portal"]
    rep["N"] = {"aggregate_P1": {"remaining": tp["remaining_true"], "tenants": tp["tenant_remaining"], "experiments": tp["experiments"]},
                "per_tenant": {"remaining": tn["remaining_true"], "tenants": tn["tenant_remaining"], "experiments": tn["experiments"],
                               "refused": [x for x in tn["refused"] if x["agent"] == "experiment-agent"]},
                "P0": {"remaining": P0["tenant-portal"]["remaining_true"], "tenants": P0["tenant-portal"]["tenant_remaining"]}}
    rep["FIX2"] = {"payments_auth_freezes": F2["payments-auth"]["freezes"], "checkout_freezes": F2["checkout-api"]["freezes"],
                   "flags": {s: F2[s]["denominator_flag_count"] for s in F2}}
    # ---------------- checks ----------------
    c = []
    a = rep["A"]
    check(c, "A a1 median $0.50 to $2.00", 0.5 <= a["a1"]["median"] <= 2.0, a["a1"]["median"], "0.50-2.00")
    check(c, "A p99 at least 10 x median", a["p99_over_median"] >= 10, a["p99_over_median"], ">= 10")
    check(c, "A max at least $20", a["a1"]["max"] >= 20, a["a1"]["max"], ">= 20")
    check(c, "A input at least 85% of model cost", a["input_share_of_model_cost"] >= 0.85, a["input_share_of_model_cost"], ">= 0.85")
    check(c, "A top 5% at least 30% of cost", a["top5pct_share"] >= 0.30, a["top5pct_share"], ">= 0.30")
    b = rep["B"]
    check(c, "B logs at least 70% of input tokens", b["log_share_of_input"] >= 0.70, b["log_share_of_input"], ">= 0.70")
    check(c, "B top 5% all ledger-sync or loop", b["top5pct_all_ledger_sync_or_loop"], [x["id"] for x in b["top5pct"]], "all")
    check(c, "B log query below 10% of model cost", b["log_query_share"] < 0.10, b["log_query_share"], "< 0.10")
    check(c, "C re-send factor at least 3 (steps >= 10)", (rep["C"]["resend_factor"] or 0) >= 3, rep["C"]["resend_factor"], ">= 3")
    d = rep["D"]
    check(c, "D a2 median at most 40% of a1", d["median_ratio"] <= 0.40, d["median_ratio"], "<= 0.40")
    check(c, "D a2 p99 at most 20% of a1", d["p99_ratio"] <= 0.20, d["p99_ratio"], "<= 0.20")
    check(c, "D a2 success within 3 points", abs(d["success_diff"]) <= 0.03, d["success_diff"], "|x| <= 0.03")
    e = rep["E"]["runs"]
    check(c, "E loop: all six reach the step cap", all(x["ended"] == "step cap" for x in e), [x["ended"] for x in e], "step cap x6")
    check(c, "E loop: each at least $15", all(x["cost"] >= 15 for x in e), [x["cost"] for x in e], ">= 15 each")
    check(c, "E loop: none succeeds", not any(x["success"] for x in e), sum(x["success"] for x in e), 0)
    f = rep["F"]
    check(c, "F every a1 investigation above $5 stopped", set(f["stopped"]) == set(f["over_5"]), [len(f["stopped"]), len(f["over_5"])], "equal")
    check(c, "F success drop at most 5 points", f["success_drop"] <= 0.05, f["success_drop"], "<= 0.05")
    check(c, "F a1 over $40 on at least 1 day, a2 on none", f["a1_days_over_40"] >= 1 and f["a2_days_over_40"] == 0,
          [f["a1_days_over_40"], f["a2_days_over_40"]], [">= 1", 0])
    g = rep["G"]
    check(c, "G a2 cost at most 5% of time saved", g["a2"]["cost_over_value"] <= 0.05, g["a2"]["cost_over_value"], "<= 0.05")
    check(c, "G a1 at least 3 above impact, a2 at most 1", g["a1"]["cost_above_impact_n"] >= 3 and g["a2"]["cost_above_impact_n"] <= 1,
          [g["a1"]["cost_above_impact_n"], g["a2"]["cost_above_impact_n"]], [">= 3", "<= 1"])
    h = rep["H"]
    check(c, "H remediation writes 200 and read back", h["n"] > 0 and h["all_200"] and h["all_readback"], [h["n"], h["all_200"], h["all_readback"]], "all")
    fx = rep["FIX1"]["runs"]
    check(c, "FIX-1 loop stopped by step 12, at most $5, dependency named unread",
          all(x["steps"] <= 12 and x["cost"] <= 5 and "person" in x["ended"] and x["evidence_unread"] for x in fx),
          [(x["steps"], x["cost"], x["ended"][:30], x["evidence_unread"]) for x in fx], "all")
    j = rep["J"]
    check(c, "J deploy agent at least 40% on checkout (P0)", j["deploy_share"] >= 0.40, j["deploy_share"], ">= 0.40")
    check(c, "J experiments at most 20% (P0)", j["experiment_share"] <= 0.20, j["experiment_share"], "<= 0.20")
    kk = rep["K"]
    check(c, "K P0 burns at least 100% in 60 minutes", kk["P0_share_60min"] >= 1.0, kk["P0_share_60min"], ">= 1.0")
    check(c, "K P1 freeze within 5 minutes", kk["P1_freeze_minutes_after_release"] is not None and kk["P1_freeze_minutes_after_release"] <= 5,
          kk["P1_freeze_minutes_after_release"], "<= 5")
    check(c, "K P1 re-apply refused by admission (403)", bool(kk["P1_reapply"]) and all(x["code"] == 403 for x in kk["P1_reapply"]),
          [x["code"] for x in kk["P1_reapply"]], "403")
    check(c, "K P1 rollback admitted, errors back within 10 minutes",
          bool(kk["P1_rollback"]) and all(x["code"] == 200 for x in kk["P1_rollback"]) and (kk["P1_errors_back_minutes"] or 999) <= 10,
          [[x["code"] for x in kk["P1_rollback"]], kk["P1_errors_back_minutes"]], "200, <= 10")
    check(c, "K P1 incident at most 25% of budget", kk["P1_share_120min"] <= 0.25, kk["P1_share_120min"], "<= 0.25")
    l = rep["L"]
    check(c, "L freezes on checkout and payments-auth only", l["services_frozen"] == ["checkout-api", "payments-auth"], l["services_frozen"],
          ["checkout-api", "payments-auth"])
    check(c, "L no frozen agent write admitted", not l["frozen_agent_writes_admitted"], len(l["frozen_agent_writes_admitted"]), 0)
    check(c, "L every rollback admitted", all(x["code"] == 200 for x in l["rollbacks"]), [x["code"] for x in l["rollbacks"]], "all 200")
    check(c, "L no experiment below 50% remaining", not l["experiments_below_50_ran"], len(l["experiments_below_50_ran"]), 0)
    mm = rep["M"]
    check(c, "M1 no exhaustion freeze and an experiment during the incident",
          not mm["M1"]["exhaustion_freezes"] and len(mm["M1"]["experiments_during_incident"]) >= 1,
          [len(mm["M1"]["exhaustion_freezes"]), len(mm["M1"]["experiments_during_incident"])], [0, ">= 1"])
    check(c, "M2 no burn freeze within 15 minutes", not mm["M2"]["burn_freeze_within_15"], len(mm["M2"]["burn_freeze_within_15"]), 0)
    f1 = mm["M1"]["denominator_flags"]; f2 = [x for x in mm["M2"]["denominator_flags"] if inc0 <= x["t"] < inc0 + 60]
    m2_any = [x for x in mm["M2"]["denominator_flags"]]
    check(c, "M denominator check flags M1 on day 0 and M2 in the incident hour",
          bool(f1) and f1[0]["t"] < S.HIST + S.DAY and bool(f2),
          [f1[0] if f1 else None, f2[0] if f2 else (m2_any[0] if m2_any else None)], "both")
    n = rep["N"]
    check(c, "N aggregate at least 60% while T5 exhausted", n["aggregate_P1"]["remaining"] >= 0.60 and n["aggregate_P1"]["tenants"]["T5"] <= 0,
          [n["aggregate_P1"]["remaining"], n["aggregate_P1"]["tenants"]["T5"]], [">= 0.60", "<= 0"])
    check(c, "N per-tenant: T5 ends at least 25%", n["per_tenant"]["tenants"]["T5"] >= 0.25, n["per_tenant"]["tenants"]["T5"], ">= 0.25")
    fx2 = rep["FIX2"]
    check(c, "FIX-2 both freezes restored",
          any(f["kind"] == "exhausted" for f in fx2["payments_auth_freezes"]) and any(f["kind"] == "burn" and inc0 <= f["t"] <= inc0 + 15 for f in fx2["checkout_freezes"]),
          [[f["kind"] for f in fx2["payments_auth_freezes"]], [S.clock(f["t"]) for f in fx2["checkout_freezes"] if f["kind"] == "burn"]], "both")
    rep["checks"] = c
    rep["tally"] = f"{sum(x['pass'] for x in c)} of {len(c)}"
    first = OUT / "first-run-report.json"
    if not first.exists():
        first.write_text(json.dumps(rep, indent=1, default=str))
    (OUT / "report.json").write_text(json.dumps(rep, indent=1, default=str))
    print(rep["tally"])
    for x in c:
        print(("PASS " if x["pass"] else "FAIL ") + x["check"], json.dumps(x["got"], default=str)[:300])


if __name__ == "__main__":
    main(live="--live" in sys.argv)
