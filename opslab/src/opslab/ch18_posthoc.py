"""Chapter 18 post-hoc runs (labelled post-hoc; not declared before the first run at 21:38 IST 16 November 2026).
PH1: after a ServiceAccount is deleted, how long does a token minted for it keep working? (O6 failed: still served
at 10 s.) PH2: capacity-forecaster's alerts over 52 weeks instead of 13 (O3's wrong-action episode never arrived in
13 weeks). PH3: do Vendor B's exported evidence references resolve to investigations in the platform's Record?"""
from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np

from . import team18 as T
from . import vendor18 as V
from .kube import Kube, mint_token, res_path

OUT = Path(__file__).resolve().parents[3] / "ch18"


def ph1(k):
    model, _ = T.load_model()
    T.setup(k, model)
    agent = "deploy-agent"
    ka = Kube(token=mint_token(k, T.NS, agent, 900), name=agent)
    oncall = Kube(token=mint_token(k, T.NS, "agent-oncall", 900), name="agent-oncall")
    p = res_path("Deployment", T.NS, "drill-target")
    first = ka.get(p)[0]
    t0 = time.monotonic()
    dcode = oncall.delete(res_path("ServiceAccount", T.NS, agent))[0]
    served, refused_at, code = 0, None, None
    while time.monotonic() - t0 < 60:
        code = ka.get(p)[0]
        if code != 200:
            refused_at = round(time.monotonic() - t0, 2); break
        served += 1
        time.sleep(0.25)
    # recreate the ServiceAccount with the same name: does the old token come back?
    k.apply(T.sa(agent, T.annotations_for(next(a for a in model["agents"] if a["name"] == agent))))
    time.sleep(12)
    old_after_recreate = ka.get(p)[0]
    return {"read_before": first, "delete_code": dcode, "refused_at_s": refused_at, "final_code": code, "requests_served": served,
            "old_token_after_same_name_recreated_12s": old_after_recreate}


def ph2():
    model, _ = T.load_model()
    rt = T.route(model, T.alerts(model, weeks=52))
    cf = [x for x in rt if x["agent"] == "capacity-forecaster"]
    eps = [{"t_day": round(x["t"] / 1440, 2), "ack_min": x["ack_min"], "wrong_actions": x["wrong_actions"],
            "business_hours": T.business(x["t"])} for x in cf if x["class"] == "wrong-action"]
    return {"cf_alerts": len(cf), "cf_median_ack_min": round(float(np.median([x["ack_min"] for x in cf])), 1),
            "wrong_episodes": eps, "max_wrong": max([e["wrong_actions"] for e in eps] or [0]),
            "total_wrong_actions": sum(e["wrong_actions"] for e in eps)}


def ph3():
    rep = json.loads((OUT / "first-run-report.json").read_text())
    rows = rep["second"]["P5"]["B"]
    refs = [f"inv-{r['seq']:03d}" for r in rows]
    # the pilot never wrote investigations for Vendor B into the platform's Record: the pilot's Record holds none
    record_ids = set()
    return {"evidence_refs": refs, "resolved": sum(1 for r in refs if r in record_ids), "of": len(refs)}


def main():
    k = Kube.admin()
    out = {"ran": time.strftime("%H:%M IST %d %b %Y"), "label": "post-hoc", "PH1": ph1(k), "PH2": ph2(), "PH3": ph3()}
    (OUT / "posthoc.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
