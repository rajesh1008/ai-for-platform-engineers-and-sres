"""Chapter 23 lab runner (declared in 04-code/ch23/DECLARED.md, about 00:48 IST 17 November 2026, before any lab code).
Writes 04-code/ch23/first-run-report.json only if it does not exist, and report.json every time."""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from . import q23 as Q
from .kube import Kube

OUT = Path(__file__).resolve().parents[3] / "ch23"
IST = ZoneInfo("Asia/Kolkata")


def now():
    return dt.datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S IST")


def main():
    started = now()
    checks, first = [], {}

    def check(name, ok, got, expected):
        checks.append({"check": name, "pass": bool(ok), "got": got, "expected": expected})

    OUT.mkdir(parents=True, exist_ok=True)
    c1 = Q.C1(); first["C1"] = {v: {k: x for k, x in r.items()} for v, r in c1.items()}
    A, B, C = c1["A"], c1["B"], c1["C"]
    check("C1a per-Deployment Bound restarts 6 pods", A["restarts"] == 6, A["restarts"], 6)
    check("C1b per-Deployment Bound: at least 120 s below required capacity", A["seconds_below"] >= 120, A["seconds_below"], ">= 120")
    check("C1c per-service Bound restarts 2, 0 s below", B["restarts"] == 2 and B["seconds_below"] == 0, [B["restarts"], B["seconds_below"]], [2, 0])
    check("C1d dependency check restarts 0", C["restarts"] == 0, C["restarts"], 0)

    c2 = Q.C2(Kube.admin()); first["C2"] = c2
    check("C2a at most 25 writes succeed after the RoleBinding delete, every run", all(r["ok_after_delete"] <= 25 for r in c2), [r["ok_after_delete"] for r in c2], "<= 25 each")
    check("C2b a 403 within 2 s of the delete, every run", all(r["first_403_s"] is not None and r["first_403_s"] <= 2 for r in c2), [r["first_403_s"] for r in c2], "<= 2 s each")
    check("C2c token still authenticates after demotion (403, not 401)", all(r["status_after"] == 403 for r in c2), [r["status_after"] for r in c2], 403)

    c3 = Q.C3(A); first["C3"] = {k: v for k, v in c3.items() if k != "chain"}; first["C3"]["record_lines"] = len(c3["chain"])
    (OUT / "incident-record.json").write_text(json.dumps(c3["chain"], indent=1))
    check("C3a restarts after the page: Record equals simulation, at least 1", c3["after_page_record"] == c3["after_page_sim"] >= 1, [c3["after_page_record"], c3["after_page_sim"]], "equal, >= 1")
    check("C3b chain and anchor verify", c3["verify"] is None, c3["verify"], None)
    check("C3c last line removed: anchor detects", c3["truncated"] == "anchor mismatch", c3["truncated"], "anchor mismatch")

    c4 = Q.C4(); first["C4"] = c4
    check("C4a practised at least 90% within 30 minutes", c4["practised"]["within"] >= 0.9, c4["practised"], ">= 0.9")
    check("C4b unpractised at most 60% within 30 minutes", c4["unpractised"]["within"] <= 0.6, c4["unpractised"], "<= 0.6")

    c5 = Q.C5(); first["C5"] = c5
    check("C5a quarter-three MTTM median 24 to 40", 24 <= c5["q3_median"] <= 40, c5["q3_median"], "24 to 40")
    check("C5b ratio of medians interval excludes 1", c5["ratio_ci"][0] > 1, c5["ratio_ci"], "lower > 1")
    check("C5c agent-handled median at least 10 below all-incident median", c5["q3_median"] - c5["agent_median"] >= 10, [c5["q3_median"], c5["agent_median"]], ">= 10")

    d1 = Q.D1(); first["D1"] = d1
    check("D1a median 0.80 to 1.00", 0.8 <= d1["median"] <= 1.0, d1["median"], "0.80 to 1.00")
    check("D1b 99.5th percentile at least 15", d1["p995"] >= 15, d1["p995"], ">= 15")
    check("D1c maximum at most 40", d1["max"] <= 40, d1["max"], "<= 40")
    check("D1d tail at least 15% of spend", d1["tail_share"] >= 0.15, d1["tail_share"], ">= 0.15")

    d2 = Q.D2(); first["D2"] = d2; t = d2["total"]
    check("D2a realised 1,050,000 to 1,400,000", 1050000 <= t["realised"] <= 1400000, t["realised"], "1.05M to 1.4M")
    check("D2b implemented at least 1,450,000", t["implemented"] >= 1450000, t["implemented"], ">= 1.45M")
    check("D2c scale-to-zero persisted share under 0.5", d2["by_category"]["scale-to-zero"]["persisted_share"] < 0.5, d2["by_category"]["scale-to-zero"]["persisted_share"], "< 0.5")
    check("D2d realised at most 75% of proposed", t["realised"] <= 0.75 * t["proposed"], round(t["realised"] / t["proposed"], 4), "<= 0.75")

    d3 = Q.D3(); first["D3"] = d3
    check("D3a precision 0.42 to 0.46", 0.42 <= d3["precision"] <= 0.46, d3["precision"], "0.42 to 0.46")
    check("D3b without auto-resolved at least 0.05 higher", d3["precision_without_auto"] - d3["precision"] >= 0.05, [d3["precision"], d3["precision_without_auto"]], ">= 0.05")

    d5 = Q.D5(); first["D5"] = d5
    first_partial = {"C5": c5, "D2": d2, "D3": d3, "D5": d5}
    d4 = Q.D4(first_partial); first["D4"] = {k: v for k, v in d4.items() if k not in ("page", "artefacts")}
    (OUT / "board-page.md").write_text(d4["page"]); (OUT / "year-artefacts.json").write_text(json.dumps(d4["artefacts"], indent=1))
    check("D4a board page at most 450 words", d4["words"] <= 450, d4["words"], "<= 450")
    check("D4b every number on the page in the artefacts", not d4["numbers_not_in_artefacts"], d4["numbers_not_in_artefacts"], [])
    check("D4c five sections present", len(d4["sections"]) == 5, d4["sections"], 5)
    check("D4d states the agent-caused incident", d4["states_incident"], d4["states_incident"], True)
    check("D5a ticket-derived toil 15 to 19", 15 <= d5["ticket_mean"] <= 19, d5["ticket_mean"], "15 to 19")
    check("D5b survey minus tickets under 1.0 point", abs(d5["gap"]) < 1.0, d5["gap"], "|gap| < 1.0")

    rep = {"started": started, "finished": now(), "passed": sum(c["pass"] for c in checks), "total": len(checks), "checks": checks, "first": first}
    if not (OUT / "first-run-report.json").exists():
        (OUT / "first-run-report.json").write_text(json.dumps(rep, indent=1, default=str))
    (OUT / "report.json").write_text(json.dumps(rep, indent=1, default=str))
    print(f"ch23: {rep['passed']} of {rep['total']} declared checks passed ({started} to {rep['finished']})")
    for c in checks:
        if not c["pass"]:
            print("FAIL", c["check"], json.dumps(c["got"], default=str)[:300])


if __name__ == "__main__":
    import sys
    if "--live" in sys.argv:
        from . import live23
        live23.main()
    else:
        main()
