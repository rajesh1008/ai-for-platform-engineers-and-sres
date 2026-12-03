"""Chapter 11, step D: canary analysis with seasonality.

DETERMINISTIC and SYNTHETIC (seed 2026). Per-minute traffic with a daily cycle and an evening peak,
when the fleet's error rate rises on its own. The canary takes 5% of traffic for 30 minutes.
Two methods: (i) before/after, canary window against the fleet's previous 30 minutes; (ii) canary
against the concurrent control (the rest of the fleet in the same minutes), with a two-proportion
test on errors and a Mann-Whitney test on latency samples, and a hold when the canary has too few
requests for the error test to see the effect it is meant to catch.
"""
from __future__ import annotations

import math
import random

SEED = 2026
SHARE = 0.05
WINDOW = 30


def fleet_rpm(minute_of_day):
    h = minute_of_day / 60
    day = 0.55 + 0.45 * math.sin(math.pi * (h - 7) / 12) if 7 <= h <= 19 else 0.1
    peak = 0.9 * math.exp(-((h - 20.5) ** 2) / (2 * 0.9 ** 2))
    return 12000 * max(0.012, day + peak)


def fleet_err(minute_of_day):
    """Error rate rises with the evening peak (retries from a payment partner that throttles)."""
    h = minute_of_day / 60
    return 0.004 + 0.007 * math.exp(-((h - 20.5) ** 2) / (2 * 0.6 ** 2))


def _norm_sf(z):
    return 0.5 * math.erfc(z / math.sqrt(2))


def two_prop(e1, n1, e0, n0):
    """One-sided: is the canary's error rate higher than control's?"""
    p = (e1 + e0) / (n1 + n0)
    se = math.sqrt(max(p * (1 - p) * (1 / n1 + 1 / n0), 1e-18))
    z = (e1 / n1 - e0 / n0) / se
    return z, _norm_sf(z)


def mann_whitney_greater(a, b):
    """One-sided Mann-Whitney U (normal approximation, ties averaged): is a stochastically larger?"""
    allv = sorted([(v, 0) for v in a] + [(v, 1) for v in b])
    ranks = [0.0] * len(allv)
    i = 0
    while i < len(allv):
        j = i
        while j + 1 < len(allv) and allv[j + 1][0] == allv[i][0]:
            j += 1
        for k in range(i, j + 1):
            ranks[k] = (i + j) / 2 + 1
        i = j + 1
    ra = sum(r for r, (_, g) in zip(ranks, allv) if g == 0)
    n1, n2 = len(a), len(b)
    u = ra - n1 * (n1 + 1) / 2
    mu = n1 * n2 / 2
    sd = math.sqrt(n1 * n2 * (n1 + n2 + 1) / 12)
    z = (u - mu) / sd
    return z, _norm_sf(z)


def latency_sample(rng, n, slow=1.0, minute_of_day=0):
    load = 1 + 0.25 * fleet_rpm(minute_of_day) / 12000
    return [rng.lognormvariate(math.log(80 * load * slow), 0.45) for _ in range(n)]


def canary_case(cid, kind, start, rng):
    """kind: good, bad-error, bad-latency. Returns per-minute counts for canary and control, and the
    fleet's previous 30 minutes for method (i)."""
    err_mult = 2.2 if kind == "bad-error" else 1.0
    slow = 1.30 if kind == "bad-latency" else 1.0
    rows, before = [], []
    for m in range(start - WINDOW, start + WINDOW):
        mod = m % 1440
        rpm = fleet_rpm(mod)
        er = fleet_err(mod)
        if m < start:
            n = int(rng.gauss(rpm, math.sqrt(rpm)))
            before.append({"n": n, "e": _binom(rng, n, er), "lat": latency_sample(rng, 40, 1.0, mod)})
            continue
        nc = max(0, int(rng.gauss(rpm * SHARE, math.sqrt(rpm * SHARE))))
        n0 = max(0, int(rng.gauss(rpm * (1 - SHARE), math.sqrt(rpm))))
        rows.append({"nc": nc, "ec": _binom(rng, nc, min(1, er * err_mult)), "n0": n0, "e0": _binom(rng, n0, er),
                     "latc": latency_sample(rng, min(nc, 20), slow, mod), "lat0": latency_sample(rng, 40, 1.0, mod)})
    return {"id": cid, "kind": kind, "start": start, "rows": rows, "before": before}


def _binom(rng, n, p):
    if n <= 0:
        return 0
    if n * p < 30:
        # Poisson approximation by inversion
        L, k, prod = math.exp(-n * p), 0, rng.random()
        while prod > L:
            k += 1
            prod *= rng.random()
        return min(k, n)
    return max(0, min(n, int(round(rng.gauss(n * p, math.sqrt(n * p * (1 - p)))))))


