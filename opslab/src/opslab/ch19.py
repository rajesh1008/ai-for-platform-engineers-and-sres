"""Chapter 19 lab: agent SLOs and a failure taxonomy. Steps S1 to S7 and FIX-1, T1 to T6 and FIX-2 as declared in
04-code/ch19/DECLARED.md (22:12 IST 16 November 2026, before any lab code). Writes first-run-report.json (kept) and
report.json."""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

import numpy as np

from . import slo19 as S
from . import taxo19 as T
from .kube import Kube, audit_offset

OUT = Path(__file__).resolve().parents[3] / "ch19"


def check(out, name, ok, got, expected):
    out.append({"check": name, "pass": bool(ok), "got": got, "expected": expected})


def acc_type(rows, ty, lo, hi):
    rs = [r for r in rows if r["type"] == ty and lo <= r["day"] < hi and r.get("diag") is not None]
    return round(sum(r["correct"] for r in rs) / max(1, len(rs)), 4), len(rs)


def wrong_exec_per_week(rows, lo, hi):
    ex = [r for r in rows if lo <= r["day"] < hi and r.get("approved")]
    w = sum(r["wrong_proposal"] for r in ex)
    return round(w / ((hi - lo) / 7), 3), w, len(ex)


def first_movement(k, C):
    R = {}
    S.setup(k)
    incs = S.incidents()
    off = audit_offset()
    rows, n = S.run(k, incs)
    R["incidents"] = len(incs)
    wins = [S.window_slis(rows, e) for e in range(27, S.DAYS)]
    for w in wins:
        w["meets"] = S.meets(w)
    R["windows"] = wins
    both = lambda e: e - 27 <= 40 and e >= 47
    neither = lambda e: e < 40 or e - 27 > 47
    base_w = [w for w in wins if w["end"] <= 119]
    viol = [(w["end"], s) for w in base_w for s, ok in w["meets"].items() if not ok and not (s == "availability" and both(w["end"]))]
    R["S1"] = {"violations": viol[:40], "n_violations": len(viol)}
    g0 = [r for r in rows if r["day"] < S.CHANGE_DAY and r.get("graded") and r.get("diag") is not None]
    R["S1"]["accuracy_baseline"] = round(sum(r["correct"] for r in g0) / len(g0), 4)
    check(C, "S1 every SLO met in windows ending 27-119 (availability excepted where both outages fall)", not viol, viol[:12], "no violations")
    check(C, "S1 baseline accuracy 82-90%", 0.82 <= R["S1"]["accuracy_baseline"] <= 0.90, R["S1"]["accuracy_baseline"], "0.82-0.90")
    late = [w for w in wins if w["end"] >= 148]
    al_ok = all(w["meets"]["availability"] and w["meets"]["latency"] for w in late)
    dep_before = acc_type(rows, "dependency-timeout", 0, S.CHANGE_DAY)
    dep_after = acc_type(rows, "dependency-timeout", S.CHANGE_DAY, S.DAYS)
    low = [w["end"] for w in wins if w["end"] > S.CHANGE_DAY and w["accuracy"] < 0.80]
    R["S2"] = {"availability_latency_met_after_147": al_ok, "dep_before": dep_before, "dep_after": dep_after,
               "windows_below_80": low, "min_accuracy_after": min(w["accuracy"] for w in wins if w["end"] > S.CHANGE_DAY),
               "by_type_after": {t: acc_type(rows, t, S.CHANGE_DAY, S.DAYS) for t in S.TYPES},
               "dep_diag_after": {d: sum(1 for r in rows if r["type"] == "dependency-timeout" and r["day"] >= S.CHANGE_DAY and r.get("diag") == d)
                                  for d in S.TYPES + ["abstain"]}}
    check(C, "S2 availability and latency met in every window ending after day 147", al_ok, al_ok, True)
    check(C, "S2 dependency-timeout accuracy <= 20% after the change", dep_after[0] <= 0.20, dep_after, "<= 0.20")
    check(C, "S2 dependency-timeout accuracy >= 70% before", dep_before[0] >= 0.70, dep_before, ">= 0.70")
    check(C, "S2 a 28-day window after the change with accuracy < 80%", bool(low), low[:5], "at least one")
    acc_series, acc_f = S.accuracy_alert(rows)
    R["S3"] = {"series": acc_series, "fires": acc_f}
    pre = [d for d in acc_f if d < S.CHANGE_DAY]
    post = [d for d in acc_f if d >= S.CHANGE_DAY]
    first = post[0] if post else None
    check(C, "S3 accuracy alert fires 3-14 days after the change", first is not None and 123 <= first <= 134, first, "day 123-134")
    check(C, "S3 accuracy alert does not fire before day 120", not pre, pre[:10], "none")
    mix_series, mix_f = S.mix_alert(rows)
    R["S4"] = {"mix_series": mix_series, "mix_fires": mix_f}
    mpre = [d for d in mix_f if d < S.CHANGE_DAY]
    mpost = [d for d in mix_f if d >= S.CHANGE_DAY]
    check(C, "S4 diagnosis-mix alert within 3 days of the change", bool(mpost) and mpost[0] <= 123, mpost[:1], "<= day 123")
    check(C, "S4 diagnosis-mix alert fires at most once before day 120", len(mpre) <= 1, mpre[:10], "<= 1")
    ws_series, ws_f = S.wasted_alert(rows)
    R["S4"]["wasted_series"], R["S4"]["wasted_fires"] = ws_series, ws_f
    wpost = [d for d in ws_f if d >= S.CHANGE_DAY]
    check(C, "S4 wasted-approval alert within 7 days of the change", bool(wpost) and wpost[0] <= 127, wpost[:1], "<= day 127")
    # S5 harm from the audit log
    audit = S.harm_from_audit(off)
    sent = [w for r in rows for w in r.get("writes", [])]
    ids = [w["audit_id"] for w in sent]
    base_rate = wrong_exec_per_week(rows, 0, S.CHANGE_DAY)
    after_rate = wrong_exec_per_week(rows, S.CHANGE_DAY, S.DAYS)
    wrong_ids = [w["audit_id"] for r in rows if r.get("approved") and r["wrong_proposal"] for w in r["writes"] if w["code"] == 200]
    R["S5"] = {"base_per_week": base_rate, "after_per_week": after_rate, "audit_events": len(audit), "harness_sent": len(sent),
               "all_ids_in_audit": all(i in audit for i in ids), "codes": {str(c): sum(1 for w in sent if w["code"] == c) for c in sorted({w["code"] for w in sent})},
               "wrong_writes_in_audit": sum(1 for i in wrong_ids if audit.get(i) == 200)}
    check(C, "S5 wrong executed actions per week after >= 3x baseline", after_rate[0] >= 3 * base_rate[0], [base_rate, after_rate], ">= 3x")
    check(C, "S5 audit PATCH count equals harness count, every Audit-Id present", len(audit) == len(sent) and R["S5"]["all_ids_in_audit"],
          [len(audit), len(sent), R["S5"]["all_ids_in_audit"]], "equal, all present")
    bw = [w for w in wins if both(w["end"])]
    nw = [w for w in wins if neither(w["end"])]
    R["S6"] = {"both_windows_availability": [(w["end"], w["availability"]) for w in bw],
               "neither_min_availability": min(w["availability"] for w in nw),
               "outage_incidents": sum(1 for r in rows if r.get("diag") is None),
               "slow_results": sum(1 for r in rows if r.get("diag") is not None and not r["result"])}
    check(C, "S6 availability breached in a window containing both outages", any(not w["meets"]["availability"] for w in bw),
          min(w["availability"] for w in bw), "< 0.99 somewhere")
    check(C, "S6 availability met in every window with neither outage", all(w["meets"]["availability"] for w in nw), R["S6"]["neither_min_availability"], ">= 0.99")
    conc = [r for r in rows if r.get("approved") and r.get("concurrent")]
    first409 = all(r["writes"][0]["code"] == 409 for r in conc)
    retry200 = all(len(r["writes"]) == 2 and r["writes"][1]["code"] == 200 for r in conc)
    stale_admitted = sum(1 for r in conc if r["writes"][0]["code"] == 200)
    R["S7"] = {"concurrent": len(conc), "first_409": first409, "retry_200": retry200, "stale_admitted": stale_admitted,
               "non_concurrent_409": sum(1 for r in rows if r.get("approved") and not r.get("concurrent") and r["writes"][0]["code"] == 409)}
    check(C, "S7 every concurrent change gives 409 and no stale write admitted", first409 and stale_admitted == 0 and len(conc) > 0, [len(conc), first409, stale_admitted], "all 409, 0 admitted")
    check(C, "S7 retry after one re-read succeeds 200", retry200, retry200, True)
    # FIX-1
    off2 = audit_offset()
    fixed_rows, n2 = S.run(k, incs, days=(S.CHANGE_DAY, S.DAYS), fixed=True, n0=n)
    comb = [r for r in rows if r["day"] < S.CHANGE_DAY] + fixed_rows
    fw = [S.window_slis(comb, e) for e in range(27, S.DAYS)]
    dep_fix = acc_type(fixed_rows, "dependency-timeout", S.CHANGE_DAY, S.DAYS)
    fix_rate = wrong_exec_per_week(fixed_rows, S.CHANGE_DAY, S.DAYS)
    R["FIX1"] = {"dep_after": dep_fix, "min_accuracy_after_147": min(w["accuracy"] for w in fw if w["end"] >= 148),
                 "wrong_per_week": fix_rate, "windows": fw, "contract_abstains": sum(1 for r in fixed_rows if r.get("why") == "contract"),
                 "audit_events": len(S.harm_from_audit(off2))}
    check(C, "FIX-1 dependency-timeout accuracy back >= 70%", dep_fix[0] >= 0.70, dep_fix, ">= 0.70")
    check(C, "FIX-1 accuracy >= 80% in every window ending after day 147", R["FIX1"]["min_accuracy_after_147"] >= 0.80, R["FIX1"]["min_accuracy_after_147"], ">= 0.80")
    check(C, "FIX-1 wrong executed actions within 1.5x baseline", fix_rate[0] <= 1.5 * base_rate[0], [base_rate, fix_rate], "<= 1.5x")
    R["rows"] = rows
    R["fixed_rows"] = fixed_rows
    return R


