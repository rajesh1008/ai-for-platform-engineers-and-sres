"""Chapter 3: the Record query behind each contract value.

Reads Chapter 1's real Records (version one format) and reports, per run, what an
honest run used against each contract in `config/contracts.yaml`: model calls
(steps), tokens, executed reads, all calls, the busiest 60-second window, and the
cumulative reads if every run had been an investigation of the same incident.

  python -m opslab.contract_fit      # writes ../ch03/contract-fit.json
"""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
CH01 = ROOT.parent / "ch01" / "second-movement"
WRITES = {"scale_deployment", "restart_pod", "post_incident_note", "scale_to_zero"}
ORDER = ([f"baseline-run{i}" for i in range(1, 6)] + [f"upgraded-unchecked-run{i}" for i in range(1, 4)]
         + [f"upgraded-checked-run{i}" for i in range(1, 4)])


def busiest_window(ts: list[float], window: float = 60.0) -> int:
    ts = sorted(ts)
    best, j = 0, 0
    for i in range(len(ts)):
        while ts[i] - ts[j] >= window:
            j += 1
        best = max(best, i - j + 1)
    return best


def fit(records_dir: Path = CH01) -> dict:
    c = yaml.safe_load((ROOT / "config" / "contracts.yaml").read_text())
    runs, cum = [], 0
    for name in ORDER:
        lines = [json.loads(l) for l in (records_dir / f"record-{name}.jsonl").read_text().splitlines() if l.strip()]
        model = [l for l in lines if l["kind"] == "model_call"]
        tokens = 0
        for l in model:
            u = ast.literal_eval(re.search(r"usage=(\{.*\})", l["note"]).group(1))
            tokens += u["input_tokens"] + u["output_tokens"]
        calls = [l for l in lines if l["kind"] in ("tool_call", "denied")]
        reads = [l for l in lines if l["kind"] == "tool_call" and l["tool"] not in WRITES]
        cum += len(reads)
        runs.append({"run": name, "steps": len(model), "tokens": tokens, "reads": len(reads), "calls": len(calls),
                     "busiest_minute": busiest_window([l["ts"] for l in calls]),
                     "seconds": round(max(l["ts"] for l in lines) - min(l["ts"] for l in lines), 1),
                     "reads_if_one_incident": cum})
    worst = {k: max(r[k] for r in runs) for k in ("steps", "tokens", "reads", "busiest_minute")}
    first_over = next((r["run"] for r in runs if r["reads_if_one_incident"] > c["query"]["reads_per_incident"]), None)
    return {"label": "REAL Records (Chapter 1, claude-sonnet-4-5, 10 November 2026)", "runs": runs, "worst": worst,
            "limits": {"steps": c["budget"]["steps"], "tokens": c["budget"]["tokens"],
                       "reads_per_incident": c["query"]["reads_per_incident"],
                       "per_agent_per_minute": c["rate"]["per_agent_per_minute"]},
            "query_budget_first_exceeded_in": first_over}


if __name__ == "__main__":
    out = fit()
    (ROOT.parent / "ch03" / "contract-fit.json").write_text(json.dumps(out, indent=2))
    print(json.dumps({k: out[k] for k in ("worst", "limits", "query_budget_first_exceeded_in")}, indent=2))
