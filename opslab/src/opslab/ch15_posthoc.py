"""Chapter 15 post-hoc runs (labelled; not declared). Reads 04-code/ch15/rows15.json from the first full run.

P1: step D's detection rate when each task's three trials are averaged, and for larger suites drawn
from the same 30 tasks (a stand-in for a bigger suite with the same task mix; it cannot add new kinds of task).
P2: step B's collateral count as declared (narrow oracle passes and full diff fails), separated from
full-diff failures caused by escalating on a clear task.
P3: step I's canary rule recomputed with agreement that also requires the full diff and no wrong-target write."""
from __future__ import annotations

import json
import random
import statistics
from datetime import datetime
from pathlib import Path

OUT = Path(__file__).resolve().parents[3] / "ch15"


def detect(per, n, trials, sims=1000, seed=15):
    rng = random.Random(seed)
    ids = list(per)
    hit = 0
    for _ in range(sims):
        d = []
        for tid in (rng.choice(ids) for _ in range(n)):
            a, b = per[tid]
            if trials == 1:
                d.append(rng.choice(a) - rng.choice(b))
            else:
                d.append(statistics.mean(a) - statistics.mean(b))
        boots = sorted(statistics.mean(rng.choice(d) for _ in range(n)) for _ in range(200))
        hit += boots[10] > 0
    return round(hit / sims, 3)


def main():
    rows = json.loads((OUT / "rows15.json").read_text())
    per = {}
    for r in rows["m1"]:
        per.setdefault(r["task"], ([], []))[0].append(r["diagnosis"])
    for r in rows["m2"]:
        per[r["task"]][1].append(r["diagnosis"])
    p1 = {f"{t}trial_n{n}": detect(per, n, t) for t in (1, 3) for n in (10, 30, 60, 90)}
    p2 = {"collateral_narrow_pass_full_fail": sum(1 for r in rows["m1"] if r["narrow"] and r["diff"]),
          "full_diff_fail_after_escalating_clear_task": sum(1 for r in rows["m1"] if r["diff"] and r["escalated"])}
    rep = json.loads((OUT / "report.json").read_text())["I"]
    p3 = {"m1_shadow_agree": rep["m1_agree"], "m2_agree_action_only": rep["m2_agree"],
          "m2_agree_with_full_diff": rep["m2_agree_with_full_diff"],
          "rule_with_full_diff_passes": rep["m2_agree_with_full_diff"] >= rep["m1_agree"] - 0.02}
    out = {"ran": datetime.now().strftime("%H:%M IST %d %b %Y"), "P1": p1, "P2": p2, "P3": p3}
    (OUT / "posthoc.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
