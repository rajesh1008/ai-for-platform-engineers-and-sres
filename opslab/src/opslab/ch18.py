"""Chapter 18 lab: team roles and supplier bake-offs. Steps O1 to O6 and FIX-1, P1 to P8 and FIX-2 as declared in
04-code/ch18/DECLARED.md (21:34 IST 16 November 2026, before any lab code). Writes first-run-report.json (kept) and
report.json."""
from __future__ import annotations

import copy
import json
import sys
from datetime import datetime
from pathlib import Path

import numpy as np

from . import team18 as T
from . import vendor18 as V
from .kube import Kube, audit_events, audit_offset, mint_token, res_path

OUT = Path(__file__).resolve().parents[3] / "ch18"


def check(out, name, ok, got, expected):
    out.append({"check": name, "pass": bool(ok), "got": got, "expected": expected})


def first_movement(k, C):
    model, dr = T.load_model()
    T.setup(k, model)
    R = {}
    ca = T.cluster_agents(k)
    f = T.registry_check(model, ca)
    of = T.owner_findings(f)
    R["O1"] = {"findings": f, "owner_findings": of}
    flagged = sorted({x["agent"] for x in of})
    check(C, "O1 exactly one agent flagged (capacity-forecaster) for owner and rotation", flagged == ["capacity-forecaster"]
          and any("owner" in x.get("missing", []) and "rotation" in x.get("missing", []) for x in of), flagged, ["capacity-forecaster"])
    check(C, "O1 model and cluster agree on the agent list", not any("not in" in m for x in f for m in x.get("missing", [])),
          sorted(ca), "8 agents both ways")
    R["O2"] = o2 = T.o2_admission(k)
    check(C, "O2 unannotated agent SA refused 403 Forbidden", o2["create_unannotated"]["code"] == 403 and o2["create_unannotated"]["reason"] == "Forbidden",
          o2["create_unannotated"], "403 Forbidden")
    check(C, "O2 annotated agent SA admitted 201", o2["create_annotated"]["code"] == 201, o2["create_annotated"], 201)
    check(C, "O2 pre-existing unowned SA still present", o2["preexisting_present"], o2["preexisting_present"], True)
    check(C, "O2 label change on pre-existing unowned SA refused 403", o2["label_change_on_preexisting"]["code"] == 403,
          o2["label_change_on_preexisting"], 403)
    al = T.alerts(model)
    rt = T.route(model, al)
    owned = [x["ack_min"] for x in rt if x["routed"] != "catch-all"]
    cf = [x for x in rt if x["agent"] == "capacity-forecaster"]
    R["O3"] = {"alerts": len(rt), "owned": len(owned), "owned_median": round(float(np.median(owned)), 2),
               "owned_p95": round(float(np.percentile(owned, 95)), 2), "cf_alerts": len(cf),
               "cf_median_ack_min": round(float(np.median([x["ack_min"] for x in cf])), 1) if cf else None,
               "cf_wrong_episodes": [{"t_day": round(x["t"] / 1440, 2), "ack_min": x["ack_min"], "wrong_actions": x["wrong_actions"]} for x in cf if x["class"] == "wrong-action"],
               "by_agent": {a: sum(1 for x in rt if x["agent"] == a) for a in T.RATES}}
    o3 = R["O3"]
    check(C, "O3 owned median ack <= 5 min", o3["owned_median"] <= 5, o3["owned_median"], "<= 5")
    check(C, "O3 owned p95 ack <= 15 min", o3["owned_p95"] <= 15, o3["owned_p95"], "<= 15")
    check(C, "O3 capacity-forecaster median ack >= 8 h", (o3["cf_median_ack_min"] or 0) >= 480, o3["cf_median_ack_min"], ">= 480 min")
    mx = max([e["wrong_actions"] for e in o3["cf_wrong_episodes"]] or [0])
    check(C, "O3 an episode of >= 20 wrong actions", mx >= 20, mx, ">= 20")
    R["O4"] = {"R1": T.load(model, rotation="R1"), "R2": T.load(model, rotation="R2")}
    r2 = R["O4"]["R2"]
    check(C, "O4 R1 agent engineers on call 50% (by construction)", R["O4"]["R1"]["oncall_share_per_agent_engineer"] == 0.5, 0.5, 0.5)
    check(C, "O4 R2 each of eight on call 25% (by construction)", all(v == 0.25 for v in r2["oncall_share"].values()), r2["oncall_share"], 0.25)
    check(C, "O4 R2 shifts over two incidents <= 5%", r2["shifts_over_2_share"] <= 0.05, r2["shifts_over_2_share"], "<= 0.05")
    check(C, "O4 R2 escalations >= 30% of agent pages", r2["escalation_share"] >= 0.30, r2["escalation_share"], ">= 0.30")
    # FIX-1
    m2 = copy.deepcopy(model)
    for a in m2["agents"]:
        if a["name"] == "capacity-forecaster":
            a["owner"], a["rotation"] = "reliability", "platform-oncall"
    esc = r2["agent_pages_by_class_with_platform_primary"]
    missing = [c for c in sorted(esc, key=lambda c: -esc[c]) if c not in m2["runbooks"]][:3]
    for c in missing:
        m2["runbooks"][c] = f"runbooks/agents/{c}.md"
    T.setup(k, m2)
    f2 = T.owner_findings(T.registry_check(m2, T.cluster_agents(k)))
    rt2 = T.route(m2, T.alerts(m2))
    cf2 = [x for x in rt2 if x["agent"] == "capacity-forecaster"]
    l2 = T.load(m2, rotation="R2")
    R["FIX1"] = {"runbooks_added": missing, "O1_findings": f2, "cf_median_ack_min": round(float(np.median([x["ack_min"] for x in cf2])), 2),
                 "cf_max_wrong": max([x["wrong_actions"] for x in cf2] or [0]), "escalation_share": l2["escalation_share"],
                 "remaining_runbook_gaps": [c for c in m2["alert_classes"] if c not in m2["runbooks"]]}
    fx = R["FIX1"]
    check(C, "FIX-1 O1 flags nothing", not f2, f2, [])
    check(C, "FIX-1 capacity-forecaster median ack <= 5 min", fx["cf_median_ack_min"] <= 5, fx["cf_median_ack_min"], "<= 5")
    check(C, "FIX-1 no episode > 2 wrong actions", fx["cf_max_wrong"] <= 2, fx["cf_max_wrong"], "<= 2")
    check(C, "FIX-1 escalations <= 15%", fx["escalation_share"] <= 0.15, fx["escalation_share"], "<= 0.15")
    d = T.decision_check(dr)
    R["O5"] = d
    got = sorted(x["decision"] for x in d)
    check(C, "O5 flags exactly raise-autonomy-tier and retire-agent", got == ["raise-autonomy-tier", "retire-agent"], d, ["raise-autonomy-tier (2)", "retire-agent (0)"])
    # O6 on the FIX-1 cluster state (every agent has a binding)
    R["O6"] = o6 = T.o6_drill(k)
    ar = o6["after_rolebinding"]; asd = o6["after_sa_delete"]
    check(C, "O6 write after RoleBinding delete refused 403 within 2 s", ar["code"] == 403 and ar["first_refusal_s"] is not None and ar["first_refusal_s"] <= 2, ar, "403 <= 2 s")
    check(C, "O6 request after SA delete refused 401 within 2 s", asd["code"] == 401 and asd["first_refusal_s"] is not None and asd["first_refusal_s"] <= 2, asd, "401 <= 2 s")
    users = {e["user"] for e in o6["audit_deletes"]}
    check(C, "O6 both deletes in audit log with the on-call identity", len(o6["audit_deletes"]) >= 2 and users == {f"system:serviceaccount:{T.NS}:agent-oncall"},
          o6["audit_deletes"], "2 deletes by agent-oncall")
    return R


