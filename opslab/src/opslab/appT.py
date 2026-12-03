"""Appendix T runner: the 8 declared checks (04-code/appT/DECLARED.md). Writes ../appT/report.json. Simulated; nothing touches
real infrastructure and no query is run against any real engine."""
from __future__ import annotations

import ast
import json
import math
import random
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import cookbook_t as C
from . import platform30 as P

OUT = Path(__file__).resolve().parents[2].parent / "appT"
RESULTS: dict[str, dict] = {}


def check(cid, passed, detail, **vals): RESULTS[cid] = {"passed": bool(passed), "detail": detail, **vals}


def parse_ok(q: str) -> bool:
    import promql_parser
    try: promql_parser.parse(q); return True
    except Exception: return False


def t1():
    qs = [q.query for q in C.PROMQL] + C.alert_rule_exprs()
    bad_good = [q for q in qs if not parse_ok(q)]
    bad_mal = [q for q in C.MALFORMED_PROMQL if parse_ok(q)]
    import promql_parser, importlib.metadata as md
    check("T1", not bad_good and not bad_mal and len(qs) > 0, "all cookbook and rule-file PromQL parses; all 6 malformed variants fail",
          parsed=len(qs), cookbook=len(C.PROMQL), rule_exprs=len(C.alert_rule_exprs()), parse_failures=bad_good, malformed_accepted=bad_mal, parser="promql-parser " + md.version("promql-parser"))


def _win(samples, rs, re_): return [(t, v) for t, v in samples if rs < t <= re_]


def t2():
    steady = [(15.0 * k, 30.0 * k) for k in range(1, 21)]
    reset = [(15.0 * k, 30.0 * k if k <= 10 else 30.0 * (k - 10)) for k in range(1, 21)]
    starts = [(15.0 * k, 30.0 * (k - 10)) for k in range(11, 21)]
    want = {"steady": (2.0, 600.0), "reset": (2.0, 600.0), "starts_inside": (0.95, 285.0)}
    got = {}
    for name, s in (("steady", steady), ("reset", reset), ("starts_inside", starts)):
        w = _win(s, 0, 300); r = C.ref_rate(w, 0, 300); inc = C.ref_rate(w, 0, 300, is_rate=False)
        got[name] = (r, inc)
    ok = all(abs(got[k][0] - want[k][0]) < 1e-9 and abs(got[k][1] - want[k][1]) < 1e-9 and abs(got[k][1] - got[k][0] * 300) < 1e-9 for k in want)
    check("T2", ok, "reference rate/increase equal hand-computed 2.0/600, 2.0/600, 0.95/285 within 1e-9; increase = rate x range", got={k: [round(x, 9) for x in v] for k, v in got.items()})


def t3():
    b = [(0.1, 20.0), (0.5, 80.0), (1.0, 95.0), (math.inf, 100.0)]
    q = {p: C.ref_quantile(p, b) for p in (0.9, 0.95, 0.99)}
    no_obs = C.ref_quantile(0.5, [(1.0, 0.0), (math.inf, 0.0)]); no_inf = C.ref_quantile(0.5, [(1.0, 5.0), (2.0, 9.0)])
    rng = random.Random(f"{P.SEED}-T3"); fx = C.skewed_fixture(rng)
    ok = (abs(q[0.9] - 0.8333333333) < 1e-7 and abs(q[0.95] - 1.0) < 1e-12 and abs(q[0.99] - 1.0) < 1e-12 and math.isnan(no_obs) and math.isnan(no_inf)
          and fx["err_pooled"] < fx["err_mean"])
    check("T3", ok, "quantiles 0.8333333/1/1; NaN cases; pooled quantile closer to the truth than the mean of per-instance quantiles",
          quantiles={str(k): round(v, 7) for k, v in q.items()}, skewed={k: (round(v, 4) if isinstance(v, float) else {a: round(c, 4) for a, c in v.items()}) for k, v in fx.items()})


