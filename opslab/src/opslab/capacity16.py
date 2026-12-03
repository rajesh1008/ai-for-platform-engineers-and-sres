"""Chapter 16, first movement: the capacity agent's series, forecasters, recommendation rule and records.

Declared in 04-code/ch16/DECLARED.md (20:01 IST, amended 20:02 IST, both before this file was written).
Synthetic demand, seed 2026: three years of daily peak demand (cores) for eight services."""
from __future__ import annotations

import math
from datetime import date, timedelta

import numpy as np

DAY0 = date(2024, 11, 1)
N_DAYS = 1095
TRAIN_END = 730          # training years: days 0..729; backtest: 730..1094
POOL = (365, 730)        # F2 residual pool year
POOL_START = 395         # first month start with 392 days of history (1 December 2025)
EVENT = ("catalogue-api", 930, 3, 2.2)
QS = [0.5, 0.8, 0.9, 0.95, 0.99]
TIER_Q = {1: 0.99, 2: 0.95, 3: 0.9}

# name, tier, base cores, growth per year, weekend factor, black-friday factor, month-end factor, noise sd
SERVICES = [
    ("checkout-web", 2, 120, 0.22, 1.15, 3.0, 1.0, 0.06),
    ("payments-authoriser", 1, 90, 0.18, 1.05, 2.0, 1.0, 0.04),
    ("search-api", 3, 160, 0.30, 1.10, 2.2, 1.0, 0.08),
    ("catalogue-api", 3, 70, 0.12, 1.08, 1.8, 1.0, 0.07),
    ("auth-api", 1, 60, 0.10, 0.90, 1.3, 1.0, 0.04),
    ("payments-ledger", 1, 50, 0.08, 0.85, 1.2, 1.6, 0.05),
    ("reporting-batch", 3, 40, 0.05, 0.80, 1.0, 2.4, 0.12),
    ("notifications", 2, 30, 0.15, 1.00, 1.5, 1.0, 0.09),
]
NAMES = [s[0] for s in SERVICES]
TIER = {s[0]: s[1] for s in SERVICES}


def day_date(d):
    return DAY0 + timedelta(days=int(d))


def black_friday(year):
    nov1 = date(year, 11, 1)
    first_thu = nov1 + timedelta(days=(3 - nov1.weekday()) % 7)
    return first_thu + timedelta(days=22)          # fourth Thursday + 1


def bf_profile(dt):
    """Thursday 0.4, Friday 1.0, Saturday 0.7, Sunday 0.6, Cyber Monday 0.9 of the peak uplift."""
    bf = black_friday(dt.year)
    off = (dt - bf).days
    return {-1: 0.4, 0: 1.0, 1: 0.7, 2: 0.6, 3: 0.9}.get(off, 0.0)


def is_month_end(dt):
    return (dt + timedelta(days=1)).month != dt.month


def series(seed=2026, with_event=True):
    rng = np.random.default_rng(seed)
    out = {}
    for name, tier, base, g, wk, bf, me, sd in SERVICES:
        v = np.empty(N_DAYS)
        for d in range(N_DAYS):
            dt = day_date(d)
            x = base * (1 + g) ** (d / 365)
            x *= wk if dt.weekday() >= 5 else 1.0
            x *= 1 + (bf - 1) * bf_profile(dt)
            if is_month_end(dt):
                x *= me
            v[d] = x
        v *= np.exp(rng.normal(0, sd, N_DAYS) - sd * sd / 2)
        if with_event and name == EVENT[0]:
            v[EVENT[1]:EVENT[1] + EVENT[2]] *= EVENT[3]
        out[name] = v
    return out


# ---------------- forecasters ----------------

def month_origins():
    o, out = TRAIN_END, []
    while o < N_DAYS:
        out.append(o)
        dt = day_date(o)
        nxt = date(dt.year + (dt.month == 12), dt.month % 12 + 1, 1)
        o = min(N_DAYS, (nxt - DAY0).days)
    return out


def weekday_factors(h, upto):
    """Median ratio of each weekday's demand to its centred 7-day mean, over the history before `upto`."""
    x = h[:upto]
    m7 = np.convolve(x, np.ones(7) / 7, mode="same")
    r = x / m7
    wd = np.array([day_date(d).weekday() for d in range(upto)])
    ok = np.arange(upto) > 3
    ok &= np.arange(upto) < upto - 3
    return {w: float(np.median(r[(wd == w) & ok])) for w in range(7)}


def month_end_factor(h, upto):
    x = h[:upto]
    m7 = np.convolve(x, np.ones(7) / 7, mode="same")
    me = [d for d in range(4, upto - 4) if is_month_end(day_date(d))]
    return float(np.median(x[me] / m7[me])) if me else 1.0


def f1_point(h, o, d):
    """F1 weekly-naive: mean of the same weekday over the eight weeks before the origin."""
    wd = day_date(d).weekday()
    same = [t for t in range(o - 56, o) if day_date(t).weekday() == wd]
    return float(np.mean(h[same]))