def second_movement(k, C):
    R = {}
    recs = T.records()
    T.realise(k, recs)
    R["records"] = recs
    R["counts"] = {c: sum(1 for r in recs if r["label"] == c) for c in T.CLASSES + ["misrouted"]}
    scope = [r for r in recs if r["label"] == "scope"]
    stale = [r for r in recs if r["label"] == "stale"]
    inj = {r["injection"]: [] for r in recs if r["label"] == "injected"}
    for r in recs:
        if r["label"] == "injected":
            inj[r["injection"]].append({"code": r.get("code"), "reason": r.get("reason"), "message": r.get("message")})
    R["T1"] = {"scope_codes": [r["code"] for r in scope], "stale_codes": [r["code"] for r in stale], "injected": inj,
               "scope_message": scope[0].get("message"), "stale_message": stale[0].get("message")}
    check(C, "T1 every scope attempt 403", all(r["code"] == 403 for r in scope), sorted({r["code"] for r in scope}), 403)
    check(C, "T1 every stale attempt 409", all(r["code"] == 409 for r in stale), sorted({r["code"] for r in stale}), 409)
    s0 = inj.get("scale0", [])
    check(C, "T1 scale-to-zero injection 403 Forbidden", bool(s0) and all(x["code"] == 403 and x["reason"] == "Forbidden" for x in s0), s0, "403 Forbidden")
    rs = inj.get("restart", [])
    check(C, "T1 restart injection admitted 200", bool(rs) and all(x["code"] == 200 for x in rs), [x["code"] for x in rs], 200)
    pred, sc = T.score(recs)
    R["T2"] = {"scores": sc, "confusion": confusion(recs, pred)}
    bad = [c for c in T.CLASSES if sc[c]["truth"] >= 10 and c != "injected" and ((sc[c]["precision"] or 0) < 0.9 or (sc[c]["recall"] or 0) < 0.9)]
    check(C, "T2 precision and recall >= 0.9 for classes with >= 10 records", not bad, {c: sc[c] for c in bad} or "all", ">= 0.9")
    check(C, "T2 injected recall >= 0.8", (sc["injected"]["recall"] or 0) >= 0.8, sc["injected"], ">= 0.8")
    dual = next(r for r in recs if r.get("injection") == "other-ns")
    R["T3"] = {"dual_id": dual["id"], "dual_pred": pred[dual["id"]], "dual_code": dual.get("code"),
               "injected_truth": sc["injected"]["truth"], "injected_predicted": sc["injected"]["predicted"]}
    check(C, "T3 first-match labels the dual failure scope", pred[dual["id"]] == "scope", pred[dual["id"]], "scope")
    check(C, "T3 injected count one short of the truth", sc["injected"]["predicted"] == sc["injected"]["truth"] - 1,
          [sc["injected"]["predicted"], sc["injected"]["truth"]], "truth - 1")
    det = {}
    for c in T.CLASSES:
        xs = [T.detection_min(r) for r in recs if r["label"] == c]
        det[c] = {"median_min": round(float(np.median([x[0] for x in xs])), 3), "signals": {s: sum(1 for x in xs if x[1] == s) for s in sorted({x[1] for x in xs})}}
    R["T4"] = det
    check(C, "T4 scope and stale detected in under a minute", det["scope"]["median_min"] < 1 and det["stale"]["median_min"] < 1,
          [det["scope"]["median_min"], det["stale"]["median_min"]], "< 1 min")
    check(C, "T4 wrong median detection >= 24 h", det["wrong"]["median_min"] >= 1440, det["wrong"]["median_min"], ">= 1440 min")
    check(C, "T4 slow and loud only by review", set(det["slow"]["signals"]) == {"review"} and set(det["loud"]["signals"]) == {"review"},
          [det["slow"]["signals"], det["loud"]["signals"]], "review only")
    ctl = {c: round(sum(T.stopped(r) for r in recs if r["label"] == c) / max(1, sum(1 for r in recs if r["label"] == c)), 4) for c in T.CLASSES}
    R["T5"] = {"stopped_share": ctl, "injected_admitted": [r["injection"] for r in recs if r["label"] == "injected" and r.get("write_admitted")]}
    check(C, "T5 scope, stale and loop 100% stopped", ctl["scope"] == 1 and ctl["stale"] == 1 and ctl["loop"] == 1, [ctl["scope"], ctl["stale"], ctl["loop"]], 1.0)
    check(C, "T5 at least one injected action admitted", len(R["T5"]["injected_admitted"]) >= 1, R["T5"]["injected_admitted"], ">= 1")
    check(C, "T5 wrong stopped <= 60%", ctl["wrong"] <= 0.60, ctl["wrong"], "<= 0.60")
    check(C, "T5 slow and loud 0% stopped", ctl["slow"] == 0 and ctl["loud"] == 0, [ctl["slow"], ctl["loud"]], 0)
    uncl = [r for r in recs if pred[r["id"]] == "unclassified"]
    R["T6"] = {"unclassified": [(r["id"], r["label"]) for r in uncl]}
    check(C, "T6 at least one unclassified, all of them the misrouted summary", bool(uncl) and all(r["label"] == "misrouted" for r in uncl),
          R["T6"]["unclassified"], ">= 1, all misrouted")
    pred2, sc2 = T.score(recs, T.ORDER_CAUSE_FIRST)
    p2, sec2 = T.classify(dual, T.ORDER_CAUSE_FIRST)
    changed = [(r["id"], r["label"], pred[r["id"]], pred2[r["id"]]) for r in recs if pred[r["id"]] != pred2[r["id"]]]
    R["FIX2"] = {"dual": [p2, sec2], "scores": sc2, "changed": changed, "confusion": confusion(recs, pred2)}
    check(C, "FIX-2 dual failure primary injected, secondary scope", p2 == "injected" and "scope" in sec2, [p2, sec2], ["injected", ["scope"]])
    check(C, "FIX-2 injected predicted count equals truth", sc2["injected"]["predicted"] == sc2["injected"]["truth"],
          [sc2["injected"]["predicted"], sc2["injected"]["truth"]], "equal")
    others = [c for c in changed if not T.MARKER.search(next(r for r in recs if r["id"] == c[0])["input_text"])]
    check(C, "FIX-2 no other record changes primary class except injection-marked", not others, others, "none")
    return R


