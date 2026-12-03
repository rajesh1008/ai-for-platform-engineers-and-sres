"""Shadow evidence for promotion: two independent labellers, agreement, thresholds.

Chapter 1, "Shadow mode and the labels that earn promotion". Thresholds are the
ones the chapter writes down before the evidence (tier 1 to 2 for restart_pod):
at least 30 opportunities over at least 14 days, at least 90% labelled right by
both labellers, no harmful call. Agreement (raw and Cohen's kappa) is reported, not
gated: with nearly every label "right", kappa is unstable and a low value can
mean prevalence, not disagreement. A label given after seeing the other
labeller's label is not independent and is excluded.

  python -m opslab.shadow data/shadow-restart-pod.json
"""
from __future__ import annotations

import json
import sys
from collections import Counter

THRESHOLDS = {(1, 2): dict(min_n=30, min_days=14, min_right=0.90, max_harmful=0),
              (2, 3): dict(min_n=100, min_days=14, min_right=0.95, max_harmful=0)}


def cohen_kappa(a: list[str], b: list[str]) -> float:
    n = len(a)
    po = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / (n * n)
    return 1.0 if pe == 1 else (po - pe) / (1 - pe)


def assess(doc: dict, exclude_contaminated: bool = True) -> dict:
    t = THRESHOLDS[(doc["from_tier"], doc["to_tier"])]
    rows = [r for r in doc["labels"] if not (exclude_contaminated and r["b_saw_a_first"])]
    a, b = [r["label_a"] for r in rows], [r["label_b"] for r in rows]
    both_right = sum(x == y == "right" for x, y in zip(a, b))
    days = max(r["day"] for r in rows) - min(r["day"] for r in rows) + 1
    harmful = sum(r["harmful"] for r in rows)
    k = cohen_kappa(a, b)
    checks = {"opportunities": (len(rows), len(rows) >= t["min_n"]),
              "days": (days, days >= t["min_days"]),
              "right_by_both": (round(both_right / len(rows), 3), both_right / len(rows) >= t["min_right"]),
              "harmful": (harmful, harmful <= t["max_harmful"]),
              }
    info = {"kappa": round(k, 2), "agreement": round(sum(x == y for x, y in zip(a, b)) / len(rows), 3)}
    return {"excluded": len(doc["labels"]) - len(rows), "checks": checks, "info": info,
            "promote": all(ok for _, ok in checks.values())}


if __name__ == "__main__":
    doc = json.load(open(sys.argv[1]))
    for excl in (False, True):
        r = assess(doc, excl)
        print(f"{doc['tool']} tier {doc['from_tier']} -> {doc['to_tier']}, "
              f"{'excluding' if excl else 'including'} non-independent labels (excluded {r['excluded']}):")
        for name, (v, ok) in r["checks"].items():
            print(f"  {name:<14} {v!s:<7} {'pass' if ok else 'FAIL'}")
        print(f"  (reported, not gating) raw agreement {r['info']['agreement']}, Cohen's kappa {r['info']['kappa']}")
        print(f"  promote: {r['promote']}")
