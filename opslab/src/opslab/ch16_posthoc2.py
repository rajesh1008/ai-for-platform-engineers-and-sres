"""Chapter 16 post-hoc P5 and P6 (written after the first run, while writing the chapter; labelled post-hoc).
P5: F2's error over the trailing year a November 2026 record could have known (days 395..729), against the
    record's backtest_mape field (computed over the backtest year, after the record's origin: a slipped fault).
P6: the November records an F1-based agent would write (the recommendation that ignored Black Friday), and the
    days the resulting capacity is short. Computation only; no API writes."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import numpy as np

from . import capacity16 as K

OUT = Path(__file__).resolve().parents[3] / "ch16"


def main():
    H = K.series(); rep = {"ran": datetime.now().strftime("%H:%M IST %d %b %Y"), "P5": {}, "P6": {}}
    d = np.arange(730, 760); bf = K.bf_week(2026)
    for s in K.NAMES:
        P, Q, m = K.forecasts(H[s])
        p = K.f2_all(H[s], m["W"], m["M"])
        rep["P5"][s] = {"trailing_dec25_oct26": round(K.mape(H[s], p, np.arange(K.POOL_START, K.TRAIN_END)), 4),
                        "record_field_backtest_year": round(K.mape(H[s], P["F2"], K.bt_days()), 4)}
        q = K.TIER_Q[K.TIER[s]]
        cur = K.replicas_for(1.2 * H[s][:K.TRAIN_END].max()) * 8.0
        row = {"current_cores": cur, "nov_peak_demand": round(float(H[s][d].max()), 1)}
        for f in ("F1", "F2"):
            cap = float(Q[f][q][d].max()); prov = K.replicas_for(cap) * 8.0
            row[f] = {"capacity": round(cap, 1), "provisioned": prov, "change_core_days": round((prov - cur) * 30),
                      "short_days_nov": int(np.sum(H[s][d] > prov)), "short_days_bf_week": int(np.sum(H[s][bf] > prov)),
                      "worst_demand_over_provisioned": round(float(H[s][d].max() / prov), 3)}
        rep["P6"][s] = row
    (OUT / "posthoc2.json").write_text(json.dumps(rep, indent=1))
    return rep


if __name__ == "__main__":
    print(json.dumps(main(), indent=1))
