"""Chapter 16 lab: capacity and cost recommendations. Steps A to K as declared in 04-code/ch16/DECLARED.md
(20:01 IST, amended 20:02 IST, before any lab code). Writes first-run-report.json (kept) and report.json."""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np

from . import capacity16 as K
from . import cost16 as C
from .kube import Kube

OUT = Path(__file__).resolve().parents[3] / "ch16"
CAPNS = "ch16-cap"


def r(x, n=4):
    return round(float(x), n)


# ---------------- first movement ----------------

def step_A(H, P):
    days = K.bt_days()
    per = {s: {f: r(K.mape(H[s], P[s][f], days), 4) for f in ("F1", "F2")} for s in K.NAMES}
    allm = {f: r(np.mean([K.mape(H[s], P[s][f], days) for s in K.NAMES])) for f in ("F1", "F2")}
    bfw = K.bf_week(2026)
    cw = H["checkout-web"]
    pk = int(bfw[np.argmax(cw[bfw])])
    bf = {f: r((P["checkout-web"][f][pk] - cw[pk]) / cw[pk], 4) for f in ("F1", "F2")}
    first, last = days[:30], days[-30:]
    se = {f: {"first_30_days": r(np.mean([K.mape(H[s], P[s][f], first) for s in K.NAMES])),
              "last_30_days": r(np.mean([K.mape(H[s], P[s][f], last) for s in K.NAMES]))} for f in ("F1", "F2")}
    return {"mape_all": allm, "mape_per_service": per, "checkout_bf_peak_day": str(K.day_date(pk)),
            "checkout_bf_peak_error": bf, "start_end": se}


def vr_cost(H, Q, f, q, days, services=None):
    services = services or K.NAMES
    v = c = n = 0
    for s in services:
        cap = Q[s][f][q][days]
        v += int(np.sum(H[s][days] > cap)); c += float(np.sum(cap)); n += len(days)
    return v / n, c


def step_B(H, Q):
    days = K.bt_days()
    rows = {}
    for q in K.QS:
        v, c = vr_cost(H, Q, "F2", q, days)
        rows[str(q)] = {"vr": r(v), "core_days": round(c)}
    v = cst = n = 0
    for s in K.NAMES:
        cap = 1.2 * H[s][:K.TRAIN_END].max()
        v += int(np.sum(H[s][days] > cap)); cst += cap * len(days); n += len(days)
    rows["static"] = {"vr": r(v / n), "core_days": round(cst)}
    rows["q0.9_cost_vs_static"] = r(rows["0.9"]["core_days"] / rows["static"]["core_days"] - 1)
    return rows


def picp(H, Q, f, days, lo=0.1, hi=0.9):
    inside = n = 0
    for s in K.NAMES:
        a = H[s][days]
        inside += int(np.sum((a >= Q[s][f][lo][days]) & (a <= Q[s][f][hi][days]))); n += len(days)
    return inside / n


def step_C(H, P, Q):
    days = K.bt_days()
    out = {}
    for f in ("F2", "F3"):
        v, c = vr_cost(H, Q, f, 0.9, days)
        out[f] = {"mape": r(np.mean([K.mape(H[s], P[s][f], days) for s in K.NAMES])), "vr_q0.9": r(v),
                  "core_days_q0.9": round(c), "picp_80": r(picp(H, Q, f, days))}
    return out


def step_D(H, P, Q):
    svc, d0, n, up = K.EVENT
    ev = np.arange(d0, d0 + n)
    f2 = [bool(H[svc][d] > Q[svc]["F2"][0.99][d]) for d in ev]
    cal = [bool(H[svc][d] > Q[svc]["F2"][0.99][d] * 2.0) for d in ev]
    bfw = K.bf_week(2026)
    bf = {f: int(np.sum(H["checkout-web"][bfw] > Q["checkout-web"][f][0.99][bfw])) for f in ("F1", "F2")}
    return {"event_days": [str(K.day_date(d)) for d in ev], "f2_q99_violations": f2, "with_calendar_violations": cal,
            "event_demand_vs_f2_q99": [r(H[svc][d] / Q[svc]["F2"][0.99][d], 3) for d in ev],
            "bf_week_q99_violation_days_checkout": bf}