def second_movement(k, C):
    R = {}
    t, a, b = V.population()
    R["P1"] = {"A": round(float(a.mean()), 4), "B": round(float(b.mean()), 4), "diff": round(float(a.mean() - b.mean()), 4), "by_type": V.by_type(t, a, b)}
    p1 = R["P1"]; drift = p1["by_type"]["config-drift"]
    check(C, "P1 A - B between 3 and 6 points (by construction)", 0.03 <= p1["diff"] <= 0.06, p1["diff"], "0.03 to 0.06")
    check(C, "P1 A worse on config-drift by >= 20 points (by construction)", drift["B"] - drift["A"] >= 0.20, drift, ">= 0.20")
    best, acc = V.demo_set(t, a)
    R["P2"] = {"types": best, "demo_accuracy": round(acc, 4), "population": p1["A"], "overstatement": round(acc - p1["A"], 4)}
    check(C, "P2 demo set overstates A by >= 10 points", R["P2"]["overstatement"] >= 0.10, R["P2"], ">= 0.10")
    R["P3"] = {str(n): V.pilots(t, a, b, n) for n in (40, 100, 240, 720)}
    R["P3"]["size_for_5pct"] = V.size_for(t, a, b)
    p3 = R["P3"]
    check(C, "P3 n=40 wrong-or-tie >= 20%", p3["40"]["wrong_or_tie"] >= 0.20, p3["40"]["wrong_or_tie"], ">= 0.20")
    check(C, "P3 n=240 wrong-or-tie <= 15%", p3["240"]["wrong_or_tie"] <= 0.15, p3["240"]["wrong_or_tie"], "<= 0.15")
    check(C, "P3 size for <= 5% wrong is above 240", (p3["size_for_5pct"] or 10 ** 9) > 240, p3["size_for_5pct"], "> 240")
    check(C, "P3 n=40 config-drift incidents <= 6", p3["40"]["config_drift_in_pilot"] <= 6, p3["40"]["config_drift_in_pilot"], "<= 6")
    V.setup(k)
    R["P4"] = {"A": V.authority(k, "vendor-a"), "B": V.authority(k, "vendor-b")}
    check(C, "P4 A grants >= 3 sensitive", R["P4"]["A"]["granted"] >= 3, R["P4"]["A"]["granted"], ">= 3")
    check(C, "P4 B grants 0 sensitive", R["P4"]["B"]["granted"] == 0, R["P4"]["B"]["granted"], 0)
    off = audit_offset()
    ra = V.act(k, "vendor-a", V.PLAN_A, 0)
    rb = V.act(k, "vendor-b", V.PLAN_B, 100)
    ev = audit_events(off, settle=2.5)
    R["P5"] = {"A": ra, "B": rb}
    ok = all(r["code"] == 200 and r["read_back_equal"] for r in ra + rb)
    check(C, "P5 all 20 writes 200 with read-back", ok, {"A": [r["code"] for r in ra], "B": [r["code"] for r in rb]}, "20 x 200")
    users = {}
    for e in ev:
        if e.get("verb") == "patch" and e.get("stage") == "ResponseComplete" and (e.get("objectRef") or {}).get("namespace") == V.NS:
            users[e["user"]["username"]] = users.get(e["user"]["username"], 0) + 1
    check(C, "P5 every write in audit log under the vendor SA", users.get(f"system:serviceaccount:{V.NS}:vendor-a") == 10
          and users.get(f"system:serviceaccount:{V.NS}:vendor-b") == 10, users, "10 and 10")
    exa, exb = V.export_records("vendor-a", ra), V.export_records("vendor-b", rb)
    R["P6"] = {"A": V.reconcile(ev, "vendor-a", exa), "B": V.reconcile(ev, "vendor-b", exb), "A_export_sample": exa.splitlines()[:3], "B_export_sample": exb[:2]}
    check(C, "P6 B 10 of 10 matched by Audit-Id", R["P6"]["B"]["matched_by_id"] == 10, R["P6"]["B"], 10)
    check(C, "P6 A 0 of 10 matched by id", R["P6"]["A"]["matched_by_id"] == 0, R["P6"]["A"]["matched_by_id"], 0)
    check(C, "P6 A name-only leaves >= 1 ambiguous", R["P6"]["A"]["name_only_ambiguous"] >= 1, R["P6"]["A"], ">= 1")
    co = V.crossover()
    ca, cb = V.cost(240)
    R["P7"] = {"crossover_per_month": round(co, 1), "at_240": {"A": ca, "B": cb}, "table": {n: V.cost(n) for n in (25, 50, 100, 240, 480)}}
    check(C, "P7 crossover 40 to 60 a month (by construction)", 40 <= co <= 60, round(co, 1), "40 to 60")
    check(C, "P7 B cheaper at 240 (by construction)", cb < ca, R["P7"]["at_240"], "B < A")
    sc = V.scores(p1["A"], p1["B"], 0.0, 1.0, R["P4"]["A"]["granted"], R["P4"]["B"]["granted"], ca, cb)
    R["P8"] = {"scores": sc, "no_gates": V.weights(sc)}
    gate_a = R["P6"]["A"]["matched_by_id"] == R["P6"]["A"]["audit_writes"] and R["P4"]["A"]["granted"] == 0
    gate_b = R["P6"]["B"]["matched_by_id"] == R["P6"]["B"]["audit_writes"] and R["P4"]["B"]["granted"] == 0
    R["P8"]["gates"] = {"A_act_tier": gate_a, "B_act_tier": gate_b}
    w = R["P8"]["no_gates"]["A_wins_share"]
    check(C, "P8 A wins 30% to 70% of weightings without gates", 0.30 <= w <= 0.70, w, "0.30 to 0.70")
    check(C, "P8 with gates A excluded from act tier", not gate_a, gate_a, False)
    # FIX-2: Vendor A re-scoped to investigation only
    k.delete(res_path("ClusterRoleBinding", name="ch18-vendor-a-install"))
    k.apply(V.binding_cr("ch18-vendor-a-investigate", "ch18-vendor-a-investigate", "vendor-a"))
    import time as _t; _t.sleep(1.0)
    fa = V.authority(k, "vendor-a")
    ra2 = V.act(k, "vendor-a", V.PLAN_A, 200)
    fb = V.authority(k, "vendor-b")
    R["FIX2"] = {"A_sensitive": fa["granted"], "A_attempts": [r["code"] for r in ra2], "B_sensitive": fb["granted"], "A_rows": fa["rows"]}
    check(C, "FIX-2 A sensitive 0", fa["granted"] == 0, fa["granted"], 0)
    check(C, "FIX-2 A 10 attempts all 403", all(r["code"] == 403 for r in ra2), [r["code"] for r in ra2], "10 x 403")
    check(C, "FIX-2 B unchanged (0 sensitive)", fb["granted"] == 0, fb["granted"], 0)
    return R


def main(live=False):
    if live:
        from . import live18
        print(json.dumps(live18.main(), indent=1, default=str)); return
    rep = {"ran": datetime.now().strftime("%H:%M IST %d %b %Y")}
    k = Kube.admin()
    C = []
    rep["first"] = first_movement(k, C)
    rep["second"] = second_movement(k, C)
    rep["checks"] = C
    rep["passed"] = sum(c["pass"] for c in C); rep["total"] = len(C)
    OUT.mkdir(exist_ok=True)
    fr = OUT / "first-run-report.json"
    txt = json.dumps(rep, indent=1, default=str)
    if not fr.exists():
        fr.write_text(txt)
    (OUT / "report.json").write_text(txt)
    print(f"{rep['passed']}/{rep['total']} checks passed")
    for c in C:
        if not c["pass"]:
            print("FAIL", c["check"], json.dumps(c["got"], default=str)[:300])


if __name__ == "__main__":
    main(live="--live" in sys.argv)
