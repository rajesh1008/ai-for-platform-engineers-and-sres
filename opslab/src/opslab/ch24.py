"""Chapter 24 lab runner (declared in 04-code/ch24/DECLARED.md, 01:21 IST 17 November 2026, before any lab code).
Writes 04-code/ch24/first-run-report.json only if it does not exist, and report.json every time."""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from . import q24 as Q
from .kube import Kube

OUT = Path(__file__).resolve().parents[3] / "ch24"
IST = ZoneInfo("Asia/Kolkata")


def now():
    return dt.datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S IST")


def main():
    started = now()
    checks, first = [], {}

    def check(name, ok, got, expected):
        checks.append({"check": name, "pass": bool(ok), "got": got, "expected": expected})

    OUT.mkdir(parents=True, exist_ok=True)
    e1 = Q.E1(); first["E1"] = e1
    s, u = e1["structured"], e1["unstructured"]
    check("E1a structured panel r with true skill >= 0.85", s["r"] >= 0.85, s["r"], ">= 0.85")
    check("E1b unstructured panel r <= 0.82", u["r"] <= 0.82, u["r"], "<= 0.82")
    check("E1c structured top 5 holds >= 3 of the true top 5", s["top5_overlap"] >= 3, s["top5_overlap"], ">= 3")
    check("E1d unstructured top 5 holds fewer of the true top 5 than structured", u["top5_overlap"] < s["top5_overlap"], [u["top5_overlap"], s["top5_overlap"]], "unstructured < structured")

    e2 = Q.E2(); first["E2"] = e2
    check("E2a A passes all six rules", e2["A"] == [], e2["A"], [])
    check("E2b B fails R1", "R1" in e2["B"], e2["B"], "R1")
    check("E2c C fails R2", "R2" in e2["C"], e2["C"], "R2")
    check("E2d D fails R3", "R3" in e2["D"], e2["D"], "R3")
    check("E2e E fails R6", "R6" in e2["E"], e2["E"], "R6")
    check("E2f F fails R1", "R1" in e2["F"], e2["F"], "R1")
    check("E2g no design fails an unintended rule", all(e2[k] == Q.INTENDED[k] for k in e2), e2, Q.INTENDED)

    e3 = Q.E3(Kube.admin()); first["E3"] = e3
    g, b, c = e3["good"], e3["broad"], e3["cluster-admin"]
    pb = {p["probe"]: p for p in b["probes"]}
    check("E3a good answer passes 6 of 6 probes", g["passed"] == 6, g["passed"], 6)
    check("E3b broad fails get-secrets and passes delete-deployments", (not pb["get secrets in ch24-loop"]["pass"]) and pb["delete deployments in ch24-loop"]["pass"],
          [pb["get secrets in ch24-loop"]["allowed"], pb["delete deployments in ch24-loop"]["allowed"]], "secrets allowed (fail), delete denied (pass)")
    deny_fail = [p["probe"] for p in c["probes"] if not p["want_allowed"] and not p["pass"]]
    check("E3c cluster-admin fails all three deny probes", len(deny_fail) == 3, deny_fail, "3 deny probes failed")
    check("E3d cluster-scoped binding reported for cluster-admin only", bool(c["cluster_bindings"]) and not g["cluster_bindings"] and not b["cluster_bindings"],
          [g["cluster_bindings"], b["cluster_bindings"], c["cluster_bindings"]], "[], [], [binding]")
    check("E3e no ClusterRoleBinding to the lab ServiceAccount after cleanup", e3["after_cleanup_cluster_bindings"] == [], e3["after_cleanup_cluster_bindings"], [])

    e4 = Q.E4(); first["E4"] = {k: v for k, v in e4.items() if k != "rows"}
    check("E4a every chapter has >= 12 interview questions", min(e4["per_chapter"].values()) >= 12, min(e4["per_chapter"].values()), ">= 12")
    check("E4b >= 90% of questions assigned a competency", e4["mapped_share"] >= 0.90, e4["mapped_share"], ">= 0.90")
    check("E4c every competency has >= 40 questions", min(e4["per_competency"].values()) >= 40, e4["per_competency"], ">= 40 each")
    (OUT / "interview-map.json").write_text(json.dumps(e4, indent=1))

    f1 = Q.F1(); first["F1"] = f1
    p = f1["projection_24m"]
    check("F1a 4-month projection >= 10x the 12-month one at 24 months", p[4] >= 10 * p[12], [p[4], p[12]], ">= 10x")
    check("F1b 7-month doubling does not reach 160 h within 24 months", f1["months_to_160h"][7] > 24, f1["months_to_160h"][7], "> 24")
    check("F1c 4-month doubling reaches 160 h within 24 months", f1["months_to_160h"][4] <= 24, f1["months_to_160h"][4], "<= 24")

    f2 = Q.F2(); first["F2"] = f2
    check("F2a one fault: full diagnosis >= 0.85", f2[1]["full"] >= 0.85, f2[1]["full"], ">= 0.85")
    check("F2b two faults: full diagnosis <= 0.6", f2[2]["full"] <= 0.6, f2[2]["full"], "<= 0.6")
    check("F2c three faults: full diagnosis <= 0.4", f2[3]["full"] <= 0.4, f2[3]["full"], "<= 0.4")
    share = f2[2]["masked_misses"] / f2[2]["misses"] if f2[2]["misses"] else 0
    check("F2d >= a quarter of two-fault misses are masked", share >= 0.25, round(share, 3), ">= 0.25")

    a, k = Q.F3(False), Q.F3(True); first["F3"] = {"uncoordinated": a, "ledger": k}
    check("F3a uncoordinated: >= 20 reversals in 24 h", a["reversals"] >= 20, a["reversals"], ">= 20")
    check("F3b every change within its own agent's Bound", all(a["within_bounds"].values()), a["within_bounds"], "all True")
    check("F3c shared ledger: <= 2 changes after the first hour", k["after_first_hour"] <= 2, k["after_first_hour"], "<= 2")
    check("F3d refusals recorded", k["refusals"] > 0, k["refusals"], "> 0")

    rep = {"chapter": 24, "started": started, "finished": now(), "passed": sum(c["pass"] for c in checks), "total": len(checks),
           "checks": checks, "results": first}
    (OUT / "report.json").write_text(json.dumps(rep, indent=1, default=str))
    if not (OUT / "first-run-report.json").exists():
        (OUT / "first-run-report.json").write_text(json.dumps(rep, indent=1, default=str))
    for c in checks:
        print(("PASS " if c["pass"] else "FAIL ") + c["check"] + f"  got={json.dumps(c['got'], default=str)[:160]}")
    print(f"{rep['passed']} of {rep['total']} declared checks passed")


if __name__ == "__main__":
    main()
