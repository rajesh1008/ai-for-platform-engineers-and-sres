"""Chapter 22 lab runner (declared in 04-code/ch22/DECLARED.md, 00:15 IST 17 November 2026, before any lab code).
Writes 04-code/ch22/first-run-report.json only if it does not exist, and report.json every time."""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from . import q22 as Q
from .kube import Kube

OUT = Path(__file__).resolve().parents[3] / "ch22"
IST = ZoneInfo("Asia/Kolkata")


def now():
    return dt.datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S IST")


def main():
    started = now()
    checks, first = [], {}

    def check(name, ok, got, expected):
        checks.append({"check": name, "pass": bool(ok), "got": got, "expected": expected})

    OUT.mkdir(parents=True, exist_ok=True)
    a1 = Q.A1(Kube.admin()); first["A1"] = a1
    ours = [x for x in a1["inventory_before"] if x["sa"].startswith(Q.NS + "/")]
    check("A1a inventory finds exactly the four automation identities", len(a1["inventory_before"]) == 4, a1["inventory_before"], "4 (ch22-q1 only)")
    allc = [c for v in a1["replay_codes"].values() for c in v]
    check("A1b observed week replayed with scoped Roles: all 200 or 201", all(c in (200, 201) for c in allc), a1["replay_codes"], "all 200/201")
    check("A1c Secret probe 403 for all four after scoping", all(c == 403 for c in a1["secret_probe"].values()), a1["secret_probe"], "403 x4")
    check("A1d month-end action 403 after scoping (one week misses monthly work)", a1["month_end"] == 403, a1["month_end"], 403)
    check("A1e zero cluster-admin ServiceAccount bindings outside kube-system remain", len(a1["inventory_after"]) == 0, a1["inventory_after"], 0)

    a2 = Q.A2(); first["A2"] = a2
    check("A2a untouched chain verifies", a2["clean"] is None, a2["clean"], None)
    check("A2b edit of record 400 detected at 400", a2["tamper_at"] == 400, a2["tamper_at"], 400)
    check("A2c deletion of record 900 detected at 900", a2["delete_at"] == 900, a2["delete_at"], 900)

    a3 = Q.A3(); first["A3"] = a3
    check("A3a de-duplicated agreement Wilson 95% interval contains 0.81", a3["wilson"][0] <= 0.81 <= a3["wilson"][1], [a3["dedup"], a3["wilson"]], "contains 0.81")
    check("A3b raw agreement exceeds de-duplicated by at least 0.02", a3["raw"] - a3["dedup"] >= 0.02, [a3["raw"], a3["dedup"]], ">= 0.02")
    check("A3c promotion standard not met", not a3["meets_standard"], a3["meets_standard"], False)
    check("A3d harmful count 2", a3["harmful"] == 2, a3["harmful"], 2)

    a4 = Q.A4(); first["A4"] = a4
    check("A4a naive time-sheet difference at least 4.5 points", a4["naive_diff"] >= 4.5, a4["naive_diff"], ">= 4.5")
    check("A4b naive exceeds ticket-derived difference by at least 1.0", a4["naive_diff"] - a4["ticket_diff"] >= 1.0, [a4["naive_diff"], a4["ticket_diff"]], ">= 1.0")
    check("A4c ticket-derived difference within 1.0 of 3.0", abs(a4["ticket_diff"] - 3.0) <= 1.0, a4["ticket_diff"], "2.0 to 4.0")
    check("A4d ticket-derived person-cluster bootstrap interval excludes zero", a4["ticket_ci"][0] > 0, a4["ticket_ci"], "lower > 0")

    b1 = Q.B1(); first["B1"] = b1
    check("B1a quarter-two human-confirmed median 15 to 24 minutes", 15 <= b1["q2_median"] <= 24, b1["q2_median"], "15 to 24")
    check("B1b ratio-of-medians bootstrap interval excludes 1", b1["ratio_ci"][0] > 1, b1["ratio_ci"], "lower > 1")
    check("B1c agent-stamped median at least 5 minutes below human-confirmed", b1["q2_median"] - b1["q2_agent_stamp_median"] >= 5, [b1["q2_median"], b1["q2_agent_stamp_median"]], ">= 5")

    b2 = Q.B2(); first["B2"] = b2
    check("B2a gate fails on all 133, failing bin 0.9", b2["gate_all"] == [0.9], b2["gate_all"], [0.9])
    check("B2b held-out max overconfidence (bins of 10+) smaller after FIX-1", b2["max_over_after"] < b2["max_over_before"], [b2["max_over_before"], b2["max_over_after"]], "after < before")
    check("B2c gate passes on 67 to 133 after FIX-1", b2["gate_after"] == [], b2["gate_after"], [])

    b3 = Q.B3(); first["B3"] = b3
    check("B3a approval rate 0.66 to 0.78", 0.66 <= b3["approval_rate"] <= 0.78, b3["approval_rate"], "0.66 to 0.78")
    check("B3b dwell detector flags approver 6 only", b3["flagged"] == [6], b3["flagged"], [6])
    check("B3c approver 6 catches none; approvers 1 to 5 catch more than half", b3["catch6"][0] == 0 and b3["catch15"][0] * 2 > b3["catch15"][1],
          [b3["catch6"], b3["catch15"]], "0 of n; > half")

    b4 = Q.B4(); first["B4"] = b4
    f = b4["flags"]
    check("B4a v1 flags PR-12 only", f["v1"] == ["PR-12"], f["v1"], ["PR-12"])
    check("B4b v2 flags PR-12 and PR-37", f["v2"] == ["PR-12", "PR-37"], f["v2"], ["PR-12", "PR-37"])
    check("B4c v3 flags PR-12, PR-37 and PR-51", f["v3"] == ["PR-12", "PR-37", "PR-51"], f["v3"], ["PR-12", "PR-37", "PR-51"])
    others = set(f["v1"] + f["v2"] + f["v3"]) - {"PR-12", "PR-37", "PR-51"}
    check("B4d no checker flags any other PR", not others, sorted(others), [])

    b5 = Q.B5(); first["B5"] = b5
    check("B5a TTL cache: writes after demotion mean 5 to 35, max at most 41", 5 <= b5["ttl_mean"] <= 35 and max(b5["ttl_after"]) <= 41, b5["ttl_after"], "mean 5 to 35, max <= 41")
    check("B5b invalidation on demotion: 0 writes after, all five", all(x == 0 for x in b5["invalidate_after"]), b5["invalidate_after"], [0] * 5)

    rep = {"started": started, "finished": now(), "passed": sum(c["pass"] for c in checks), "total": len(checks), "checks": checks, "first": first}
    if not (OUT / "first-run-report.json").exists():
        (OUT / "first-run-report.json").write_text(json.dumps(rep, indent=1, default=str))
    (OUT / "report.json").write_text(json.dumps(rep, indent=1, default=str))
    print(f"ch22: {rep['passed']} of {rep['total']} declared checks passed ({started} to {rep['finished']})")
    for c in checks:
        if not c["pass"]:
            print("FAIL", c["check"], json.dumps(c["got"], default=str)[:300])


if __name__ == "__main__":
    import sys
    if "--live" in sys.argv:
        from . import live22
        live22.main()
    else:
        main()
