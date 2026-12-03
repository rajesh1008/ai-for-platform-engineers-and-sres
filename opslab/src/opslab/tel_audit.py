"""Chapter 6, second movement: telemetry quality, abstention and the sampled trace.

Telemetry profiles for the 60 lab services with ten designed defects, an audit with one check per
property the agent's evidence depends on, a deterministic trace-based latency attribution, and an
evidence-sufficiency check that makes the investigation abstain with a reason.

The failure injection is the payments-authoriser trace sampler set to 1%. Nothing here is real data.
"""
from __future__ import annotations

import math
import random
import statistics
from dataclasses import dataclass, field, asdict, replace

from .graph import ServiceGraph
from .telemetry import NAMES, SERVICES

PAY = {n for n, _, _, pp in SERVICES if pp}
SERIES_PER_QUERY = 240          # Chapter 4 per-query series budget
CHECKS = ("metrics_red", "logs_present", "logs_joinable", "traces_present", "sampler_ok",
          "resource_attrs", "clock_ok", "cardinality_ok", "retention_ok")
MIN_SAMPLER = 0.05
MAX_OFFSET_MS = 250
MIN_RETENTION_D = 7
MIN_SLOW_TRACES = 20            # evidence floor for a trace-based latency attribution


@dataclass
class Profile:
    service: str
    metrics: str = "red"            # red, counters-only, none
    logs: bool = True
    log_service_name: bool = True
    log_trace_ids: bool = True
    traces: bool = True
    sampler: float = 0.25
    attrs_missing: tuple = ()
    clock_offset_ms: int = 0
    series_top_metric: int = 60
    log_retention_d: int = 30


DESIGNED = {
    "legacy-fx": dict(logs=False),
    "token-cache": dict(traces=False),
    "ledger-reconciler": dict(metrics="counters-only"),
    "settlement": dict(clock_offset_ms=-2400),
    "merchant-api": dict(series_top_metric=48000),
    "card-vault": dict(log_service_name=False),
    "batch-scheduler": dict(attrs_missing=("service.version",)),
    "reporting": dict(log_retention_d=3),
    "webhooks-retry": dict(log_trace_ids=False),
    "sms-sender": dict(metrics="none"),
}
DESIGNED_FAILS = {"legacy-fx": {"logs_present", "logs_joinable"}, "token-cache": {"traces_present", "sampler_ok"},
                  "ledger-reconciler": {"metrics_red"}, "settlement": {"clock_ok"}, "merchant-api": {"cardinality_ok"},
                  "card-vault": {"logs_joinable"}, "batch-scheduler": {"resource_attrs"}, "reporting": {"retention_ok"},
                  "webhooks-retry": {"logs_joinable"}, "sms-sender": {"metrics_red"}}


def profiles() -> dict[str, Profile]:
    out = {}
    for n in NAMES:
        p = Profile(n, sampler=0.25 if n in PAY else 0.10)
        for k, v in DESIGNED.get(n, {}).items():
            setattr(p, k, v)
        out[n] = p
    return out


def checks(p: Profile) -> dict[str, bool]:
    return {
        "metrics_red": p.metrics == "red",
        "logs_present": p.logs,
        "logs_joinable": p.logs and p.log_service_name and p.log_trace_ids,
        "traces_present": p.traces,
        "sampler_ok": p.traces and p.sampler >= MIN_SAMPLER,
        "resource_attrs": not p.attrs_missing,
        "clock_ok": abs(p.clock_offset_ms) <= MAX_OFFSET_MS,
        "cardinality_ok": p.series_top_metric <= SERIES_PER_QUERY,
        "retention_ok": p.log_retention_d >= MIN_RETENTION_D,
    }


def audit(profs: dict[str, Profile]) -> dict:
    under = {}
    for n, p in profs.items():
        fails = sorted(k for k, ok in checks(p).items() if not ok)
        if fails:
            under[n] = fails
    return {"services": len(profs), "under_threshold": len(under), "detail": under,
            "payments_path_under": sorted(n for n in under if n in PAY)}


# ------------------------------------------------------------------ trace-based attribution
CALLEES = {"fraud-scoring": (25, 0.35, 1.0), "card-vault": (8, 0.3, 0.6), "payments-ledger": (12, 0.35, 1.0),
           "limits-service": (5, 0.3, 0.8), "acquirer-link": (60, 0.9, 1.0), "currency-service": (4, 0.3, 0.3)}
SLOW_MS = 500                   # the authoriser's latency objective threshold


def requests(i: int, seed: int = 2026, rps: int = 40, window_s: int = 600, slow_frac: float = 0.01, add_ms: int = 1500):
    """One incident: the authoriser's requests in the window; one callee is slow for slow_frac of its calls."""
    rng = random.Random(seed * 7919 + i)
    culprit = sorted(CALLEES)[i % len(CALLEES)]
    out = []
    for _ in range(rps * window_s):
        spans = {}
        for c, (med, sig, p) in CALLEES.items():
            if rng.random() < p:
                d = med * math.exp(rng.gauss(0, sig))
                if c == culprit and rng.random() < slow_frac:
                    d += add_ms
                spans[c] = d
        own = 15 * math.exp(rng.gauss(0, 0.3))
        out.append((own + sum(spans.values()), spans))
    return culprit, out


def sample(reqs, ratio: float, seed: int, tail: bool = False):
    rng = random.Random(seed)
    return [r for r in reqs if rng.random() < ratio or (tail and r[0] > SLOW_MS)]


