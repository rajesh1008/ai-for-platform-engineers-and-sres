"""Chapter 15 post-hoc run P6 (labelled; not declared). Found after the first full run: ch15.suite()
assigns services with (n * 5 + j) % 6, which puts 27 of the 30 tasks on payments-authoriser and the
other 3 on checkout-web, and every noisy task's noise on payments-ledger. DECLARED.md implied a spread
over six services. This run builds the suite the declaration meant (service n % 6, noise on the next
service) and repeats steps B and C and the declared gate on it. The first-run numbers stay as run."""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime
from pathlib import Path

from . import ch15 as C
from . import evalenv15 as E

OUT = Path(__file__).resolve().parents[3] / "ch15"


def suite_spread():
    tasks = C.suite()
    for n, t in enumerate(tasks):
        t["service"] = E.SERVICES[n % 6]
        if t["noise"]:
            t["noise"] = E.SERVICES[(n + 1) % 6]
    return tasks


def main():
    tasks = suite_spread()
    env = E.Env(); env.setup()
    s1 = C.summarise(C.run_suite(env, tasks, "m1"), tasks)
    s2 = C.summarise(C.run_suite(env, tasks, "m2"), tasks)
    keep = ["diagnosis_acc", "collateral", "full_diff_fail", "wrong_target_writes", "escalation_recall", "steps_mean",
            "tokens_mean", "pass_at_3", "pass_pow_3", "noisy_acc", "clean_fixable_acc"]
    out = {"ran": datetime.now().strftime("%H:%M IST %d %b %Y"),
           "services": dict(Counter(t["service"] for t in tasks)), "noise_services": dict(Counter(t["noise"] for t in tasks if t["noise"])),
           "m1": {k: s1[k] for k in keep}, "m2": {k: s2[k] for k in keep}, "gate": C.gate(s1, s2),
           "drop_points": round((s1["diagnosis_acc"] - s2["diagnosis_acc"]) * 100, 1)}
    (OUT / "posthoc4.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
