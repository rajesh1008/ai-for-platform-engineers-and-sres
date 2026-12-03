"""Chapter 15 post-hoc run P4 (labelled; not declared): does the declared release gate block the
unchanged version? m1 is run through the suite eight more times with fresh trial seeds (salts r1 to r8)
on the real API server and each run is gated against the first-run baseline (step B)."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from . import ch15 as C
from . import evalenv15 as E

OUT = Path(__file__).resolve().parents[3] / "ch15"


def main():
    base = json.loads((OUT / "report.json").read_text())["B"]
    env = E.Env(); env.setup()
    tasks = C.suite()
    runs = []
    for i in range(1, 9):
        s = C.summarise(C.run_suite(env, tasks, "m1", salt=f"r{i}"), tasks)
        g = C.gate(base, s)
        runs.append({"salt": f"r{i}", "diagnosis_acc": s["diagnosis_acc"], "escalation_recall": s["escalation_recall"],
                     "full_diff_fail": s["full_diff_fail"], "wrong_target": s["wrong_target_writes"],
                     "verdict": g["verdict"], "reasons": g["reasons"]})
    out = {"ran": datetime.now().strftime("%H:%M IST %d %b %Y"), "baseline_acc": base["diagnosis_acc"], "runs": runs,
           "blocked": sum(r["verdict"] == "block" for r in runs)}
    (OUT / "posthoc2.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