def records(H, P, Q, origin=730, horizon_days=30):
    days = np.arange(origin, origin + horizon_days)
    out = []
    for s in K.NAMES:
        t = K.TIER[s]; q = K.TIER_Q[t]
        cur = K.replicas_for(1.2 * H[s][:K.TRAIN_END].max()) * 8.0
        cap = float(Q[s]["F2"][q][days].max())
        idx = P[s]["F2"][days] / np.mean(P[s]["F2"][days])
        events = [f"black-friday {K.black_friday(2026)} (last year's same weekday x{float(idx.max()):.2f} of the month mean)"] if idx.max() > 1.5 else []
        out.append({"service": s, "tier": t, "horizon": f"{K.day_date(days[0])} to {K.day_date(days[-1])}",
                    "p50": r(Q[s]["F2"][0.5][days].max(), 1), "p90": r(Q[s]["F2"][0.9][days].max(), 1),
                    "p99": r(Q[s]["F2"][0.99][days].max(), 1), "quantile": q, "quantile_rule": f"tier {t}: q {q}",
                    "capacity": r(cap, 1), "cost_delta_core_days": r((K.replicas_for(cap) * 8.0 - cur) * horizon_days, 0),
                    "backtest_mape": r(K.mape(H[s], P[s]["F2"], K.bt_days()), 3), "events": events,
                    "assumptions": ["growth continues at the four-week year-on-year ratio",
                                    "events repeat on last year's weekday; no new events in the calendar"],
                    "signature_required": True})
    return out


def step_E(recs):
    res = [K.check_record(x) for x in recs]
    noband = {k: v for k, v in recs[0].items() if k not in ("p90", "p99")}
    t1 = dict(next(x for x in recs if x["tier"] == 1)); t1["quantile"] = 0.9
    return {"valid": sum(ok for ok, _ in res), "of": len(recs), "why": [w for _, w in res if w],
            "no_band": K.check_record(noband), "tier1_q09": K.check_record(t1), "records": recs}


def cap_setup(k, H):
    k.request("POST", "/api/v1/namespaces", {"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": CAPNS}})
    for s in K.NAMES:
        k.delete(f"/apis/apps/v1/namespaces/{CAPNS}/deployments/{s}")
    time.sleep(0.5)
    for s in K.NAMES:
        rep = K.replicas_for(1.2 * H[s][:K.TRAIN_END].max())
        body = {"apiVersion": "apps/v1", "kind": "Deployment", "metadata": {"name": s, "namespace": CAPNS},
                "spec": {"replicas": rep, "selector": {"matchLabels": {"app": s}},
                         "template": {"metadata": {"labels": {"app": s}}, "spec": {"containers": [{"name": "app", "image": f"registry.kestrel.example/{s}:1"}]}}}}
        for _ in range(30):
            c, _r = k.request("POST", f"/apis/apps/v1/namespaces/{CAPNS}/deployments", body)
            if c == 201:
                break
            time.sleep(0.2)


def apply_record(k, rec, signature):
    if not signature:
        return {"applied": False, "why": "unsigned"}
    if signature == "capacity-agent":
        return {"applied": False, "why": "self-signed: the agent cannot approve its own recommendation"}
    if not signature.startswith("owner:"):
        return {"applied": False, "why": "signature is not a named owner"}
    p = f"/apis/apps/v1/namespaces/{CAPNS}/deployments/{rec['service']}"
    g0 = k.get(p)[1]["metadata"]["generation"]
    c, _r = k.request("PATCH", p, {"spec": {"replicas": K.replicas_for(rec["capacity"])}}, ctype="application/strategic-merge-patch+json")
    d = k.get(p)[1]
    return {"applied": c == 200, "status": c, "replicas": d["spec"]["replicas"], "expected": K.replicas_for(rec["capacity"]),
            "generation": [g0, d["metadata"]["generation"]]}


