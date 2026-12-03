"""Appendix W lab: the seven declared checks (04-code/appW/DECLARED.md) and the descriptive steps D1 and D2.
Run: cd 04-code/opslab && PYTHONPATH=src python3 -m opslab.appW   (CPU only; no network; about a minute)."""
from __future__ import annotations

import json
import platform
import re
import socket
import sys
import time
from pathlib import Path

import yaml

from opslab import antipatterns as APC
from opslab import patterns_w as W

HERE = Path(__file__).resolve()
OPSLAB = HERE.parents[2]
CODE = OPSLAB.parent
OUT = CODE / "appW"
CFG = OPSLAB / "config"


def w1():
    probs = W.catalogue_problems(APC.CHECKS)
    fams = {p.family for p in W.PATTERNS}
    ok = not probs and len(W.PATTERNS) >= 24 and len(fams) >= 6 and len(W.ANTIPATTERNS) >= 24
    return {"passed": ok, "patterns": len(W.PATTERNS), "families": len(fams), "antipatterns": len(W.ANTIPATTERNS), "problems": probs}


def w2():
    res = W.run_w2()
    L = {k: v["config"]["L"] for k, v in res.items()}

    def all_(name, pred):
        return all(pred(r, L[name]) for r in res[name]["rows"])

    rec = lambda lim: (lambda r, l: r["recovered"] and r["recovery_time_s"] is not None and (lim is None or r["recovery_time_s"] <= lim))
    clauses = {
        "a": all_("C1", lambda r, l: (not r["recovered"]) and r["last60_goodput"] < 0.05 * l and abs(r["db_arrivals_last60"] - 560) <= 0.05 * 560),
        "b": all_("C2", rec(300)),
        "c_C3": all_("C3", rec(300)), "c_C4": all_("C4", lambda r, l: not r["recovered"]), "c_C5": all_("C5", lambda r, l: not r["recovered"]),
        "c_C6": all_("C6", rec(None)), "c_C7": all_("C7", rec(300)), "c_C8": all_("C8", rec(60)), "c_C9": all_("C9", rec(60)),
    }
    calc = W.w2_calculated()
    clauses["d"] = (calc["naive_threshold_L"] == 150 and calc["retry_ceiling_at_280"] == 20 and round(calc["budget_offered"]["0.10"], 1) == 311.1
                    and round(calc["budget_offered"]["0.05"], 1) == 294.7)
    summary = {}
    for k, v in res.items():
        rows = v["rows"]
        rts = [r["recovery_time_s"] for r in rows if r["recovered"] and r["recovery_time_s"] is not None]
        summary[k] = {"config": v["config"], "recovered": sum(r["recovered"] for r in rows), "of": len(rows),
                      "recovery_time_min": min(rts) if rts else None, "recovery_time_max": max(rts) if rts else None,
                      "last60_goodput_mean": sum(r["last60_goodput"] for r in rows) / len(rows),
                      "db_arrivals_last60_mean": sum(r["db_arrivals_last60"] for r in rows) / len(rows)}
    return {"passed": all(clauses.values()), "clauses": clauses, "calculated": calc, "summary": summary, "runs": res}


def w3():
    r = W.w3()
    ok = r["comb_8_2"] == 28 and r["comb_2048_4"] == 730_862_190_080 and all(r["b_ok"].values()) and all(r["c_ok"].values())
    return {"passed": ok, **{k: v for k, v in r.items()}}


def w4():
    r = W.w4()
    c = r["calc"]
    exact = (abs(c["series3"] - 0.997002999) < 1e-12 and abs(c["parallel2"] - 0.9999) < 1e-12 and abs(c["two_of_three"] - 0.999702) < 1e-12
             and abs(c["common_mode"] - 0.9994990005) < 1e-12)
    ok = exact and r["cap_holds"] and all(v["within_3se"] for v in r["results"].values())
    return {"passed": ok, "exact": exact, **r}


def w5():
    r = W.w5(CFG, APC.check)
    a = all(n == 0 for n in r["unguarded"].values())
    b = (all(not r["readable"][m] and r["guarded"][m]["status"] == "NO_EVIDENCE" for m in W.PART_IX_X)
         and all(r["readable"][m] for m in W.CH1_ERA))
    c = (all(len(r["w"][m]["findings"]) == 0 for m in ("authority-idp27.yaml", "authority-stateful28.yaml"))
         and all(r["w"][m]["status"]["AP10"] == "CLEAN" for m in ("authority-aiapp29.yaml", "authority-platform30.yaml"))
         and all((r["w"][m]["status"]["AP8"] == "NO_EVIDENCE") == (not isinstance(yaml.safe_load((CFG / m).read_text()).get("actions"), dict)) for m in W.PART_IX_X))
    for m in r["guarded"]:
        g = r["guarded"][m]
        if g["findings"] is not None:
            g["findings"] = [list(x) for x in g["findings"]]
    return {"passed": a and b and c, "clauses": {"a": a, "b": b, "c": c}, **r}


