"""Chapter 6 lab runner: change correlation (steps A to D), telemetry audit and abstention (E to J),
and the synthetic-telemetry sensitivity check (K). Deterministic, synthetic, no model calls.

Run from 04-code/opslab: make run-ch06. Writes 04-code/ch06/report.json, run-output.txt and
record-inc-0471.json. Expectations were declared in 04-code/ch06/DECLARED.md before the first run.
"""
from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from . import changes as C
from . import tel_audit as T

OUT = Path(__file__).resolve().parents[3] / "ch06"
KEYS = ("first", "top3", "abstained_on_change", "accused_non_change")


def brief(s):
    d = {k: s[k] for k in KEYS}
    d["wrong_on_change"] = s["change_caused"] - s["first"] - s["abstained_on_change"]
    d["by_kind"] = s["by_kind"]
    return d


def main():
    rep, lines = {}, []
    say = lines.append
    g = C.ServiceGraph.build()
    incs = C.generate()
    fv = C.feed_view
    nchg = sum(i.cause == "change" for i in incs)
    say(f"A. {len(incs)} replayed incidents: {nchg} caused by a change, {len(incs) - nchg} not")
    a = {
        "latest anywhere": brief(C.score(incs, lambda i: C.rank_latest(i, fv(i)))),
        "latest on alerting service": brief(C.score(incs, lambda i: C.rank_latest(i, fv(i), True))),
        "scoped, floor 0.2": brief(C.score(incs, lambda i: C.rank_scoped(i, fv(i), g))),
        "scoped + lines changed": brief(C.score(incs, lambda i: C.rank_scoped(i, fv(i), g, volume=True))),
        "scoped + corroboration": brief(C.score(incs, lambda i: C.rank_scoped(i, fv(i), g, corroborate=True))),
    }
    for k, v in a.items():
        say(f"   {k:28s} cause first {v['first']:2d}/{nchg}  top3 {v['top3']:2d}  wrong {v['wrong_on_change']:2d}  "
            f"abstained {v['abstained_on_change']:2d}  accused on non-change {v['accused_non_change']:2d}/{len(incs) - nchg}")
    sweep = {}
    for fl in (0.1, 0.2, 0.35, 0.5, 0.8, 1.2, 2.0):
        sweep[str(fl)] = {"plain": brief(C.score(incs, lambda i: C.rank_scoped(i, fv(i), g, floor=fl))),
                          "corroborated": brief(C.score(incs, lambda i: C.rank_scoped(i, fv(i), g, floor=fl, corroborate=True)))}
    say("   floor sweep (plain / corroborated): " + "; ".join(
        f"{fl}: {v['plain']['first']}/{v['plain']['accused_non_change']} vs {v['corroborated']['first']}/{v['corroborated']['accused_non_change']}"
        for fl, v in sweep.items()))
    rep["A"] = {"incidents": len(incs), "change_caused": nchg, "rankers": a, "floor_sweep": sweep}

    inj = C.strip_cause_record(incs)
    b = {"feed only, plain": brief(C.score(inj, lambda i: C.rank_scoped(i, fv(i), g))),
         "feed only, corroborated": brief(C.score(inj, lambda i: C.rank_scoped(i, fv(i), g, corroborate=True)))}
    say(f"B. unrecorded cause injected in all {len(inj)} change-caused incidents")
    for k, v in b.items():
        say(f"   {k:28s} cause first {v['first']}  wrong accusation {v['wrong_on_change']}  abstained {v['abstained_on_change']}")
    rep["B"] = b

    def rec(i, corr=True):
        c, u = C.reconcile(i)
        return C.rank_scoped(i, c, g, unchecked=u, corroborate=corr)
    c_inj = brief(C.score(inj, rec))
    c_base = brief(C.score(incs, rec))
    obs = {k: 0 for k in C.KINDS}
    tot = {k: 0 for k in C.KINDS}
    for i in inj:
        cand, _ = C.reconcile(i)
        kind = next(x.kind for x in i.changes if x.id == i.cause_id)
        tot[kind] += 1
        obs[kind] += any(x.id == i.cause_id for x in cand)
    sample = []
    for i in inj:
        r = rec(i)
        if r.accused is None and r.unchecked:
            sample.append({"incident": i.id, "reason": r.reason})
        if len(sample) == 3:
            break
    say(f"C. reconciliation: injected cause first {c_inj['first']}/{len(inj)}, wrong {c_inj['wrong_on_change']}, "
        f"abstained {c_inj['abstained_on_change']}; cause visible to a source by kind {obs} of {tot}")
    say(f"   on the uninjected incidents: cause first {c_base['first']}, wrong {c_base['wrong_on_change']}, "
        f"accused on non-change {c_base['accused_non_change']}")
    for s in sample:
        say(f"   {s['incident']}: {s['reason']}")
    rep["C"] = {"injected": c_inj, "uninjected": c_base, "visible_by_kind": obs, "total_by_kind": tot, "abstention_samples": sample}

    f = C.flag_at_0200()
    r_feed = C.rank_scoped(f, C.feed_view(f), g, corroborate=True)
    r_plain = C.rank_scoped(f, C.feed_view(f), g)
    r_latest = C.rank_latest(f, C.feed_view(f))
    cand, unseen = C.reconcile(f)
    r_rec = C.rank_scoped(f, cand, g, unchecked=unseen, corroborate=True)
    say(f"D. INC-0471 flag at 02:00: latest anywhere accuses {r_latest.accused}; feed only (plain) accuses {r_plain.accused} {r_plain.ranked[:3]}; "
        f"feed only (corroborated) accuses {r_feed.accused} ({r_feed.reason}); reconciled accuses {r_rec.accused} {r_rec.ranked[:3]}")
    record = {"incident": f.id, "step": "change_context", "change_feed_digest": C.feed_digest(C.feed_view(f)),
              "candidates_digest": C.feed_digest(cand), "sources_checked": ["change-feed", "rollout-history", "flag-audit-log",
                                                                           "config-revisions", "cloud-audit-log"],
              "sources_without_history": unseen,
              "candidates": [{**asdict(x), "score": dict(r_rec.ranked).get(x.id)} for x in cand],
              "named_cause": r_rec.accused, "reason": r_rec.reason}
    (OUT / "record-inc-0471.json").write_text(json.dumps(record, indent=1))
    rep["D"] = {"latest": asdict(r_latest), "feed_plain": asdict(r_plain), "feed_corroborated": asdict(r_feed), "reconciled": asdict(r_rec), "record": record}

    profs = T.profiles()
    au = T.audit(profs)
    designed_ok = all(set(au["detail"].get(n, [])) == fs for n, fs in T.DESIGNED_FAILS.items()) and set(au["detail"]) == set(T.DESIGNED_FAILS)
    say(f"E. audit: {au['under_threshold']} of {au['services']} services under threshold; payments path {au['payments_path_under']}; "
        f"matches the designed defects exactly: {designed_ok}")
    for n, fs in sorted(au["detail"].items()):
        say(f"   {n:20s} {', '.join(fs)}")
    rep["E"] = {**au, "matches_designed": designed_ok}

    m = profs["merchant-api"]
    say(f"F. merchant-api request-duration read: {m.series_top_metric:,} series against {T.SERIES_PER_QUERY} a query: refused; "
        "gap item: 'merchant-api metrics: read refused (series budget); absence of telemetry is not evidence of health'")
    rep["F"] = {"series": m.series_top_metric, "budget": T.SERIES_PER_QUERY, "refused": m.series_top_metric > T.SERIES_PER_QUERY}

    first = json.loads((OUT / "first-run-step-g.json").read_text())
    g2 = T.attribution_run(ratios=(1.0, 0.10, 0.05, 0.01))
    say(f"G. attribution, 40 incidents. First version (no baseline): 100% right {first['100%']['right_without_check']}, "
        f"1% right {first['1%']['right_without_check']}, mean confidence {first['100%']['mean_confidence']} -> {first['1%']['mean_confidence']}")
    for k, v in g2.items():
        say(f"   v2 {k:10s} right {v['right_without_check']:2d}/40  confidence {v['mean_confidence']}  when wrong {v['mean_confidence_when_wrong']}  "
            f"check: abstained {v['abstained']}, answered {v['answered']}, answered right {v['answered_right']}")
    rep["G"] = {"first_version": first, "v2": g2}

    cul, reqs = T.requests(0)
    s = T.sample(reqs, 0.01, 2026)
    base = T.sample(T.requests(0, 2027, slow_frac=0.0)[1], 0.01, 2126)
    h = T.investigate(s, 0.01, False, baseline=base)
    say(f"H. example abstention (incident 0, culprit {cul}): {h['reason']}; hypothesis {h.get('hypothesis')}")
    cul1, reqs1 = T.requests(1)
    s1 = T.sample(reqs1, 0.01, 2027)
    b1 = T.sample(T.requests(1, 2027, slow_frac=0.0)[1], 0.01, 2127)
    h1 = T.investigate(s1, 0.01, False, check=False, baseline=b1)
    say(f"   incident 1 (culprit {cul1}) at 1% with no check: names {h1['top']} at confidence {h1['confidence']} from "
        f"{h1['slow_traces']} slow traces; slow requests in the full window {sum(r[0] > T.SLOW_MS for r in reqs1)}")
    rep["H"] = {"culprit": cul, "answer": h, "incident_1": {"culprit": cul1, "answer": h1}}

    o = T.ordering_run()
    say(f"I. clock offset settlement {o['offset_ms']} ms: 'first to fail' right {o['first_to_fail_right_raw']}/{o['n']}; "
        f"estimated offset {o['estimated_offset_ms']} ms; right after correction {o['right_after_correction']}/{o['n']}")
    rep["I"] = o

    sl = T.sli_run()
    vals = [x["sli"] for x in sl["series"]]
    say(f"J. telemetry-quality SLI, {sl['payments_path_services']} payments-path services x {sl['checks_each']} checks, 30 days: "
        f"min {min(vals)}, max {max(vals)}; days below max: {[x['day'] for x in sl['series'] if x['sli'] < max(vals)]}")
    rep["J"] = sl

    heavy = dict(C.LAG, deploy=(45 * 60, 1.0))
    incs_h = C.generate(lag=heavy)
    k_old = brief(C.score(incs_h, lambda i: C.rank_scoped(i, fv(i), g, corroborate=True)))
    k_new = brief(C.score(incs_h, lambda i: C.rank_scoped(i, fv(i), g, corroborate=True, lag=heavy)))
    say(f"K. generator deploy lag 12 min -> 45 min: deploy cause first {a['scoped + corroboration']['by_kind']['deploy']} -> "
        f"{k_old['by_kind']['deploy']} with the old kernel, {k_new['by_kind']['deploy']} with the kernel refitted; all kinds {k_old['first']} / {k_new['first']}")
    rep["K"] = {"old_kernel": k_old, "refitted_kernel": k_new}

    (OUT / "report.json").write_text(json.dumps(rep, indent=1, default=list))
    (OUT / "run-output.txt").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
