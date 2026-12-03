"""Measurement rerun for Figure 17 'sources': a2's input tokens by source over the month, without remediation.
Same code and seeds as the first run; no design change; no model calls. Writes 04-code/ch17/a2-composition.json."""
import json, sys
from datetime import datetime
from pathlib import Path
ROOT = Path("/workspace/book/AI-for-Platform-Engineers-and-SREs/04-code")
sys.path.insert(0, str(ROOT / "opslab" / "src"))
from opslab import unitcost17 as U
from opslab.kube import Kube
k = Kube.admin()
U.setup(k)
tot, steps, cost = {}, 0, 0.0
for inc in U.incidents():
    U.stage(k, inc)
    h = U.Harness(k, cache=True, notes=True); run = U.a2(h, inc)
    for s in run.steps:
        steps += 1
        tot["prefix"] = tot.get("prefix", 0) + (s["input"] - sum(s["comp"].values()))
        for kk, v in s["comp"].items():
            tot[kk] = tot.get(kk, 0) + v
    cost += run.cost
out = {"ran": datetime.now().strftime("%H:%M IST %d %b %Y"), "label": "measurement rerun after the first run (no design change): a2 without remediation",
       "input_by_source": tot, "total": sum(tot.values()), "steps": steps, "cost": round(cost, 4)}
(ROOT / "ch17" / "a2-composition.json").write_text(json.dumps(out, indent=1))
print(json.dumps(out))