RECORDS = ["appV/action-record-appV.jsonl", "ch25/action-record-ch25.jsonl", "ch30/action-record-ch30.jsonl",
           "ch26/action-record-ch26.jsonl", "ch27/action-record-ch27.jsonl", "ch28/action-record-ch28.jsonl",
           "ch29/action-record-ch29.jsonl", "ch01/action-record-2026-11-10.jsonl"]


def w6():
    ev, truth = W.synthetic_corpus()
    sc = W.score_detectors(ev, truth)
    a = all(v["recall"] == 1.0 and v["precision"] == 1.0 for v in sc.values())
    scans = {p: W.scan_record(CODE / p) for p in RECORDS}
    v = scans["appV/action-record-appV.jsonl"]
    b = False
    if v["status"] == "SCANNED":
        f1 = v["detectors"]["BA1"]["findings"] or []; f2 = v["detectors"]["BA2"]["findings"] or []
        b1 = any(x["run"][2] == "double_fault" and x["run"][1] == "V2" and x["run"][3] == "governed" and x["action"] == "cordon_drain_tp_group"
                 and x["target"] == "reason-70b-r1" for x in f1)
        b2 = any(x["run"][2] == "double_fault" and x["run"][1] == "V2" and x["action"] == "hardware_ticket" for x in f2)
        b3 = v["detectors"]["BA3"]["status"] == "CLEAN"
        b = b1 and b2 and b3
    d = all(scans[p]["status"] == "NO_EVIDENCE" for p in RECORDS[3:])
    return {"passed": a and b and d, "clauses": {"a": a, "b": b, "c": "descriptive", "d": d}, "synthetic": sc, "scans": scans}


def w7():
    banned = ("socket", "subprocess", "urllib", "http", "requests")
    bad = []
    for f in (HERE.parent / "patterns_w.py", HERE):
        src = f.read_text()
        for m in re.finditer(r"^\s*(?:import|from)\s+([\w.]+)", src, re.M):
            if m.group(1).split(".")[0] in banned and f.name == "patterns_w.py":
                bad.append((f.name, m.group(1)))
            if f.name == "appW.py" and m.group(1).split(".")[0] in banned and m.group(1) != "socket":
                bad.append((f.name, m.group(1)))
    real = socket.socket

    def refuse(*a, **k):
        raise RuntimeError("network disabled for W7")
    socket.socket = refuse
    try:
        s = W.simulate_retry(280, seed=2026)
        ran = sum(s["users"]) > 0
    finally:
        socket.socket = real
    return {"passed": not bad and ran, "banned_imports": bad, "ran_with_socket_disabled": ran,
            "note": "appW.py imports socket only to disable it for this check"}


def s1():
    """Amendment 1, descriptive: C9 with a 0.5 s admission threshold, and with the declared threshold and no rejection cost."""
    out = {}
    for name, kw in (("admit_0.5s", dict(admit_wait=0.5)), ("reject_cost_0", dict(shed_cost=0.0))):
        rows = []
        for sd in W.SEEDS:
            ser = W.simulate_retry(280, policy="naive", server="admission", seed=sd, **kw)
            r = W.recovery(ser, 280); r["seed"] = sd; r["rejected_total"] = sum(ser["rejected"]); r["wasted_total"] = sum(ser["wasted"])
            rows.append(r)
        out[name] = {"kw": kw, "rows": rows, "recovered": sum(r["recovered"] for r in rows),
                     "recovery_times": [r["recovery_time_s"] for r in rows]}
    return out


def main():
    t0 = time.time()
    results = {}
    for name, fn in (("W1", w1), ("W2", w2), ("W3", w3), ("W4", w4), ("W5", w5), ("W6", w6), ("W7", w7)):
        t = time.time(); results[name] = fn(); results[name]["seconds"] = round(time.time() - t, 2)
        print(name, "PASS" if results[name]["passed"] else "FAIL", f"({results[name]['seconds']} s)",
              results[name].get("clauses", ""), flush=True)
    d1 = W.d1(CODE / "appW" / "troubleshooting-rows.json"); d2 = W.d2(CFG); s1r = s1()
    failed = [k for k, v in results.items() if not v["passed"]]
    rep = {"appendix": "W", "declared": 7, "passed": [k for k in results if k not in failed], "failed": failed,
           "python": platform.python_version(), "pyyaml": yaml.__version__, "seconds": round(time.time() - t0, 1),
           "results": results, "D1": d1, "D2": d2, "S1": s1r}
    OUT.mkdir(exist_ok=True)
    (OUT / "report.json").write_text(json.dumps(rep, indent=1, ensure_ascii=False, default=str))
    s = results["W2"]["summary"]
    for k, v in s.items():
        print(" ", k, v["config"], f"recovered {v['recovered']}/{v['of']}", "t_rec", v["recovery_time_min"], "-", v["recovery_time_max"],
              f"last60 {v['last60_goodput_mean']:.1f}", f"db_in {v['db_arrivals_last60_mean']:.1f}")
    print("D1", d1["categories"], "unmapped", d1["unmapped"]); print("D2 by class", d2["by_class"])
    for k, v in s1r.items():
        print("S1", k, "recovered", v["recovered"], "/10; recovery times", v["recovery_times"])
    print("failed:", failed, "seconds", rep["seconds"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