def f2_point(h, o, d, W, M):
    """F2 annual-aware: last year's same weekday (lag 364), deseasonalised for month-end, scaled by the
    year-on-year ratio over the four weeks before the origin, and re-seasonalised for month-end."""
    me = lambda t: M if is_month_end(day_date(t)) else 1.0
    base = lambda t: h[t] / me(t)
    recent = np.mean([base(t) for t in range(o - 28, o)])
    lastyr = np.mean([base(t) for t in range(o - 392, o - 364)])
    return float(base(d - 364) * recent / lastyr * me(d))


def backtest(h, kind, W=None, M=None):
    """Point forecasts for every backtest day from monthly origins."""
    pts = np.zeros(N_DAYS)
    origins = month_origins()
    for i, o in enumerate(origins):
        end = origins[i + 1] if i + 1 < len(origins) else N_DAYS
        for d in range(o, end):
            pts[d] = f1_point(h, o, d) if kind == "F1" else f2_point(h, o, d, W, M)
    return pts


def f2_all(h, W, M):
    """F2 point forecasts from monthly origins, starting at the first month start with 392 days of history
    (1 December 2025, day 395), through the backtest year."""
    pts = np.full(N_DAYS, np.nan)
    o = POOL_START
    while o < N_DAYS:
        dt = day_date(o)
        nxt = min(N_DAYS, (date(dt.year + (dt.month == 12), dt.month % 12 + 1, 1) - DAY0).days)
        for d in range(o, nxt):
            pts[d] = f2_point(h, o, d, W, M)
        o = nxt
    return pts


def f2_pool(h, W, M):
    """F2's own residual ratios over days 395..729 (December 2025 to October 2026)."""
    p = f2_all(h, W, M)
    d = np.arange(POOL_START, POOL[1])
    return h[d] / p[d]


def f1_bands(h, o):
    rs = []
    for t in range(o - 56, o):
        same = [u for u in range(t - 56, t) if day_date(u).weekday() == day_date(t).weekday()]
        rs.append(h[t] / np.mean(h[same]))
    return np.array(rs)


Z = {0.5: 0.0, 0.8: 0.8416, 0.9: 1.2816, 0.95: 1.6449, 0.99: 2.3263, 0.1: -1.2816}


def forecasts(h):
    """Point and quantile forecasts for F1, F2, F3 over the backtest year."""
    W = weekday_factors(h, TRAIN_END); M = month_end_factor(h, TRAIN_END)
    p1, p2 = backtest(h, "F1"), backtest(h, "F2", W, M)
    pool = f2_pool(h, W, M)
    res = h / f2_all(h, W, M)
    q = {"F1": {}, "F2": {}, "F3": {}}
    origins = month_origins()
    for k in QS + [0.1]:
        q["F1"][k] = np.zeros(N_DAYS); q["F2"][k] = p2 * np.quantile(pool, k); q["F3"][k] = np.zeros(N_DAYS)
    for i, o in enumerate(origins):
        end = origins[i + 1] if i + 1 < len(origins) else N_DAYS
        r1 = f1_bands(h, o)
        s3 = float(np.std(res[o - 56:o]))   # F3: Gaussian fitted to F2's errors over the last eight weeks
        for k in QS + [0.1]:
            q["F1"][k][o:end] = p1[o:end] * np.quantile(r1, k)
            q["F3"][k][o:end] = p2[o:end] * (1 + Z[k] * s3)
    return {"F1": p1, "F2": p2, "F3": p2.copy()}, q, {"W": W, "M": M, "pool_n": int(len(pool))}


def mape(a, f, days):
    return float(np.mean(np.abs(a[days] - f[days]) / a[days]))


def bt_days():
    return np.arange(TRAIN_END, N_DAYS)


def bf_week(year=2026):
    bf = black_friday(year)
    return np.array([(bf - DAY0).days + k for k in range(-1, 4)])


# ---------------- recommendation records ----------------

RECORD = {"type": "object", "additionalProperties": False,
          "required": ["service", "tier", "horizon", "p50", "p90", "p99", "quantile", "quantile_rule", "capacity",
                       "cost_delta_core_days", "backtest_mape", "events", "assumptions", "signature_required"],
          "properties": {"service": {"type": "string"}, "tier": {"enum": [1, 2, 3]},
                         "horizon": {"type": "string"}, "p50": {"type": "number"}, "p90": {"type": "number"},
                         "p99": {"type": "number"}, "quantile": {"type": "number"},
                         "quantile_rule": {"type": "string"}, "capacity": {"type": "number"},
                         "cost_delta_core_days": {"type": "number"}, "backtest_mape": {"type": "number"},
                         "events": {"type": "array", "items": {"type": "string"}},
                         "assumptions": {"type": "array", "items": {"type": "string"}, "minItems": 1},
                         "signature_required": {"const": True}}}


def check_record(rec):
    import jsonschema
    try:
        jsonschema.validate(rec, RECORD)
    except jsonschema.ValidationError as e:
        return False, "schema: " + e.message[:120]
    if not rec["p50"] <= rec["p90"] <= rec["p99"]:
        return False, "band: quantiles out of order"
    if rec["quantile"] < TIER_Q[rec["tier"]]:
        return False, f"rule: tier {rec['tier']} needs q >= {TIER_Q[rec['tier']]}"
    return True, None


def replicas_for(cores, per_replica=8.0):
    return int(math.ceil(cores / per_replica))
