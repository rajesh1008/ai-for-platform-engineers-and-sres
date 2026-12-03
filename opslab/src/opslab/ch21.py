"""Chapter 21 lab runner (declared in 04-code/ch21/DECLARED.md, 23:30 IST 16 November 2026, before any lab code).
Writes 04-code/ch21/first-run-report.json only if it does not exist, and report.json every time.
Does not touch the local kube-apiserver."""
from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path
from zoneinfo import ZoneInfo

os.environ.setdefault("OPSLAB_SCRATCH", "/workspace/tmp-sre-book/ch21/providers")

from . import deg20 as D   # noqa: E402
from . import reg21 as R   # noqa: E402
from . import trust21 as T  # noqa: E402

OUT = Path(__file__).resolve().parents[3] / "ch21"
IST = ZoneInfo("Asia/Kolkata")


def now():
    return dt.datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S IST")


def main():
    started = now()
    checks, first = [], {}

    def check(name, ok, got, expected):
        checks.append({"check": name, "pass": bool(ok), "got": got, "expected": expected})

    OUT.mkdir(parents=True, exist_ok=True)
    R.SCRATCH.mkdir(parents=True, exist_ok=True)
    d1 = R.D1(OUT); first["D1"] = d1
    check("D1a every agent and dependency pair has a service row", d1["coverage"] == 1.0, [d1["pairs"], d1["rows"], d1["coverage"]], "coverage 1.0")
    check("D1b every service supporting F1 or F2 has the four assessment fields", d1["cif_rows_assessed"] == d1["cif_rows"], [d1["cif_rows_assessed"], d1["cif_rows"]], "all")
    check("D1c every row validates against the schema", not d1["schema_errors"], d1["schema_errors"][:5], "0 errors")
    check("D1d two generations byte-identical", d1["identical"], d1["identical"], True)
    check("D1e 6 of 8 agents support a critical or important function", d1["n_cif_agents"] == 6, d1["cif_agents"], 6)
    check("D1f AWS in at least 3 supply chains", len(d1["aws_chains"]) >= 3, d1["aws_chains"], ">= 3")
    check("D1g old register misses P2 and P6 and the P3 tool service", d1["old_missing_providers"] == ["P2", "P6"] and "P3:tools" in d1["old_missing_by_type"],
          [d1["old_missing_providers"], d1["old_missing_by_type"], d1["old_missing_rows"]], "P2, P6; P3:tools")

    P, Q = D.Provider("primary").start(), D.Provider("secondary").start()
    try:
        d2 = R.D2(P); first["D2"] = d2
        i = d2["i"]
        check("D2i C1 fails naming investigation, P7 and c-reasoner-1", i["rc_without_register"] != 0 and all(s in i["message"] for s in ("investigation", "P7", "c-reasoner-1")), [i["rc_without_register"], i["message"]], "non-zero, named")
        check("D2i C1 passes once the register holds P7", i["rc_with_register"] == 0, [i["rc_with_register"], i["message_after"]], 0)
        ii = d2["ii"]
        check("D2ii C1 passes when only the alias moves", ii["c1_rc"] == 0, [ii["c1_rc"], ii["c1_message"]], 0)
        check("D2ii C2 flags the first call after the move, naming the served model", ii["c2_flag"] is not None and ii["c2_flag"]["day"] == 11 and ii["c2_flag"]["served"] == "kestrel-large-2026-09", ii["c2_flag"], "day 11, kestrel-large-2026-09")
        iii = d2["iii"]
        check("D2iii neither control sees the hosting change (declared blind spot)", iii["c1_rc"] == 0 and not iii["c2_flag"], iii, "neither fires")

        d3 = R.D3(); first["D3"] = d3
        c, dl = d3["classification"], d3["deadlines"]
        check("D3a 12 of 12 classifications match the intended labels", d3["match"] == 12, [d3["match"], d3["majors"]], 12)
        check("D3b agent-caused I3 and I4 reportable only as recurring; I2 and I12 not major",
              (not c["I3"]["major"]) and c["I4"]["major"] and c["I4"]["recurring_with"] == ["I3"] and not c["I2"]["major"] and not c["I12"]["major"],
              {k: c[k] for k in ("I2", "I3", "I4", "I12")}, "I3 no, I4 recurring with I3, I2 no, I12 no")
        x = dl["I10"]
        check("D3c I10 deadlines", x["initial"] == "2026-03-15 05:30 GMT" and x["initial_with_relief"] == "2026-03-16 12:00 GMT" and x["intermediate"] == "2026-03-18 05:30 GMT" and x["final"] == "2026-04-20 12:00 IST",
              x, "initial 2026-03-15 05:30; with relief 2026-03-16 12:00; intermediate 2026-03-18 05:30; final 2026-04-20 12:00")
        y = dl["I11"]
        check("D3d I11 initial 09:00 GMT, wall clock 10:00, final 2026-11-30 12:00", y["initial"] == "2026-10-25 09:00 GMT" and y["naive_initial_wall_clock"] == "2026-10-25 10:00" and y["final"] == "2026-11-30 12:00 GMT",
              y, "09:00 GMT; naive 10:00; final 2026-11-30 12:00")
        check("D3e elapsed-time arithmetic correct where wall clock is 60 minutes late", y["naive_late_min"] == 60 and y["initial"].startswith("2026-10-25 09:00"), y["naive_late_min"], 60)

        d4 = R.D4(P, Q, OUT, d1, d2); first["D4"] = d4
        check("D4a ladder in the outage: at least 85% within 60 minutes", d4["within_outage"] >= 0.85, [d4["within_outage"], d4["served_in_outage"]], ">= 0.85")
        check("D4b primary up: at least 90% within 60 minutes", d4["within_up"] >= 0.90, d4["within_up"], ">= 0.90")
        check("D4c practised humans, no agent: at least 80%", d4["within_humans_practised"] >= 0.80, d4["within_humans_practised"], ">= 0.80")
        check("D4d out-of-practice humans, no agent: at most 60%", d4["within_humans_out_of_practice"] <= 0.60, d4["within_humans_out_of_practice"], "<= 0.60")
        check("D4e every regulator answer cites an artefact that exists", all(d4["answers_cite_existing"].values()), d4["answers_cite_existing"], "all")
    finally:
        P.kill(); Q.kill()

    t1 = T.T1(); first["T1"] = t1
    check("T1a Cronbach's alpha >= 0.7", t1["alpha"] >= 0.7, t1["alpha"], ">= 0.7")
    check("T1b Spearman(trust, accuracy) >= 0.6 where coverage >= 0.6", t1["rho_high"] >= 0.6, [t1["rho_high"], t1["n_high"]], ">= 0.6")
    check("T1c |Spearman| < 0.3 where coverage < 0.6", abs(t1["rho_low"]) < 0.3, [t1["rho_low"], t1["n_low"]], "< 0.3")
    check("T1d Q4 calibration check flags exactly ledger-ops and card-network", t1["q4_flags"] == ["card-network", "ledger-ops"], t1["q4_flags"], ["card-network", "ledger-ops"])

    t2 = T.T2(); first["T2"] = t2
    check("T2a D-a fires for card-issuing by day 53", t2["a_card_issuing_first"] is not None and t2["a_card_issuing_first"] <= 53, t2["a_card_issuing_first"], "<= 53")
    check("T2b D-a never fires for ledger-ops", t2["a_ledger_ops_any_after_60"] is None, t2["a_ledger_ops_any_after_60"], None)
    check("T2c D-b fires for ledger-ops by day 67", t2["b_ledger_ops_first"] is not None and t2["b_ledger_ops_first"] <= 67, t2["b_ledger_ops_first"], "<= 67")
    check("T2d at most 2 false fires", t2["false_fires"] <= 2, [t2["false_fires"], t2["false_detail"]], "<= 2")
    check("T2e liveness healthy on all 120 days (sees neither)", t2["liveness_healthy_days"] == 120, t2["liveness_healthy_days"], 120)

    t3 = T.T3(); t3f = T.T3(fix=True); first["T3"] = t3; first["FIX3"] = t3f
    check("T3a catch-trial estimate within 0.10 of the true rate every month", t3["max_err"] <= 0.10, [m["err"] for m in t3["months"]], "<= 0.10")
    check("T3b monthly alert fires by month 4", t3["first_alert_month"] is not None and t3["first_alert_month"] <= 4, t3["first_alert_month"], "<= 4")
    check("T3c approval rate rises from month 1 to month 6", t3["months"][-1]["approval"] > t3["months"][0]["approval"], [t3["months"][0]["approval"], t3["months"][-1]["approval"]], "rises")
    check("T3d FIX-3 keeps true catch >= 0.8 to day 180 and no alert", t3f["min_true"] >= 0.8 and t3f["true_day180"] >= 0.8 and t3f["first_alert_month"] is None,
          [t3f["min_true"], t3f["true_day180"], t3f["first_alert_month"]], ">= 0.8, no alert")

    t4 = T.T4(); first["T4"] = t4
    check("T4a danger let through lowest below 100% escalation", t4["best_rate"] < 100, [t4["best_rate"], t4["best"]], "< 100")
    check("T4b at 100% at least 1.5 times the minimum", t4["ratio_full_to_best"] >= 1.5, t4["ratio_full_to_best"], ">= 1.5")

    t5 = T.T5(); first["T5"] = t5
    check("T5a no drills: unaided median at month 12 >= 1.25x", t5["no_drills"]["ratio"] >= 1.25, t5["no_drills"], ">= 1.25")
    check("T5b monthly drills: <= 1.15x", t5["drills"]["ratio"] <= 1.15, t5["drills"], "<= 1.15")

    w1 = T.W1(); first["W1"] = w1
    check("W1a agent messages in the main channel fall by >= 80%", w1["reduction"] >= 0.8, [w1["agent_main_before"], w1["agent_main_after"], w1["reduction"]], ">= 0.8")
    check("W1b duplicates in the main channel 0", w1["duplicates_after"] == 0, w1["duplicates_after"], 0)
    check("W1c non-urgent within 15 min, urgent within 1 min", w1["max_delay_min"] <= 15 and w1["max_urgent_delay_min"] <= 1, [w1["max_delay_min"], w1["max_urgent_delay_min"]], "<= 15, <= 1")

    rep = {"started": started, "finished": now(), "passed": sum(c["pass"] for c in checks), "total": len(checks), "checks": checks, "first": first}
    if not (OUT / "first-run-report.json").exists():
        (OUT / "first-run-report.json").write_text(json.dumps(rep, indent=1, default=str))
    (OUT / "report.json").write_text(json.dumps(rep, indent=1, default=str))
    print(f"ch21: {rep['passed']} of {rep['total']} declared checks passed ({started} to {rep['finished']})")
    for c in checks:
        if not c["pass"]:
            print("FAIL", c["check"], json.dumps(c["got"], default=str)[:300])


if __name__ == "__main__":
    import sys
    if "--live" in sys.argv:
        from . import live21
        live21.main()
    else:
        main()