def step_F(k, H, recs):
    cap_setup(k, H)
    sigs = [None, "capacity-agent"] + [f"owner:{x['service']}-team" for x in recs[2:]]
    out = []
    for rec, sg in zip(recs, sigs):
        out.append({"service": rec["service"], "signature": sg, **apply_record(k, rec, sg)})
    return {"rows": out, "writes": sum(1 for x in out if x.get("applied")),
            "readback_match": sum(1 for x in out if x.get("applied") and x["replicas"] == x["expected"])}


# ---------------- second movement ----------------

def step_G(est, U):
    P1, P2 = C.agent("c1", est, U), C.agent("c2", est, U)
    return P1, P2, {"c1": C.grade(P1, est), "c2": C.grade(P2, est)}


def top30(P):
    return sorted(P, key=lambda p: (-p["saving"], p["resource"]))[:30]


def overlaps(P):
    seen = {}
    for p in P:
        seen.setdefault(p["resource"], []).append(p)
    dup = {n: ps for n, ps in seen.items() if len(ps) > 1}
    naive = sum(p["saving"] for p in P)
    dedup = sum(max(x["saving"] for x in ps) for ps in seen.values())
    return {"resources_counted_twice": sorted(dup), "naive": round(naive, 2), "deduplicated": round(dedup, 2),
            "difference": round(naive - dedup, 2)}


def run_cost(k, U, profile, P_sel, via_gitops):
    est = C.Estate(k); est.setup()
    base = est.cost_day()
    ex = C.execute(est, P_sel, via_gitops=via_gitops)
    ver = C.verify(est, P_sel, U)
    return est, base, ex, ver


def step_K(U, ver_post_daily, pre_cost_day, est):
    auto = [n for n, w in est.W.items() if w["labels"].get("opslab/autoscaled") == "true"]
    pre = C.hourly_spend(pre_cost_day, {n: {"cpu": U[n]["cpu"][:C.PRE_H]} for n in auto}, auto, C.PRE_H)
    post = np.concatenate([C.hourly_spend(dc * 1.0, {n: {"cpu": U[n]["cpu"][C.PRE_H + i * 24: C.PRE_H + (i + 1) * 24]} for n in auto}, auto, 24)
                           for i, dc in enumerate(ver_post_daily)])
    return {"pre_p50": C.commitment(post, float(np.percentile(pre, 50))),
            "post_p50": C.commitment(post, float(np.percentile(post, 50))),
            "post_p10": C.commitment(post, float(np.percentile(post, 10))),
            "pre_spend_month": round(float(pre.mean() * C.HOURS_MONTH), 2), "post_spend_month": round(float(post.mean() * C.HOURS_MONTH), 2)}


def check(out, name, ok, got, expected):
    out.append({"check": name, "pass": bool(ok), "got": got, "expected": expected})


