"""Chapter 21 post-hoc runs (labelled; NOT declared before the first run). Written after the first run of 23:35 IST,
16 November 2026, to explain its failures and the faults that slipped past passing checks. Writes 04-code/ch21/posthoc.json.
PH1 T1 without the two planted teams. PH2 catch-trial power. PH3 the scenario's recovery model and sample size.
PH4 a register-only change that C1 does not read (real git), and C1 reading every configuration at head."""
from __future__ import annotations

import json
import math
import os
import random
import statistics
import subprocess
import sys
from pathlib import Path

os.environ.setdefault("OPSLAB_SCRATCH", "/workspace/tmp-sre-book/ch21/providers")
from . import reg21 as R   # noqa: E402
from . import trust21 as T  # noqa: E402

OUT = Path(__file__).resolve().parents[3] / "ch21"


def ph1():
    t = T.T1()
    rng_rows = _t1_rows()
    assert [r["trust"] for r in rng_rows if r["q"] == 4] == [r["trust"] for r in t["q4"]], "re-derived rows differ from T1"
    lo = [r for r in rng_rows if r["coverage"] < 0.6]
    lo2 = [r for r in lo if r["team"] not in ("ledger-ops", "card-network")]
    hi = [r for r in rng_rows if r["coverage"] >= 0.6]
    return {"rho_low_all": round(T.spearman([r["trust"] for r in lo], [r["acc"] for r in lo]), 3),
            "rho_low_without_planted": round(T.spearman([r["trust"] for r in lo2], [r["acc"] for r in lo2]), 3), "n_low_without": len(lo2),
            "mean_abs_gap_low": round(statistics.mean(abs(r["gap"]) for r in lo2), 3),
            "mean_abs_gap_high": round(statistics.mean(abs(r["gap"]) for r in hi), 3),
            "flags_by_quarter": {q: sorted(r["team"] for r in rng_rows if r["q"] == q and abs(r["gap"]) > 1.0) for q in range(1, 5)}}


def _t1_rows():
    """The T1 generator's rows for all four quarters (same code path and seed as T1)."""
    orig_mean = statistics.mean
    rng = random.Random(2026)
    base_acc = {t: 0.68 + 0.25 * rng.random() for t in T.TEAMS}
    base_acc["ledger-ops"], base_acc["card-network"] = 0.71, 0.91
    tenure = {t: rng.gauss(0, 0.5) for t in T.TEAMS}
    rows = []
    for q in range(1, 5):
        for t in T.TEAMS:
            acc = min(0.97, max(0.55, base_acc[t] + rng.gauss(0, 0.02) + 0.005 * q))
            cov = (0.6 + 0.35 * rng.random()) if t in T.HIGH_COV else (0.1 + 0.4 * rng.random())
            if t == "ledger-ops":
                latent = 4.4
            elif t == "card-network":
                latent = 2.1
            elif t in T.HIGH_COV:
                latent = T.implied(acc) + rng.gauss(0, 0.25)
            else:
                latent = 3.2 + tenure[t] + rng.gauss(0, 0.2)
            n = rng.randint(8, 15)
            items = []
            for _ in range(n):
                person = rng.gauss(0, 0.5)
                items.append([min(5, max(1, round(latent + person + rng.gauss(0, 0.6)))) for _ in range(6)])
            trust = orig_mean(orig_mean(r) for r in items)
            rows.append({"team": t, "q": q, "acc": round(acc, 4), "coverage": round(cov, 3), "trust": round(trust, 3), "gap": round(trust - T.implied(acc), 3)})
    return rows


def ph2(seeds=200):
    """Share of seeds whose monthly alert fires by month 4, for catch-trial shares of 2%, 5% and 10% (wrong proposals 3%)."""
    out = {}
    for share in (0.02, 0.05, 0.10):
        by4, firsts = 0, []
        for s in range(seeds):
            rng = random.Random(10_000 + s)
            first = None
            for m in range(6):
                n_c = caught = 0
                for day in range(30 * m, 30 * (m + 1)):
                    for _ in range(4):
                        for n in range(1, 41):
                            if rng.random() < share:
                                n_c += 1; caught += rng.random() < T.catch_p(day, n)
                if T.binom_cdf(caught, n_c, 0.8) < 0.05:
                    first = m + 1; break
            firsts.append(first)
            by4 += first is not None and first <= 4
        out[f"{share:.2f}"] = {"by_month_4": round(by4 / seeds, 3), "median_first": statistics.median([f or 7 for f in firsts]),
                               "catch_trials_per_month": round(160 * 30 * share)}
    return out


def ph3():
    """D4's recovery model: with rework 30 minutes every agent incident fits a 60-minute tolerance whatever the diagnosis.
    Recompute the arms from the first run's served rungs with rework 45 minutes, and the practised-human arm with 4,000 draws."""
    first = json.loads((OUT / "first-run-report.json").read_text())["first"]["D4"]
    acc_o, acc_u = first["acc_outage"], first["acc_up"]
    res = {}
    for rework in (30, 45):
        res[str(rework)] = {"outage_L1_within": round(acc_o if 5 + 9 + rework + 15 > 60 else 1.0, 4),
                            "up_L0_within_approx": round(acc_u if 5 + 6 + rework + 15 > 60 else 1.0, 4),
                            "wrong_ttr_L1": 5 + 9 + rework + 15, "wrong_ttr_L0": 5 + 6 + rework + 15}
    rng = random.Random(7)
    big = [5 + rng.lognormvariate(math.log(25), 0.5) + 15 for _ in range(4000)]
    exact = 0.5 * (1 + math.erf(math.log(40 / 25) / 0.5 / math.sqrt(2)))
    return {"rework": res, "practised_4000": round(sum(t <= 60 for t in big) / 4000, 4), "practised_exact": round(exact, 4),
            "out_of_practice_exact": round(0.5 * (1 + math.erf(math.log(40 / 45) / 0.5 / math.sqrt(2))), 4)}


def ph4():
    """A register-only commit drops P2 from triage while triage still uses P2. C1 reads only changed agent files, so it passes.
    C1-all reads every agent file at head."""
    repo = R.SCRATCH / "estate-repo-ph4"
    base = R.setup_repo(repo)
    rp = repo / "register" / "models.json"
    doc = json.loads(rp.read_text()); doc["agents"]["triage"] = ["P1"]
    rp.write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n")
    R.git(repo, "commit", "-q", "-am", "register: tidy triage")
    head = R.git(repo, "rev-parse", "HEAD")
    rc, msg = R.run_check(repo, base, head)
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1]), REGCHECK_ALL="1")
    r = subprocess.run([sys.executable, "-m", "opslab.regcheck21", str(repo), base, head], capture_output=True, text=True, env=env)
    return {"c1_rc": rc, "c1_message": msg, "c1_all_rc": r.returncode, "c1_all_message": r.stdout.strip()}


def main():
    out = {"label": "post-hoc, not declared; written after the first run", "PH1": ph1(), "PH2": ph2(), "PH3": ph3(), "PH4": ph4()}
    (OUT / "posthoc.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1)[:4000])


if __name__ == "__main__":
    main()
