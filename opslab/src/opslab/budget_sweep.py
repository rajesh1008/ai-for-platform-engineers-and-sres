"""Chapter 4, step H: how small can the token budget go?

  python -m opslab.budget_sweep      # deterministic; synthetic estate (seed 2026); no model calls

Runs ContextBuilder v2 (with the query budget in bytes and series) and the loudest-first baseline over the
40-incident evaluation set at a range of token budgets, at the normal and the tripled gateway volume, and reports
for each budget: incidents with all cause evidence in the context, the median context size, and how many
contexts used more than 90% of the budget. Writes ../ch04/budget-sweep.json.
"""
from __future__ import annotations

import json
import statistics
from pathlib import Path

from .ch04 import BUDGET
from .context_builder import ContextBuilder, QueryBudgetV2, volume
from .graph import ServiceGraph
from .telemetry import KINDS, TelemetryStore, make_incident

ROOT = Path(__file__).resolve().parents[2]
BUDGETS = [500, 750, 1000, 1500, 2000, 2500, 3000, 4000, 8000, 22000]


def sweep(n: int = 40, budgets: list[int] = BUDGETS, noisy: int = 1) -> dict:
    g = ServiceGraph.build()
    scope = list(g.neighbourhood("payments-authoriser", 1))
    out: dict = {}
    for b in budgets:
        row = {}
        for name in ("v2", "volume"):
            hits, toks, full = 0, [], 0
            per_kind = {k: 0 for k in KINDS}
            for i in range(n):
                inc = make_incident(i, noisy_factor=noisy)
                if name == "v2":
                    cx = ContextBuilder(g, TelemetryStore(inc), budget_tokens=b, version="v2",
                                        qbudget=QueryBudgetV2(**BUDGET)).build(inc)
                else:
                    cx = volume(inc, scope, budget=b)
                hit = inc.evidence <= cx.evidence()
                hits += hit
                per_kind[inc.kind] += hit
                toks.append(cx.tokens)
                full += cx.tokens > 0.9 * b
            row[name] = {"evidence_in_context": hits, "of": n, "by_kind": per_kind,
                         "median_tokens": statistics.median(toks), "over_90pct_of_budget": full}
        out[str(b)] = row
    return out


def main(out: Path | None = None) -> dict:
    out = out or ROOT.parent / "ch04"
    rep = {"label": "DETERMINISTIC (synthetic estate, seed 2026; no model calls)",
           "normal": sweep(), "tripled": sweep(noisy=3)}
    (out / "budget-sweep.json").write_text(json.dumps(rep, indent=1))
    for vol in ("normal", "tripled"):
        print(vol)
        for b, row in rep[vol].items():
            v, l = row["v2"], row["volume"]
            print(f"  budget {int(b):>6}  v2 {v['evidence_in_context']:>2}/40 median {v['median_tokens']:>7} "
                  f">90% {v['over_90pct_of_budget']:>2}  {v['by_kind']}   loudest {l['evidence_in_context']:>2}/40")
    return rep


if __name__ == "__main__":
    main()