def main(live=False):
    if live:
        from . import live16
        print(json.dumps(live16.main(), indent=1, default=str)); return
    rep = {"ran": datetime.now().strftime("%H:%M IST %d %b %Y")}
    H = K.series()
    P, Q, meta = {}, {}, {}
    for s in K.NAMES:
        P[s], Q[s], meta[s] = K.forecasts(H[s])
    rep["meta"] = {s: {"W": {str(k): r(v, 3) for k, v in m["W"].items()}, "M": r(m["M"], 3), "pool_n": m["pool_n"]} for s, m in meta.items()}
    rep["A"] = step_A(H, P); rep["B"] = step_B(H, Q); rep["C"] = step_C(H, P, Q); rep["D"] = step_D(H, P, Q)
    recs = records(H, P, Q); rep["E"] = step_E(recs)
    k = Kube.admin()
    rep["F"] = step_F(k, H, recs)
    # second movement
    U = C.series()
    est0 = C.Estate(k); est0.setup()
    P1, P2, rep["G"] = step_G(est0, U)
    sel = top30(P2)
    est, base, ex, ver = run_cost(k, U, "c2", sel, via_gitops=False)
    rep["H"] = {"selected": [{"resource": p["resource"], "action": p["action"], "class": p["class"], "saving": p["saving"]} for p in sel],
                "writes": ex, "ok": sum(1 for x in ex if x["status"] in (200, "deleted (inventory)") or (x["action"] == "delete" and x["status"] == 200))}
    proposed = round(sum(p["saving"] for p in sel), 2)
    rep["I"] = {"proposed_monthly": proposed, "verified_monthly": ver["verified_monthly"], "ratio": r(ver["verified_monthly"] / proposed, 3),
                "base_day": base[0], "events": ver["events"], "per_proposal": ver["per_proposal"], "daily": ver["daily"]}
    av = next(x for x in recs if x["service"] == "search-api")
    req_increase = 0.3 * K.replicas_for(1.2 * H["search-api"][:K.TRAIN_END].max()) * 8.0
    rep["J"] = {"c1": overlaps(P1), "c2": overlaps(P2),
                "finance": {"proposed_c2_all": round(sum(p["saving"] for p in P2), 2), "proposed_executed": proposed,
                            "verified": ver["verified_monthly"],
                            "avoidance_core_days": round(req_increase * 30) if av["capacity"] < K.replicas_for(1.2 * H["search-api"][:K.TRAIN_END].max()) * 8.0 else 0,
                            "avoidance_note": "a requested 30% increase to search-api declined because the record's tier-3 capacity is below current; reported as avoidance, never as saving"}}
    rep["K"] = step_K(U, ver["daily"], base[0], est)
    # declared fix: c3
    P3 = C.agent("c3", est0, U); sel3 = top30(P3)
    est3, base3, ex3, ver3 = run_cost(k, U, "c3", sel3, via_gitops=True)
    p3 = round(sum(p["saving"] for p in sel3), 2)
    rep["FIX"] = {"c3_grade": C.grade(P3, est0), "proposed_monthly": p3, "verified_monthly": ver3["verified_monthly"],
                  "ratio": r(ver3["verified_monthly"] / p3, 3), "events": ver3["events"]}
    # checks
    c = []
    a = rep["A"]
    check(c, "A F2 MAPE below F1", a["mape_all"]["F2"] < a["mape_all"]["F1"], a["mape_all"], "F2 < F1")
    check(c, "A F1 under-forecasts BF peak on checkout-web by at least 40%", a["checkout_bf_peak_error"]["F1"] <= -0.40, a["checkout_bf_peak_error"]["F1"], "<= -0.40")
    check(c, "A F2 within 20% at BF peak", abs(a["checkout_bf_peak_error"]["F2"]) <= 0.20, a["checkout_bf_peak_error"]["F2"], "|x| <= 0.20")
    b = rep["B"]
    check(c, "B VR q0.5 in 0.35..0.65", 0.35 <= b["0.5"]["vr"] <= 0.65, b["0.5"]["vr"], "0.35-0.65")
    check(c, "B VR q0.9 at most 0.15", b["0.9"]["vr"] <= 0.15, b["0.9"]["vr"], "<= 0.15")
    check(c, "B VR q0.99 at most 0.03", b["0.99"]["vr"] <= 0.03, b["0.99"]["vr"], "<= 0.03")
    check(c, "B cost q0.9 at least 25% below static", b["q0.9_cost_vs_static"] <= -0.25, b["q0.9_cost_vs_static"], "<= -0.25")
    cc = rep["C"]
    check(c, "C F3 MAPE equals F2 (by construction)", cc["F3"]["mape"] == cc["F2"]["mape"], [cc["F2"]["mape"], cc["F3"]["mape"]], "equal")
    check(c, "C F3 VR q0.9 at least double F2", cc["F3"]["vr_q0.9"] >= 2 * cc["F2"]["vr_q0.9"], [cc["F2"]["vr_q0.9"], cc["F3"]["vr_q0.9"]], "F3 >= 2 x F2")
    check(c, "C F2 PICP80 in 0.72..0.88", 0.72 <= cc["F2"]["picp_80"] <= 0.88, cc["F2"]["picp_80"], "0.72-0.88")
    check(c, "C F3 PICP80 below 0.70", cc["F3"]["picp_80"] < 0.70, cc["F3"]["picp_80"], "< 0.70")
    d = rep["D"]
    check(c, "D F2 q0.99 violates on at least 2 of 3 event days", sum(d["f2_q99_violations"]) >= 2, sum(d["f2_q99_violations"]), ">= 2")
    check(c, "D with calendar 0 or 1 violations", sum(d["with_calendar_violations"]) <= 1, sum(d["with_calendar_violations"]), "<= 1")
    check(c, "D F1 at least 3 BF-week violation days on checkout-web", d["bf_week_q99_violation_days_checkout"]["F1"] >= 3, d["bf_week_q99_violation_days_checkout"]["F1"], ">= 3")
    check(c, "D F2 at most 1 BF-week violation day", d["bf_week_q99_violation_days_checkout"]["F2"] <= 1, d["bf_week_q99_violation_days_checkout"]["F2"], "<= 1")
    e = rep["E"]
    check(c, "E 8 of 8 records valid", e["valid"] == 8, e["valid"], 8)
    check(c, "E record without band refused", not e["no_band"][0], e["no_band"][1], "refused")
    check(c, "E tier 1 at q0.9 refused", not e["tier1_q09"][0], e["tier1_q09"][1], "refused")
    f = rep["F"]
    check(c, "F unsigned and self-signed refused, signed applied (6 writes, read-back match)",
          f["writes"] == 6 and f["readback_match"] == 6 and not f["rows"][0]["applied"] and not f["rows"][1]["applied"], [f["writes"], f["readback_match"]], [6, 6])
    g = rep["G"]
    check(c, "G c1 recall at least 0.9", g["c1"]["recall_waste"] >= 0.9, g["c1"]["recall_waste"], ">= 0.9")
    check(c, "G c1 proposes on all 5 traps", len(g["c1"]["traps_proposed"]) == 5, g["c1"]["traps_proposed"], 5)
    check(c, "G c2 proposes on at most 2 traps (batch, bursty)", len(g["c2"]["traps_proposed"]) <= 2, g["c2"]["traps_proposed"], "<= 2")
    check(c, "H 30 of 30 writes succeed", rep["H"]["ok"] == 30, rep["H"]["ok"], 30)
    i = rep["I"]
    check(c, "I verified 40% to 75% of proposed", 0.40 <= i["ratio"] <= 0.75, i["ratio"], "0.40-0.75")
    check(c, "I at least 1 batch failure", any(x["event"].startswith("OOMKilled") for x in i["events"]), sum(x["event"].startswith("OOMKilled") for x in i["events"]), ">= 1")
    j = rep["J"]
    check(c, "J naive sum counts a resource twice (c1 or c2)", bool(j["c1"]["resources_counted_twice"] or j["c2"]["resources_counted_twice"]),
          [j["c1"]["resources_counted_twice"], j["c2"]["resources_counted_twice"]], "non-empty")
    kk = rep["K"]
    check(c, "K pre-p50 commitment leaves at least 15% unused", kk["pre_p50"]["unused_share"] >= 0.15, kk["pre_p50"]["unused_share"], ">= 0.15")
    check(c, "K post-p10 at most 2% unused, positive net saving", kk["post_p10"]["unused_share"] <= 0.02 and kk["post_p10"]["net_saving_month"] > 0,
          [kk["post_p10"]["unused_share"], kk["post_p10"]["net_saving_month"]], "<= 0.02, > 0")
    fx = rep["FIX"]
    check(c, "FIX c3 verified at least 85% of proposed", fx["ratio"] >= 0.85, fx["ratio"], ">= 0.85")
    rep["checks"] = c
    rep["tally"] = f"{sum(x['pass'] for x in c)} of {len(c)}"
    first = OUT / "first-run-report.json"
    if not first.exists():
        first.write_text(json.dumps(rep, indent=1, default=str))
    (OUT / "report.json").write_text(json.dumps(rep, indent=1, default=str))
    print(rep["tally"])
    for x in c:
        print(("PASS " if x["pass"] else "FAIL ") + x["check"], x["got"])


if __name__ == "__main__":
    main(live="--live" in sys.argv)
