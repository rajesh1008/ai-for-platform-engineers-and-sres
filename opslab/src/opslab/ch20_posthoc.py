"""Chapter 20 post-hoc analyses (labelled POST-HOC: designed after reading first-run-report.json, 16 November 2026,
about 23:00 IST). Calculations on the scripted stand-in answers (provider20.answer) and a breaker simulation; no cluster.
PH1 canary designs for the alias change. PH2 breaker opening speed under the M4 brownout. PH3 how unlikely M2's 0.58
L1 slice was."""
from __future__ import annotations

import json
import math
import random
from pathlib import Path

from . import provider20 as V
from . import slo19 as S

OUT = Path(__file__).resolve().parents[3] / "ch20"


def canary_series(canary, days, change_day=45):
    out = []
    for d in days:
        m = "kestrel-large-2026-09" if d >= change_day else "kestrel-large-2026-03"
        out.append(sum(V.answer(m, c, d) == c["type"] for c in canary) / len(canary))
    return out


def first_fire(series, days, thr, run=2):
    for j in range(run - 1, len(series)):
        if all(series[j - k] < thr for k in range(run)):
            return days[j]
    return None


def PH1():
    incs = S.incidents()
    pool = [x for x in incs if x["day"] < 30]
    rng = random.Random(6)
    cfg = [x for x in pool if x["type"] == "config-drift"]
    mixed = rng.sample(cfg, 4) + rng.sample([x for x in pool if x["type"] != "config-drift"], 16)
    cfg20 = random.Random(7).sample(cfg, 20)
    days_pre, days_post = list(range(1, 45)), list(range(45, 60))
    res = {}
    for name, can, thr in (("declared: 20 mixed, < 0.85 two days", mixed, 0.85),
                           ("20 configuration-drift only, < 0.75 two days", cfg20, 0.75),
                           ("per-type slice of the mixed canary (4 drift), < 0.75 two days", mixed[:4], 0.75)):
        pre = canary_series(can, days_pre, change_day=999)
        post = canary_series(can, days_post)
        res[name] = {"false_fires_days_1_44": sum(1 for j in range(1, len(pre)) if pre[j] < thr and pre[j - 1] < thr),
                     "first_fire_after_change": first_fire(post, days_post, thr),
                     "mean_before": round(sum(pre) / len(pre), 3), "mean_after": round(sum(post) / len(post), 3)}
    res["expected_mixed_after"] = round((16 * 0.90 + 4 * 0.55) / 20, 3)
    return res


def PH2(n=20000, seed=20):
    """Each L0 attempt is slow (beyond the timeout) with probability 0.5; one retry; a call fails when both attempts are slow."""
    rng = random.Random(seed)
    out = {}
    for rule in ("3 consecutive failed calls", ">= 3 of last 10 calls failed", ">= 3 of last 10 attempts failed"):
        opened = []
        for _ in range(n):
            consec, recent, calls, attempts = 0, [], 0, 0
            while True:
                calls += 1
                a1 = rng.random() < 0.5; attempts += 1
                fails = [a1]
                if a1:
                    a2 = rng.random() < 0.5; attempts += 1; fails.append(a2)
                failed = all(fails)
                if rule.endswith("attempts failed"):
                    for f in fails:
                        recent = (recent + [f])[-10:]
                    if len(recent) == 10 and recent.count(True) >= 3:
                        break
                else:
                    recent = (recent + [failed])[-10:]
                    consec = consec + 1 if failed else 0
                    if rule.startswith("3 consecutive") and consec >= 3:
                        break
                    if rule.startswith(">= 3 of last 10 calls") and len(recent) == 10 and recent.count(True) >= 3:
                        break
                if calls > 10000:
                    break
            opened.append(calls)
        opened.sort()
        out[rule] = {"median_calls_to_open": opened[n // 2], "p90_calls_to_open": opened[int(n * 0.9)],
                     "share_within_10_calls": round(sum(c <= 10 for c in opened) / n, 3)}
    out["call_failure_probability"] = 0.25
    return out


def PH3(k=29, n=50, p=0.78):
    tail = sum(math.comb(n, j) * p ** j * (1 - p) ** (n - j) for j in range(k + 1))
    return {"observed": k / n, "p_at_most_observed": float(f"{tail:.3g}"), "n": n, "p": p}


def main():
    out = {"label": "POST-HOC (designed after reading the first run)", "PH1": PH1(), "PH2": PH2(), "PH3": PH3()}
    (OUT / "posthoc.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