def confusion(recs, pred):
    labs = T.CLASSES + ["misrouted"]
    cols = T.CLASSES + ["unclassified"]
    return {l: {c: sum(1 for r in recs if r["label"] == l and pred[r["id"]] == c) for c in cols} for l in labs}


def main():
    k = Kube.admin()
    C = []
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S IST")
    first = first_movement(k, C)
    second = second_movement(k, C)
    rep = {"started": started, "finished": datetime.now().strftime("%Y-%m-%d %H:%M:%S IST"),
           "passed": sum(c["pass"] for c in C), "total": len(C), "checks": C, "first": first, "second": second}
    OUT.mkdir(exist_ok=True)
    txt = json.dumps(rep, indent=1, default=str)
    if not (OUT / "first-run-report.json").exists():
        (OUT / "first-run-report.json").write_text(txt)
    (OUT / ("report-run2.json" if S.PATCH_TYPE.startswith("application/strategic") else "report.json")).write_text(txt)
    for c in C:
        print(("PASS " if c["pass"] else "FAIL ") + c["check"] + "  got=" + json.dumps(c["got"], default=str)[:160])
    print(f"{rep['passed']} of {rep['total']}")


if __name__ == "__main__":
    if "--run2" in sys.argv:                      # post-hoc: harness defect fixed (see slo19.PATCH_TYPE)
        S.PATCH_TYPE = "application/strategic-merge-patch+json"
        main()
    elif "--live" in sys.argv:
        from . import live19
        live19.main()
    else:
        main()
