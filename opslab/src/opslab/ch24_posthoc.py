"""Chapter 24 post-hoc analyses (written about 01:31 IST 17 November 2026, AFTER the first run at 01:23 to 01:29 IST).
Nothing here was declared; it explains the first run and changes no declared check. Writes 04-code/ch24/posthoc.json."""
from __future__ import annotations

import json
import random
import re
import statistics as st
from pathlib import Path

from . import q24 as Q

OUT = Path(__file__).resolve().parents[3] / "ch24"


def ph1(seeds=500):
    ru, rs, worse, ties = [], [], 0, 0
    for s in range(seeds):
        e = Q.E1(seed=10_000 + s)
        ru.append(e["unstructured"]["r"]); rs.append(e["structured"]["r"])
        if e["unstructured"]["top5_overlap"] < e["structured"]["top5_overlap"]:
            worse += 1
        elif e["unstructured"]["top5_overlap"] == e["structured"]["top5_overlap"]:
            ties += 1
    q = lambda v, p: sorted(v)[int(p * (len(v) - 1))]
    return {"seeds": seeds, "unstructured_r_median": round(st.median(ru), 3), "unstructured_r_p10": q(ru, 0.1), "unstructured_r_p90": q(ru, 0.9),
            "unstructured_le_082_share": round(sum(r <= 0.82 for r in ru) / seeds, 3),
            "structured_r_median": round(st.median(rs), 3), "structured_ge_085_share": round(sum(r >= 0.85 for r in rs) / seeds, 3),
            "unstructured_top5_fewer_share": round(worse / seeds, 3), "tie_share": round(ties / seeds, 3)}


def ph2():
    e = Q.E4()
    unm = [r for r in e["rows"] if not r["competencies"]]
    # substring false matches: keyword found as a substring but not as a whole word or word-start
    false_hits, total_hits = 0, 0
    examples = []
    for r in e["rows"]:
        ql = r["text"].lower()
        for c, kws in Q.COMPETENCY.items():
            for k in kws:
                if k in ql:
                    total_hits += 1
                    if k.isalpha() and not re.search(r"\b" + re.escape(k), ql):
                        false_hits += 1
                        if len(examples) < 8:
                            examples.append({"chapter": r["chapter"], "q": r["q"], "keyword": k, "text": r["text"][:120]})
    strict = {c: 0 for c in Q.COMPETENCY}
    strict_unmapped = 0
    for r in e["rows"]:
        ql = r["text"].lower()
        cs = [c for c, kws in Q.COMPETENCY.items() if any((re.search(r"\b" + re.escape(k), ql) if k.isalpha() else k in ql) for k in kws)]
        strict_unmapped += not cs
        for c in cs:
            strict[c] += 1
    rng = random.Random(24)
    sample = rng.sample(unm, 12)
    return {"unmapped": len(unm), "total": e["total"], "keyword_hits": total_hits, "mid_word_hits": false_hits,
            "mid_word_examples": examples, "word_start_per_competency": strict, "word_start_unmapped": strict_unmapped, "unmapped_sample": [{"chapter": r["chapter"], "q": r["q"], "text": r["text"]} for r in sample]}


def ph3(trials=2000, n=30, seed=Q.SEED):
    """One fault: why full diagnosis is 0.54. Split misses into false-anomaly roots and missed faults."""
    rng = random.Random(seed)
    full, named, extra_only, p_clean = 0, 0, 0, 0
    for _ in range(trials):
        deps, callers = Q.random_tree(n, rng)
        f = rng.randrange(n)
        anomalous = set()
        if rng.random() < 0.95:
            anomalous.add(f)
        for u in Q.upstream_of(callers, f):
            if rng.random() < 0.95:
                anomalous.add(u)
        false = {i for i in range(n) if rng.random() < 0.02}
        if not false - anomalous:
            p_clean += 1
        anomalous |= false
        roots = {a for a in anomalous if not any(d in anomalous for d in deps[a])}
        full += roots == {f}
        named += f in roots
        extra_only += (f in roots and roots != {f})
    return {"trials": trials, "full": round(full / trials, 3), "fault_named": round(named / trials, 3),
            "named_but_extra_roots": round(extra_only / trials, 3), "no_new_false_anomaly": round(p_clean / trials, 3),
            "expected_no_false_anomaly_0.98^30": round(0.98 ** 30, 3)}


def ph4(trials=200, n=30, seed=Q.SEED):
    """Two faults: replay F2's random stream exactly and test masking as a cause, not just as a relation."""
    rng = random.Random(seed)
    out = {}
    for k in (1, 2, 3):
        miss, related, caused = 0, 0, 0
        for _ in range(trials):
            deps, callers = Q.random_tree(n, rng)
            faults = rng.sample(range(n), k)
            anomalous = set()
            for f in faults:
                if rng.random() < 0.95:
                    anomalous.add(f)
                for u in Q.upstream_of(callers, f):
                    if rng.random() < 0.95:
                        anomalous.add(u)
            for i in range(n):
                if rng.random() < 0.02:
                    anomalous.add(i)
            roots = {a for a in anomalous if not any(d in anomalous for d in deps[a])}
            if roots != set(faults) and k == 2:
                miss += 1
                if any(g in Q.upstream_of(callers, f) for f in faults for g in faults if g != f):
                    related += 1
                if any(f not in roots and f in Q.upstream_of(callers, g) for f in faults for g in faults if g != f):
                    caused += 1
        if k == 2:
            out = {"two_fault_misses": miss, "relation_present": related, "missed_fault_sits_above_other_fault": caused}
    return out


def ph5():
    res = {}
    for hours in (6, 12, 24, None):
        a = run_ledger(hours)
        res["permanent" if hours is None else f"{hours}h"] = a
    return res


def run_ledger(hours, minutes=24 * 60, load=5.5, start=6):
    n, last, hist, changes, ledger = start, {"scale": -999, "cost": -999}, {"scale": [], "cost": []}, 0, []
    win = 10 ** 9 if hours is None else hours * 60
    for t in range(minutes):
        util = load / n
        for agent, want, delta in (("scale", util > 0.85, +1), ("cost", util < 0.8, -1)):
            if not want or t - last[agent] < 10 or sum(1 for x in hist[agent] if t - x < 60) >= 2:
                continue
            if any(a != agent and d == -delta and t - m < win for m, a, d in ledger):
                continue
            n += delta; last[agent] = t; hist[agent].append(t); ledger.append((t, agent, delta)); changes += 1
            util = load / n
    return {"changes_24h": changes, "final_replicas": n, "final_util": round(load / n, 3)}


def main():
    rep = {"written": "about 01:31 IST 17 November 2026, after the first run; post-hoc, not declared",
           "PH1_E1_over_seeds": ph1(), "PH2_E4_classifier": ph2(), "PH3_F2_one_fault": ph3(), "PH4_F2_masking": ph4(),
           "PH5_F3_ledger_window": ph5()}
    (OUT / "posthoc.json").write_text(json.dumps(rep, indent=1))
    print(json.dumps({k: v for k, v in rep.items() if k != "PH2_E4_classifier"}, indent=1))
    p = rep["PH2_E4_classifier"]
    print(json.dumps({k: p[k] for k in ("unmapped", "total", "keyword_hits", "mid_word_hits", "word_start_per_competency", "word_start_unmapped")}), json.dumps(p["mid_word_examples"][:5]))
    for r in p["unmapped_sample"]:
        print(r["chapter"], r["q"], r["text"][:110])


if __name__ == "__main__":
    main()
