"""Chapter 19 post-hoc analyses (labelled post-hoc everywhere; written after the first run, 16 November 2026).
Read the post-hoc run 2 rows (report-run2.json); no cluster calls.
PH1 time-based availability (probe every 5 minutes) against the per-incident SLI.
PH2 an accuracy alert that waits for evidence: fire when the Wilson 95% upper bound of trailing 7-day graded accuracy is
    below 0.80 on two consecutive evaluations; and the harm objective the baseline would have met.
PH3 a single-category drift test: one-sided binomial on the trailing 7-day share of dependency-timeout diagnoses against
    the days 0-119 share, p < 0.001 on two consecutive days."""
from __future__ import annotations

import json
import math
from pathlib import Path

from . import slo19 as S

OUT = Path(__file__).resolve().parents[3] / "ch19"


def wilson_upper(k, n, z=1.96):
    if n == 0:
        return 1.0
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    r = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (c + r) / d


def binom_cdf(k, n, p):
    return sum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(k + 1))


def main():
    rep = json.loads((OUT / "report-run2.json").read_text())
    rows = rep["first"]["rows"]
    # PH1
    down_h = sum(h for _, _, h in S.OUTAGES)
    tb = []
    for e in range(27, S.DAYS):
        dh = sum(h for d, _, h in S.OUTAGES if e - 27 <= d <= e)
        tb.append({"end": e, "time_availability": round(1 - dh / (28 * 24), 4)})
    per_inc = {w["end"]: w["availability"] for w in rep["first"]["windows"]}
    ph1 = {"outage_hours": down_h, "incidents_during_outages": sum(1 for r in rows if r.get("diag") is None),
           "min_time_availability": min(x["time_availability"] for x in tb),
           "windows_time_breach": [x["end"] for x in tb if x["time_availability"] < 0.99],
           "per_incident_in_those_windows": sorted({per_inc[x["end"]] for x in tb if x["time_availability"] < 0.99})}
    # PH2
    fires, series = [], []
    for d in range(7, S.DAYS):
        g = [r for r in rows if d - 6 <= r["day"] <= d and r.get("graded") and r.get("diag") is not None and r["grade_day"] <= d + 1]
        k = sum(r["correct"] for r in g)
        series.append({"day": d, "n": len(g), "acc": round(k / len(g), 4) if g else None, "upper": round(wilson_upper(k, len(g)), 4)})
    f2 = [series[i]["day"] for i in range(1, len(series)) if series[i]["upper"] < 0.80 and series[i - 1]["upper"] < 0.80]
    # 14-day variant
    s14 = []
    for d in range(14, S.DAYS):
        g = [r for r in rows if d - 13 <= r["day"] <= d and r.get("graded") and r.get("diag") is not None and r["grade_day"] <= d + 1]
        k = sum(r["correct"] for r in g)
        s14.append({"day": d, "n": len(g), "upper": round(wilson_upper(k, len(g)), 4)})
    f14 = [s14[i]["day"] for i in range(1, len(s14)) if s14[i]["upper"] < 0.80 and s14[i - 1]["upper"] < 0.80]
    base_w = [w for w in rep["first"]["windows"] if w["end"] <= 119]
    ph2 = {"wilson7_fires": f2, "wilson7_first_after_change": next((d for d in f2 if d >= 120), None),
           "wilson7_before_change": [d for d in f2 if d < 120], "wilson14_fires": f14,
           "wilson14_first_after_change": next((d for d in f14 if d >= 120), None), "wilson14_before_change": [d for d in f14 if d < 120],
           "baseline_wrong_actions_max": max(w["wrong_actions"] for w in base_w),
           "baseline_wrong_actions_median": sorted(w["wrong_actions"] for w in base_w)[len(base_w) // 2],
           "after_wrong_actions_max": max(w["wrong_actions"] for w in rep["first"]["windows"] if w["end"] >= 148)}
    # PH3
    base = [r for r in rows if r["day"] < S.CHANGE_DAY and r.get("diag")]
    p0 = sum(r["diag"] == "dependency-timeout" for r in base) / len(base)
    s3 = []
    for d in range(7, S.DAYS):
        w = [r for r in rows if d - 6 <= r["day"] <= d and r.get("diag")]
        k = sum(r["diag"] == "dependency-timeout" for r in w)
        s3.append({"day": d, "n": len(w), "k": k, "p": binom_cdf(k, len(w), p0)})
    f3 = [s3[i]["day"] for i in range(1, len(s3)) if s3[i]["p"] < 0.001 and s3[i - 1]["p"] < 0.001]
    ph3 = {"baseline_share": round(p0, 4), "fires": f3, "first_after_change": next((d for d in f3 if d >= 120), None),
           "before_change": [d for d in f3 if d < 120], "first_zero_day": next((x["day"] for x in s3 if x["day"] >= 120 and x["k"] == 0), None)}
    # PH3b: the version a team could run without knowing which category will move: one two-sided binomial test per
    # diagnosis category (nine), threshold 0.001/9, two consecutive days, windows of 7, 10 and 14 days.
    cats = sorted({r["diag"] for r in base})
    ph3b = {}
    for W in (7, 10, 14):
        fires = []
        for c in cats:
            pc = sum(r["diag"] == c for r in base) / len(base)
            prev = False
            for d in range(W, S.DAYS):
                w = [r for r in rows if d - W + 1 <= r["day"] <= d and r.get("diag")]
                k = sum(r["diag"] == c for r in w)
                lo = binom_cdf(k, len(w), pc)
                hi = 1 - binom_cdf(k - 1, len(w), pc) if k > 0 else 1.0
                now = min(lo, hi) < 0.001 / len(cats)
                if now and prev:
                    fires.append((d, c))
                prev = now
        fires.sort()
        ph3b[f"window_{W}"] = {"first_after_change": next((f for f in fires if f[0] >= 120), None), "before_change": [f for f in fires if f[0] < 120]}
    ph3["nine_tests"] = ph3b
    ph3["min_p_7day_after_change"] = min(x["p"] for x in s3 if x["day"] >= 120)
    out = {"label": "post-hoc, written after the first run", "PH1": ph1, "PH2": ph2, "PH3": ph3}
    (OUT / "posthoc.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1)[:3000])


if __name__ == "__main__":
    main()
