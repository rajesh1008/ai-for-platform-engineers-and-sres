"""Chapter 23 post-hoc runs. NOT declared in advance: written at about 00:51 IST 17 November 2026, after reading the first run.
PH1 C1 time below capacity over 500 draws of signature times. PH2 C4 gate noise over 2,000 exercises of 40.
PH3 what stopped the restarts in C3 (Bound exhausted or demotion). PH4 D5 unrounded gap."""
from __future__ import annotations

import json
import math
import random
import statistics
from pathlib import Path

from . import q23 as Q

OUT = Path(__file__).resolve().parents[3] / "ch23"


def main():
    res = {}
    orig = Q.c1_signatures
    below, rest = [], []
    for k in range(500):
        rng = random.Random(10_000 + k)
        Q.c1_signatures = lambda rng=rng: sorted((rng.uniform(0, 1200), d, p) for d in Q.DEPS for p in range(4))
        r = Q.c1_run("A"); below.append(r["seconds_below"]); rest.append(r["restarts"])
    Q.c1_signatures = orig
    below.sort()
    res["PH1"] = {"draws": 500, "restarts_always_6": all(x == 6 for x in rest), "median_below": statistics.median(below),
                  "p10": below[50], "p90": below[450], "share_ge_120": sum(b >= 120 for b in below) / 500, "share_zero": sum(b == 0 for b in below) / 500,
                  "max": below[-1]}
    rng = random.Random(SEED := 2026 + 154)
    within = []
    for _ in range(2000):
        ts = [Q.ln(rng, 4, 0.5) + Q.ln(rng, 3, 0.5) + 1 + Q.ln(rng, 12, 0.5) for _ in range(40)]
        within.append(sum(t <= 30 for t in ts) / 40)
    big = [Q.ln(rng, 4, 0.5) + Q.ln(rng, 3, 0.5) + 1 + Q.ln(rng, 12, 0.5) for _ in range(200000)]
    res["PH2"] = {"exercises": 2000, "true_within": round(sum(t <= 30 for t in big) / len(big), 4), "share_pass_0_9": sum(w >= 0.9 for w in within) / 2000,
                  "p10": sorted(within)[200], "p90": sorted(within)[1800]}
    c1a = Q.c1_run("A")
    sig = Q.c1_signatures()
    per = {d: sum(1 for e in c1a["events"] if e[1] == d) for d in Q.DEPS}
    page = c1a["first_below"] + 60
    res["PH3"] = {"signatures": len(sig), "restarts": c1a["restarts"], "per_deployment": per, "last_restart": c1a["events"][-1][0],
                  "page": page, "demotion": page + 600, "last_signature": round(sig[-1][0], 1),
                  "refused_by_bound_before_demotion": sum(1 for s in sig if s[0] < page + 600) - c1a["restarts"],
                  "stopped_by": "Bound exhausted (two per Deployment) before the demotion" if c1a["events"][-1][0] < page + 600 and all(v == 2 for v in per.values()) else "other"}
    rng = random.Random(2026 + 65)
    people = [rng.gauss(0, 6) for _ in range(24)]
    sheet, ticket = [], []
    for eff in people:
        for _ in range(13):
            t = 17 + eff + rng.gauss(0, 9)
            if rng.random() < (0.3 if t > 40 else 0.95):
                sheet.append(t)
            ticket.append(t + rng.gauss(0, 5))
    res["PH4"] = {"gap_unrounded": statistics.mean(sheet) - statistics.mean(ticket), "over_40_weeks": sum(1 for x in ticket if x > 40)}
    (OUT / "posthoc.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
