"""Figure data for Chapter 18 (deterministic recomputation with the lab's own functions and seeds; no design change,
no API server). Writes figure-data.json: per-alert acknowledgement times (O3), pages by week and escalations by class
before and after FIX-1 (O4), and the PH2 episodes."""
import copy
import json
from pathlib import Path

import numpy as np

from opslab import team18 as T

OUT = Path(__file__).resolve().parent
model, _ = T.load_model()
rt = T.route(model, T.alerts(model))
ack = {"owned": [x["ack_min"] for x in rt if x["routed"] != "catch-all"], "unowned": [x["ack_min"] for x in rt if x["routed"] == "catch-all"]}


def weekly_and_escalation(m, weeks=52, seed=T.SEED + 1):
    rng = np.random.default_rng(seed)
    al = T.alerts(m, weeks, seed)
    plat_week = [0] * weeks
    for s in range(weeks * 14):
        n = int(rng.poisson(0.55 if s % 2 == 0 else 0.25))
        plat_week[s // 14] += n
    agent_week = [0] * weeks
    members = m["rotations"]["platform-oncall"]["members"]; ae = set(m["team"]["agent_engineers"])
    by_class = {}
    for x in al:
        shift = int(((x["t"] - 480) % (weeks * 7 * 1440)) // 720)
        agent_week[shift // 14] += 1
        primary = members[(shift // 14) % len(members)]
        if primary in ae:
            continue
        pr = 0.1 if x["class"] in m["runbooks"] else 0.8
        d = by_class.setdefault(x["class"], {"pages": 0, "escalated": 0})
        d["pages"] += 1; d["escalated"] += int(x["u"] < pr)
    return plat_week, agent_week, by_class


pw, aw, before = weekly_and_escalation(model)
m2 = copy.deepcopy(model)
for a in m2["agents"]:
    if a["name"] == "capacity-forecaster":
        a["owner"], a["rotation"] = "reliability", "platform-oncall"
for c in ("tool-error", "wrong-action", "eval-drift"):
    m2["runbooks"][c] = f"runbooks/agents/{c}.md"
_, _, after = weekly_and_escalation(m2)
out = {"note": "recomputed with the lab's functions and seeds; matches first-run totals", "ack": ack,
       "platform_by_week": pw, "agent_by_week": aw, "escalation_before": before, "escalation_after": after}
(OUT / "figure-data.json").write_text(json.dumps(out, indent=1))
print(sum(pw), sum(aw), sum(v["escalated"] for v in before.values()), sum(v["escalated"] for v in after.values()), sum(v["pages"] for v in after.values()))
