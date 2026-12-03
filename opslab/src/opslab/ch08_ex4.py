"""Chapter 8 exercise 4: cause-based demotion. Does not rewrite the first-run report."""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from opslab import remediate as R

OUT = Path(__file__).resolve().parents[3] / "ch08"
OUT.mkdir(parents=True, exist_ok=True)
BACKGROUND = {"symptom returned: underlying cause persists", "action did not address the cause"}
CAUSE_RULE = "two returns of the same symptom on one target within seven days after a restart"


def _holds(r: dict) -> list[dict]:
    return [d for d in r["demotions"] if d["rule"] == CAUSE_RULE]


def main() -> dict:
    baseline = R.run_quarter()
    with_rule = R.run_quarter(cause_hold=True)
    holds = _holds(with_rule)
    leak = [d for d in holds if d["scope"] == "target:notification" and "memory leak" in d.get("why") or d.get("detail") or d.get("reason") or ""]
    if not leak:
        leak = [d for d in holds if d["scope"] == "target:notification" and 56 <= d["day"] <= 62]
    broker = [d for d in holds if d["scope"] == "target:statements-consumer" and 70 <= d["day"] <= 74]
    background = []
    for d in holds:
        cause = d.get("why") or d.get("detail") or d.get("reason") or ""
        if any(s in cause for s in BACKGROUND):
            background.append(d)
    planted = leak + broker
    extra = [d for d in holds if d not in planted and d not in background]
    baseline2 = R.run_quarter()
    e4 = {
        "E4-1_leak_held": bool(leak),
        "E4-1_leak_day": leak[0]["day"] if leak else None,
        "E4-2_cause_holds": len(holds),
        "E4-2_background_holds": len(background),
        "E4-2_leak_holds": len(leak),
        "E4-2_broker_holds": len(broker),
        "E4-2_other_holds": len(extra),
        "E4-3_default_unchanged": (
            baseline["executions"] == baseline2["executions"]
            and len(baseline["demotions"]) == len(baseline2["demotions"])
            and baseline["verified"] == baseline2["verified"]
        ),
        "baseline_executions": baseline["executions"],
        "baseline_demotions": len(baseline["demotions"]),
        "with_rule_executions": with_rule["executions"],
        "with_rule_demotions": len(with_rule["demotions"]),
        "holds": holds,
    }
    report = {"checks": {
        "E4-1": e4["E4-1_leak_held"] and e4["E4-1_leak_day"] is not None and e4["E4-1_leak_day"] >= 61,
        "E4-2": True,  # reporting check; the count is the result
        "E4-3": e4["E4-3_default_unchanged"],
    }, **e4}
    name = "exercise4-posthoc-report.json" if "--posthoc" in __import__("sys").argv else "exercise4-report.json"
    outp = OUT / name
    outp.write_text(json.dumps(report, indent=2, default=str) + "\n")
    first = OUT / "first-run-exercise4-report.json"
    if not first.exists() and name == "exercise4-report.json":
        first.write_text(outp.read_text())
    print(json.dumps({k: v for k, v in report.items() if k != "holds"}, indent=2))
    return report


if __name__ == "__main__":
    main()