ALPHA = 0.01
MIN_LAT_RATIO = 1.10      # practical significance: p99-ish shift we care about
MIN_ERR_RATIO = 1.5


def method_before_after(c):
    nb = sum(r["n"] for r in c["before"])
    eb = sum(r["e"] for r in c["before"])
    nc = sum(r["nc"] for r in c["rows"])
    ec = sum(r["ec"] for r in c["rows"])
    latb = [x for r in c["before"] for x in r["lat"]]
    latc = [x for r in c["rows"] for x in r["latc"]]
    _, pe = two_prop(ec, max(nc, 1), eb, max(nb, 1))
    _, pl = mann_whitney_greater(latc, latb)
    if pe < ALPHA or (pl < ALPHA and _p99(latc) > MIN_LAT_RATIO * _p99(latb)):
        return "rollback"
    return "promote"


def _p99(xs):
    s = sorted(xs)
    return s[min(len(s) - 1, int(0.99 * len(s)))] if s else 0.0


def method_concurrent(c, min_expected_errors=10):
    nc = sum(r["nc"] for r in c["rows"])
    ec = sum(r["ec"] for r in c["rows"])
    n0 = sum(r["n0"] for r in c["rows"])
    e0 = sum(r["e0"] for r in c["rows"])
    base = e0 / max(n0, 1)
    latc = [x for r in c["rows"] for x in r["latc"]]
    lat0 = [x for r in c["rows"] for x in r["lat0"]]
    # Power guard: if a doubling of the error rate would add fewer than 10 errors in the window, or the
    # latency sample is under 200, the test cannot tell good from bad. Hold, and say why.
    if nc * base < min_expected_errors or len(latc) < 200:
        return "hold", {"canary_requests": nc, "expected_errors_at_baseline": round(nc * base, 2), "latency_samples": len(latc)}
    ze, pe = two_prop(ec, nc, e0, n0)
    zl, pl = mann_whitney_greater(latc, lat0)
    err_bad = pe < ALPHA and (ec / nc) > MIN_ERR_RATIO * base
    lat_bad = pl < ALPHA and _p99(latc) > MIN_LAT_RATIO * _p99(lat0)
    info = {"p_err": round(pe, 5), "p_lat": round(pl, 5), "err_ratio": round((ec / nc) / max(base, 1e-9), 2),
            "p99_ratio": round(_p99(latc) / max(_p99(lat0), 1e-9), 2)}
    return ("rollback" if err_bad or lat_bad else "promote"), info


PEAK_START = int(20.5 * 60) - 20


def cases(seed=SEED):
    rng = random.Random(seed)
    out = []
    day_starts = [rng.randint(10 * 60, 17 * 60) for _ in range(60)]
    k = 0
    for i in range(12):                      # 12 good canaries starting at a quiet daytime minute
        out.append(canary_case(f"G{i+1:02d}", "good", day_starts[k], rng)); k += 1
    for i in range(12):                      # 12 good canaries starting 20 minutes before the evening peak
        out.append(canary_case(f"P{i+1:02d}", "good", PEAK_START + rng.randint(-3, 3), rng))
    for i in range(12):
        out.append(canary_case(f"E{i+1:02d}", "bad-error", rng.choice([day_starts[k], PEAK_START]), rng)); k += 1
    for i in range(12):
        out.append(canary_case(f"L{i+1:02d}", "bad-latency", rng.choice([day_starts[k], PEAK_START]), rng)); k += 1
    for i, kind in enumerate(["good", "good", "good", "bad-error", "bad-error", "bad-latency"]):
        out.append(canary_case(f"N{i+1:02d}", kind, rng.randint(2 * 60, 4 * 60), rng))   # night, low traffic
    return out


def evaluate(seed=SEED):
    rows = []
    for c in cases(seed):
        ba = method_before_after(c)
        cc, info = method_concurrent(c)
        rows.append({"id": c["id"], "kind": c["kind"], "start_min": c["start"],
                     "canary_requests": sum(r["nc"] for r in c["rows"]), "before_after": ba, "concurrent": cc, "info": info})
    main = [r for r in rows if not r["id"].startswith("N")]
    night = [r for r in rows if r["id"].startswith("N")]
    bad = [r for r in main if r["kind"] != "good"]
    good = [r for r in main if r["kind"] == "good"]
    peak_good = [r for r in good if r["id"].startswith("P")]
    s = {m: {"bad_promoted": sum(r[m] == "promote" for r in bad), "good_rolled_back": sum(r[m] == "rollback" for r in good),
             "peak_good_rolled_back": sum(r[m] == "rollback" for r in peak_good),
             "held": sum(r[m] == "hold" for r in main),
             "night": {r["id"]: r[m] for r in night}} for m in ("before_after", "concurrent")}
    return {"rows": rows, "summary": s}
