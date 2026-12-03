"""Chapter 16 post-hoc runs (labelled; not declared; written after the first full run at 20:06 IST).
P1 records from a January origin (is there a declined increase, i.e. avoidance?). P2 F2 vs F3 on heavy-tailed
noise (Student t, 3 degrees of freedom). P3 per-resource attribution of the verified saving (the first run's
per-proposal figures credit a resource twice when two proposals touch it). P4 c2 with the blue/green rule
applied to every action, not only to the duplicate rule."""
from __future__ import annotations

import json
from datetime import datetime

import numpy as np

from . import capacity16 as K
from . import ch16 as M
from . import cost16 as C
from .kube import Kube


def heavy_series(seed=2026, df=3):
    rng = np.random.default_rng(seed + 1)
    out = {}
    for name, tier, base, g, wk, bf, me, sd in K.SERVICES:
        clean = K.series(seed, with_event=True)[name]
        t = rng.standard_t(df, K.N_DAYS) * sd / np.sqrt(df / (df - 2))
        out[name] = clean * np.exp(t)        # extra heavy-tailed shocks on top of the declared noise
    return out


def main():
    rep = {"ran": datetime.now().strftime("%H:%M IST %d %b %Y")}
    H = K.series()
    P, Q = {}, {}
    for s in K.NAMES:
        P[s], Q[s], _ = K.forecasts(H[s])
    jan = M.records(H, P, Q, origin=(K.date(2027, 1, 1) - K.DAY0).days)
    rep["P1"] = [{"service": x["service"], "horizon": x["horizon"], "capacity": x["capacity"], "cost_delta_core_days": x["cost_delta_core_days"]} for x in jan]
    HH = heavy_series()
    PP, QQ = {}, {}
    for s in K.NAMES:
        PP[s], QQ[s], _ = K.forecasts(HH[s])
    rep["P2"] = M.step_C(HH, PP, QQ)
    # P3: per-resource attribution from the first run's daily state
    first = json.loads((M.OUT / "first-run-report.json").read_text())
    per = {}
    for k_, v in first["I"]["per_proposal"].items():
        n = k_.split("|")[0]
        per.setdefault(n, []).append(v)
    once = {n: max(v) for n, v in per.items()}
    rep["P3"] = {"sum_per_proposal": round(sum(first["I"]["per_proposal"].values()), 2), "sum_per_resource": round(sum(once.values()), 2),
                 "verified_from_state": first["I"]["verified_monthly"],
                 "double_credited": {n: v for n, v in per.items() if len(v) > 1}}
    # P4
    est = C.Estate(Kube.admin()); U = C.series()
    P2 = C.agent("c2", est, U)
    P4 = [p for p in P2 if est.W.get(p["resource"], {}).get("labels", {}).get("opslab/rollout") != "blue-green"]
    g = C.grade(P4, est)
    rep["P4"] = {"traps_proposed": g["traps_proposed"], "recall_waste": g["recall_waste"], "proposals": g["proposals"]}
    (M.OUT / "posthoc.json").write_text(json.dumps(rep, indent=1, default=str))
    print(json.dumps(rep, indent=1, default=str))


if __name__ == "__main__":
    main()