def t4():
    rows = {(s, b, w): C.budget_consumed(b, w) for s, b, w, _ in C.WORKBOOK_ROWS}
    thr = {b: C.threshold_ratio(b, 0.999) for _, b, _, _ in C.WORKBOOK_ROWS}
    ok = all(abs(v - e) < 1e-12 for v, e in zip(rows.values(), (0.02, 0.05, 0.10))) and all(abs(thr[b] - e) < 1e-12 for b, e in zip((14.4, 6, 1), (0.0144, 0.006, 0.001)))
    check("T4", ok, "Table 5-8 budgets 2%, 5%, 10%; thresholds 0.0144, 0.006, 0.001 at 99.9%", consumed={f"{b}x/{w}h": round(v, 6) for (s, b, w), v in rows.items()}, thresholds={str(k): round(v, 6) for k, v in thr.items()})


def t5():
    thr = C.threshold_ratio(14.4, 0.999)
    sim = C.simulate_incident(0.0005, 0.02, 120, 45, 300); ana = C.analytic_first_fire(0.0005, 0.02, 120)
    outage = C.simulate_incident(0.0005, 1.0, 120, 10, 300)
    def closed(level): return 60 * (1 - thr / level) + 1
    ok = (abs(sim["first_fire"] - ana) <= 1 and sim["minutes_after_recovery_both"] <= 6 and outage["minutes_after_recovery_both"] <= 6
          and abs(sim["minutes_after_recovery_long_only"] - closed(0.02)) <= 2 and abs(outage["minutes_after_recovery_long_only"] - closed(1.0)) <= 2)
    check("T5", ok, "(amended) first fire within 1 min of analytic; two-window rule clears within 6 min; long window alone within 2 min of 60(1-thr/level)+1",
          sim=sim, analytic_first_fire=ana, full_outage_10min=outage, closed_form_dwell_min={"0.02": round(closed(0.02), 2), "1.0": round(closed(1.0), 2)})


def t6():
    g = [q for q in C.LOGQL + C.TRACEQL if C.lint(q)]
    mal = [q for q in C.MALFORMED_LANG if not (C.lint_logql(q) or C.lint_traceql(q))]
    check("T6", not g and not mal and len(C.LOGQL + C.TRACEQL) > 0, "all LogQL and TraceQL cookbook queries pass the structural lint; all 6 malformed variants fail",
          linted=len(C.LOGQL) + len(C.TRACEQL), logql=len(C.LOGQL), traceql=len(C.TRACEQL), lint_failures=[(q.id, C.lint(q)) for q in g], malformed_accepted=mal)


def t7():
    total = sum(C.series(m) for m in C.CATALOGUE); errs = C.validate_catalogue(C.CATALOGUE)
    bad = C.CATALOGUE + [C.Metric("kestrel_proposals_by_id_total", "counter", (("proposal_id", 50_000),))]
    errs_bad = C.validate_catalogue(bad)
    ok = total <= C.SERIES_BUDGET and not errs and any("unbounded label proposal_id" in e for e in errs_bad)
    check("T7", ok, "catalogue under 20,000 series; an unbounded proposal_id label is refused", total_series=total, per_metric={m.name: C.series(m) for m in C.CATALOGUE}, bad_errors=errs_bad)


def t8():
    banned = {"socket", "subprocess", "urllib", "http", "requests"}; found = {}
    for mod in (C, sys.modules[__name__]):
        tree = ast.parse(Path(mod.__file__).read_text())
        imp = {n.names[0].name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import)} | {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
        found[mod.__name__] = sorted(imp & banned)
    check("T8", not any(found.values()), "no network or process library imported by cookbook_t or appT", banned_imports=found)


def run_all():
    t0 = time.time(); RESULTS.clear()
    for f in (t1, t2, t3, t4, t5, t6, t7, t8): f()
    return {"appendix": "T", "seed": P.SEED, "declared": 8, "passed": sorted(k for k, v in RESULTS.items() if v["passed"]),
            "failed": sorted(k for k, v in RESULTS.items() if not v["passed"]), "results": RESULTS,
            "generated": datetime.now(timezone(timedelta(hours=5, minutes=30))).strftime("%Y-%m-%d %H:%M:%S IST"), "cpu_s": round(time.time() - t0, 2)}


def main():
    rep = run_all(); OUT.mkdir(exist_ok=True)
    (OUT / "report.json").write_text(json.dumps(rep, indent=1, default=str))
    for k, v in rep["results"].items(): print(k, "PASS" if v["passed"] else "FAIL", "-", v["detail"])
    print("passed", len(rep["passed"]), "failed", rep["failed"])
    return 0 if not rep["failed"] else 1


if __name__ == "__main__":
    sys.exit(main())