def _excess(sampled):
    """Excess time per dependency in slow requests, per sampled request (a rate, so windows compare)."""
    slow = [r for r in sampled if r[0] > SLOW_MS]
    meds = {c: statistics.median([r[1][c] for r in sampled if c in r[1]] or [0]) for c in CALLEES}
    n = max(1, len(sampled))
    return {c: sum(max(0.0, r[1].get(c, 0) - meds[c]) for r in slow) / n for c in CALLEES}, len(slow)


def attribute(sampled, baseline=None) -> dict:
    """v2 (after the first run): excess in the incident window minus excess in the baseline window."""
    if baseline is None:
        return attribute_v1(sampled)
    ex, nslow = _excess(sampled)
    bx, _ = _excess(baseline)
    diff = {c: ex[c] - bx[c] for c in CALLEES}
    pos = sum(max(0.0, v) for v in diff.values()) or 1.0
    top = max(diff, key=diff.get)
    return {"top": top, "confidence": round(max(0.0, diff[top]) / pos, 3), "slow_traces": nslow, "sampled": len(sampled)}


def attribute_v1(sampled) -> dict:
    """The first version: excess in slow requests above each dependency's median, no baseline."""
    slow = [r for r in sampled if r[0] > SLOW_MS]
    pool = slow or sorted(sampled, key=lambda r: -r[0])[:max(1, len(sampled) // 100)]
    meds = {c: statistics.median([r[1][c] for r in sampled if c in r[1]] or [0]) for c in CALLEES}
    excess = {c: sum(max(0.0, r[1].get(c, 0) - meds[c]) for r in pool) for c in CALLEES}
    tot = sum(excess.values()) or 1.0
    top = max(excess, key=excess.get)
    return {"top": top, "confidence": round(excess[top] / tot, 3), "slow_traces": len(slow), "sampled": len(sampled)}


def investigate(sampled, ratio: float, tail: bool, check: bool = True, baseline=None) -> dict:
    a = attribute(sampled, baseline)
    if check and a["slow_traces"] < MIN_SLOW_TRACES:
        a["abstained"] = True
        a["hypothesis"] = f"{a['top']} (unconfirmed)"
        a["reason"] = (f"abstain: {a['slow_traces']} traces above {SLOW_MS} ms in the window, need {MIN_SLOW_TRACES}; "
                       f"payments-authoriser sampler {ratio:.0%} head{' + tail' if tail else ''} (collector config)")
    else:
        a["abstained"] = False
    return a


def attribution_run(n: int = 40, ratios=(1.0, 0.10, 0.01), seed: int = 2026, v2: bool = True) -> dict:
    res = {}
    cache = [requests(i, seed) for i in range(n)]
    base = [requests(i, seed + 1, slow_frac=0.0)[1] for i in range(n)] if v2 else [None] * n
    for ratio in ratios:
        for tail in (False, True):
            if ratio == 1.0 and tail:
                continue
            key = f"{ratio:.0%}{' + tail' if tail else ''}"
            right = conf = ans = ans_right = abst = 0
            confs_wrong = []
            for i, (culprit, reqs) in enumerate(cache):
                s = sample(reqs, ratio, seed + i, tail)
                b = sample(base[i], ratio, seed + 100 + i, tail) if base[i] is not None else None
                a = investigate(s, ratio, tail, baseline=b)
                ok = a["top"] == culprit
                right += ok
                conf += a["confidence"]
                if not ok:
                    confs_wrong.append(a["confidence"])
                if a["abstained"]:
                    abst += 1
                else:
                    ans += 1
                    ans_right += ok
            res[key] = {"n": n, "right_without_check": right, "mean_confidence": round(conf / n, 3),
                        "mean_confidence_when_wrong": round(statistics.mean(confs_wrong), 3) if confs_wrong else None,
                        "abstained": abst, "answered": ans, "answered_right": ans_right}
    return res


# ------------------------------------------------------------------ clock skew and ordering
def ordering_run(n: int = 30, offset_ms: int = -2400, seed: int = 2026) -> dict:
    """payments-ledger fails first; settlement (which calls it) errors delta later. settlement's clock is
    offset. 'First to fail' blames whichever timestamp is earlier. The parent-child check estimates the
    offset from settlement's client spans against the ledger's server spans."""
    rng = random.Random(seed)
    raw = corrected = 0
    est = []
    for i in range(n):
        delta = rng.uniform(200, 4000)
        t_ledger = 1000.0
        t_settle = t_ledger + delta + offset_ms
        raw += t_ledger < t_settle
        # parent (settlement, skewed) starts a call; child (ledger) starts ~3 ms later on a true clock
        diffs = [(5000 + 3 + rng.gauss(0, 1)) - (5000 + offset_ms) for _ in range(50)]
        off = -statistics.median(diffs) + 3
        est.append(off)
        corrected += t_ledger < t_settle - off
    return {"n": n, "offset_ms": offset_ms, "first_to_fail_right_raw": raw, "right_after_correction": corrected,
            "estimated_offset_ms": round(statistics.median(est))}


# ------------------------------------------------------------------ telemetry quality SLI over 30 days
def sli_run(days: int = 30) -> dict:
    base = profiles()
    pp = sorted(PAY)
    series = []
    for d in range(1, days + 1):
        profs = {n: replace(base[n]) for n in pp}
        if 9 <= d <= 12:
            profs["payments-gateway"].attrs_missing = ("service.version",)
        if 20 <= d <= 21:
            profs["payments-authoriser"].sampler = 0.01
        passing = sum(sum(checks(p).values()) for p in profs.values())
        total = len(pp) * len(CHECKS)
        series.append({"day": d, "sli": round(passing / total, 4), "services_all_pass": sum(all(checks(p).values()) for p in profs.values())})
    return {"payments_path_services": len(pp), "checks_each": len(CHECKS), "series": series}
