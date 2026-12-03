"""Chapter 7 lab runner: the triage agent (steps A to E) and the investigation agent (F to L).
Deterministic, synthetic, no model calls.

Run from 04-code/opslab: make run-ch07. Writes 04-code/ch07/report.json, run-output.txt and the two worked
Record sections. Expectations were declared in 04-code/ch07/DECLARED.md before the first run.
"""
from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from . import investigate as I
from . import triage as T

OUT = Path(__file__).resolve().parents[3] / "ch07"


def pct(a, b):
    return f"{a}/{b} ({100 * a / b:.1f}%)" if b else f"{a}/0"


def brief_t(s):
    return {k: v for k, v in s.items() if k != "results"}


def h3(g, calib):
    return lambda i: I.investigate(i, g, precedence=True, calib=calib, abstain=True, residual=True)


def two_fault_table(incs, results):
    xs = [(i, r) for i, r in zip(incs, results) if i.kind == "two-fault"]
    both = sum(all(c in r.answer for c in i.causes) for i, r in xs)
    one = sum(sum(c in r.answer for c in i.causes) == 1 for i, r in xs)
    flagged = sum(bool(r.residual) for _, r in xs)
    return {"n": len(xs), "both_named": both, "one_named": one, "none_named": len(xs) - both - one,
            "residual_flagged": flagged}


def main():
    rep, lines = {}, []
    say = lines.append
    g = T.ServiceGraph.build()

    # ------------------------------------------------------------------ A
    alerts = T.generate(g=g)
    hist = T.history(g)
    eps = len({a.episode for a in alerts})
    sl = T.second_labeller(alerts)
    say(f"A. {len(alerts)} replayed alerts in {eps} episodes; precedent store {len(hist)} labelled alerts")
    say(f"   second labeller on the first {sl['n']} alerts agrees with the on-call label on {pct(sl['agree'], sl['n'])}")
    rep["A"] = {"alerts": len(alerts), "episodes": eps, "history": len(hist), "second_labeller": sl}

    # ------------------------------------------------------------------ B
    plain = T.score(alerts, T.Triage(hist, g, enriched=False, reroute=False))
    full = T.score(alerts, T.Triage(hist, g))
    say("B. triage agent on 500 alerts            class agree   severity      owner first   suggestions (matched)   median/p90 enrichment s")
    for name, s in (("precedent only, owner of alert", plain), ("enriched, rerouted", full)):
        say(f"   {name:38s} {pct(s['class_agree'], s['known']):14s} {pct(s['severity_agree'], s['known']):13s} "
            f"{pct(s['route_first_time'], s['n']):13s} {s['suggestions']} ({s['suggestion_matched_runbook_used']})"
            f"{'':12s}{s['median_enrichment_s']}/{s['p90_enrichment_s']}")
    say(f"   enriched agent, agreement by confidence band: {json.dumps(full['confidence_bands'])}")
    say(f"   enriched agent, agreement by on-call class: " +
        ", ".join(f"{c} {v['agree']}/{v['n']}" for c, v in full["by_class"].items()))
    rep["B"] = {"precedent_only": brief_t(plain), "enriched": brief_t(full)}
    wrong_moves = sum(1 for a in alerts if a.sick_callees and a.true_class != "dependency"
                      and T._owner(g, a.service) == a.owner)
    say(f"   reroutes on a non-dependency alert whose dependency health read was bad by chance: {wrong_moves}")
    v2 = T.score(alerts, T.Triage(hist, g, reroute="classified"))
    say(f"B2. rerouting rule written after the first run (reroute only when also classified dependency): owner first "
        f"{pct(v2['route_first_time'], v2['n'])}; class agree {pct(v2['class_agree'], v2['known'])}")
    fresh = T.generate(g=g, seed=2027)
    f1v = T.score(fresh, T.Triage(hist, g))
    f2v = T.score(fresh, T.Triage(hist, g, reroute="classified"))
    fb = sum(T._owner(g, a.service) == a.owner for a in fresh)
    say(f"    on a fresh 500 (seed 2027) the rule had not seen: paging-tool baseline {pct(fb, 500)}, "
        f"first rule {pct(f1v['route_first_time'], 500)}, second rule {pct(f2v['route_first_time'], 500)}; "
        f"class agree {pct(f2v['class_agree'], f2v['known'])}")
    rep["B2"] = {"route_first_time": v2["route_first_time"], "wrong_moves_v1": wrong_moves,
                 "fresh_seed_2027": {"baseline": fb, "v1": f1v["route_first_time"], "v2": f2v["route_first_time"],
                                     "class_agree": f2v["class_agree"]}}

    # ------------------------------------------------------------------ C
    pc = T.paging_compare(alerts, g, T.Triage(hist, g, reroute="classified"))
    say("C. what each way of handling the stream changes   pages   owner first time   minutes to owner (handoff assumption 18/35)")
    for k, v in pc.items():
        say(f"   {k:46s} {v['pages']:5d}   {v['owner_first_time']:5d}              {v['minutes_to_owner']}")
    rep["C"] = pc
    nights = {"page per alert": sum(T.night(a) for a in alerts),
              "clustered": sum(T.night(c[0]) for c in T.clusters(alerts, g))}
    say(f"   pages between 20:00 and 08:00: page per alert {nights['page per alert']}, clustered {nights['clustered']}")
    rep["C_night"] = nights

    # ------------------------------------------------------------------ D
    new = [a for a in T.generate(g=g, new_type=40) if a.new_type]
    nt = T.new_type_table(new, g, hist)
    say(f"D. failure injection: {len(new)} alerts of a rule family no labelled alert has carried ({T.NEW_RULE[0]})")
    for k, v in nt.items():
        say(f"   {k:24s} right class {v['right_class']}/{v['n']}, no precedent {v['no_precedent']}, "
            f"median confidence {v['median_confidence']}, suggestions {v['suggestions']}, routed to owner {v['routed_to_owner']}; "
            f"classes {v['classes_assigned']}")
    say(f"   known alerts the floor wrongly marked no precedent: {full['no_precedent_on_known']}/{full['known']}")
    rep["D"] = nt | {"false_novelty_on_known": full["no_precedent_on_known"]}

    # ------------------------------------------------------------------ E
    wrong = [(a, r) for a, r in zip(alerts, full["results"]) if r["confidence"] and r["confidence"] >= 0.8
             and r["class"] != a.label]
    a, r = wrong[0]
    say(f"E. confident disagreements (confidence 0.8 or more, class differs from on-call label): {len(wrong)}")
    say(f"   first: {a.id} on {a.service}, rule {a.rule}; agent said {r['class']} at {r['confidence']}, "
        f"on-call wrote {a.label}; episode class {a.true_class}; routed {r['route']} (owner {a.owner})")
    rec = {"alert": asdict(a), "triage": r}
    (OUT / "record-triage-wrong.json").write_text(json.dumps(rec, indent=2, default=str))
    rep["E"] = {"confident_disagreements": len(wrong),
                "label_was_noisy": sum(a.label != a.true_class for a, _ in wrong),
                "example": a.id}
    say(f"   of the {len(wrong)}, the on-call label itself differs from the episode's class in "
        f"{rep['E']['label_was_noisy']}")
    real = [(a, r) for a, r in wrong if a.label == a.true_class]
    a, r = real[0]
    say(f"   confident and wrong against a correct label: {len(real)}; first: {a.id} on {a.service}, rule {a.rule}, "
        f"recent change {a.recent_change}, sick dependencies {a.sick_callees}; agent said {r['class']} at "
        f"{r['confidence']}, label {a.label}; precedents {r['precedents']}; suggestion {r['suggestion']}")
    (OUT / "record-triage-wrong.json").write_text(json.dumps({"alert": asdict(a), "triage": r}, indent=2, default=str))
    rep["E"]["really_wrong"] = len(real)
    rep["E"]["example"] = a.id
    rep["E"]["example_detail"] = {"service": a.service, "rule": a.rule, "said": r["class"], "conf": r["confidence"],
                                  "label": a.label, "recent_change": a.recent_change, "sick": a.sick_callees,
                                  "suggestion": r["suggestion"], "route": r["route"], "owner": a.owner}

    # ------------------------------------------------------------------ F
    incs = I.generate(g=g)
    runs = {"F0 free, loudest": lambda i: I.loudest(i, g),
            "F1 free, hypothesis-led": lambda i: I.investigate(i, g, bounded=False),
            "H1 bounded, hypotheses first": lambda i: I.investigate(i, g),
            "H2 + onset precedence": lambda i: I.investigate(i, g, precedence=True)}
    res = {k: [f(i) for i in incs] for k, f in runs.items()}
    say(f"F. {len(incs)} labelled incidents: " + ", ".join(f"{k} {n}" for k, n in I.MIX))
    say("   investigator                   right   top3   abstain  wrong  wrong@0.9  queries  tokens   wrong-target radius")
    rep["F"] = {}
    for k, rs in res.items():
        s = I.summarise(incs, rs, g)
        rep["F"][k] = s
        say(f"   {k:30s} {s['right']:5d}  {s['top3']:5d}  {s['abstained']:6d}  {s['wrong']:5d}  {s['wrong_at_0.9']:8d}  "
            f"{s['queries_per_incident']:7}  {s['tokens_per_incident']:6}   {s['wrong_proposal_blast_radius']}")
        say("      by kind: " + "; ".join(f"{kk} {v['right']}/{v['n']} right, {v['wrong']} wrong, {v['abstained']} abstained"
                                       for kk, v in s["by_kind"].items()))

    # ------------------------------------------------------------------ G
    cal_incs = I.generate(400, seed=7, g=g, prefix="CAL")
    cal_pairs = [(r.raw_confidence, int(I.correct(i, r))) for i in cal_incs
                 for r in [I.investigate(i, g, precedence=True)]]
    calib = I.fit_isotonic(cal_pairs)
    raw_pairs = [(r.raw_confidence, int(I.correct(i, r))) for i, r in zip(incs, res["H2 + onset precedence"])]
    cal_test = [(calib(p), c) for p, c in raw_pairs]
    say(f"G. calibration fitted on {len(cal_incs)} separately generated incidents (seed 7); applied to the 120")
    say(f"   raw confidence:        ECE {I.ece(raw_pairs)}  {json.dumps(I.reliability(raw_pairs))}")
    say(f"   calibrated confidence: ECE {I.ece(cal_test)}  {json.dumps(I.reliability(cal_test))}")
    say(f"   isotonic steps (raw upper bound -> calibrated): " +
        ", ".join(f"{hi:.3f}->{y:.2f}" for j, (hi, y) in enumerate(calib.steps)
                  if j == len(calib.steps) - 1 or calib.steps[j + 1][1] != y))
    rep["G"] = {"calibration_set": len(cal_incs), "ece_raw": I.ece(raw_pairs), "ece_calibrated": I.ece(cal_test),
                "reliability_raw": I.reliability(raw_pairs), "reliability_calibrated": I.reliability(cal_test),
                "steps": [(round(a, 4), round(b, 3)) for a, b in calib.steps]}

    sizes = []
    for n in (50, 100, 200, 400, 800):
        cset = I.generate(n, seed=7, g=g, prefix="CAL")
        f = I.fit_isotonic([(r.raw_confidence, int(I.correct(i, r))) for i in cset
                            for r in [I.investigate(i, g, precedence=True)]])
        pairs = [(f(p), c) for p, c in raw_pairs]
        rel = I.reliability(pairs)
        worst = max((abs(b["mean_conf"] - b["accuracy"]) for b in rel if b["n"] >= 10), default=None)
        sizes.append({"n": n, "steps": len({round(y, 6) for _, y in f.steps}), "ece": I.ece(pairs), "worst_bin_gap_n10": round(worst, 3)})
    say("G2. calibration set size (added after the first run): " +
        "; ".join(f"{x['n']} incidents: {x['steps']} distinct levels, ECE {x['ece']}, worst bin gap {x['worst_bin_gap_n10']}"
                  for x in sizes))
    rep["G2"] = sizes

    # ------------------------------------------------------------------ H
    r3 = [h3(g, calib)(i) for i in incs]
    s3 = I.summarise(incs, r3, g)
    answered = [(r.confidence, int(I.correct(i, r))) for i, r in zip(incs, r3) if r.answer]
    rel3 = I.reliability(answered)
    say("H. H3: calibrated, abstention floor 0.6, residual check")
    say(f"   right {s3['right']}, top3 {s3['top3']}, abstained {s3['abstained']}, wrong {s3['wrong']}, wrong@0.9 "
        f"{s3['wrong_at_0.9']}, queries {s3['queries_per_incident']}, tokens {s3['tokens_per_incident']}, "
        f"wrong-target radius {s3['wrong_proposal_blast_radius']}")
    say("   by kind: " + "; ".join(f"{kk} {v['right']}/{v['n']} right, {v['wrong']} wrong, {v['abstained']} abstained"
                                 for kk, v in s3["by_kind"].items()))
    ans = len(answered)
    say(f"   answered {ans}/120, accuracy when answering {pct(sum(c for _, c in answered), ans)}; reliability on answers "
        f"{json.dumps(rel3)}")
    reasons = {}
    for r in r3:
        if r.abstained:
            key = r.reason.split(" ")[0] + " " + r.reason.split(" ")[1]
            reasons[key] = reasons.get(key, 0) + 1
    say(f"   abstention reasons: {reasons}")
    bins_ok = all(abs(b["mean_conf"] - b["accuracy"]) <= 0.1 for b in rel3 if b["n"] >= 10)
    say(f"   declared condition (every bin with ten or more answers within 0.1): {'met' if bins_ok else 'NOT met'}")
    sweep = []
    floor0 = I.ABSTAIN_FLOOR
    for fl in (0.0, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9):
        I.ABSTAIN_FLOOR = fl
        rs = [h3(g, calib)(i) for i in incs]
        ss = I.summarise(incs, rs, g)
        sweep.append({"floor": fl, "right": ss["right"], "wrong": ss["wrong"], "abstained": ss["abstained"]})
    I.ABSTAIN_FLOOR = floor0
    say("   floor sweep (calibrated confidence floor: right/wrong/abstained): " +
        ", ".join(f"{x['floor']}: {x['right']}/{x['wrong']}/{x['abstained']}" for x in sweep))
    rep["H_sweep"] = sweep
    rep["H"] = s3 | {"answered": ans, "accuracy_when_answering": round(sum(c for _, c in answered) / max(1, ans), 3),
                     "reliability_answered": rel3, "abstention_reasons": reasons, "bins_within_0.1": bins_ok}

    # ------------------------------------------------------------------ I
    h1 = res["H1 bounded, hypotheses first"]
    cands = [(i, r) for i, r in zip(incs, h1) if i.kind == "cascade" and r.answer and not I.correct(i, r)
             and (r.confidence or 0) >= 0.9]
    say(f"I. cascades where H1 names the wrong cause at 0.9 or more: {len(cands)} " +
        str([(i.id, r.answer[0], r.confidence) for i, r in cands]))
    if cands:
        inc, r1 = cands[0]
        r2 = res["H2 + onset precedence"][incs.index(inc)]
        rr3 = r3[incs.index(inc)]
        say(f"   worked case {inc.id}: cause {inc.causes[0]}, alert on {inc.alerts[0]}")
        say(f"   H1 ranked: {r1.ranked[:3]}")
        say(f"   H2 ranked: {r2.ranked[:3]}")
        say(f"   H3: answer {rr3.answer}, confidence {rr3.confidence}, abstained {rr3.abstained} {rr3.reason}")
        onsets = {s: inc.anomalies[s].onset for s in sorted(inc.anomalies, key=lambda x: inc.anomalies[x].onset)
                  if inc.anomalies[s].sustained}
        say(f"   onsets (s, sustained anomalies): {onsets}")
        (OUT / "record-rca-cascade.json").write_text(json.dumps(
            {"incident": inc.id, "cause": inc.causes, "alert": inc.alerts, "onsets": onsets,
             "H1": asdict(r1), "H2": asdict(r2), "H3": asdict(rr3)}, indent=2, default=str))
        rep["I"] = {"count": len(cands), "case": inc.id, "cause": inc.causes, "alert": inc.alerts,
                    "H1": r1.ranked[:3], "H1_conf": r1.confidence, "H2": r2.ranked[:3],
                    "H3": {"answer": rr3.answer, "confidence": rr3.confidence, "abstained": rr3.abstained}}

    # ------------------------------------------------------------------ J
    t2 = two_fault_table(incs, res["H2 + onset precedence"])
    t3 = two_fault_table(incs, r3)
    say(f"J. two simultaneous faults: H2 {t2}")
    say(f"                            H3 {t3}")
    rep["J"] = {"H2": t2, "H3": t3}

    # ------------------------------------------------------------------ K
    f1, hh = rep["F"]["F1 free, hypothesis-led"], rep["F"]["H2 + onset precedence"]
    say(f"K. free against bounded (same evidence logic): right {f1['right']} vs {hh['right']}; queries "
        f"{f1['queries_per_incident']} vs {hh['queries_per_incident']}; tokens {f1['tokens_per_incident']} vs "
        f"{hh['tokens_per_incident']}; cascades {f1['by_kind']['cascade']['right']} vs {hh['by_kind']['cascade']['right']}; "
        f"two-fault {f1['by_kind']['two-fault']['right']} vs {hh['by_kind']['two-fault']['right']}")
    rep["K"] = {"free": f1, "bounded": hh}

    # ------------------------------------------------------------------ L
    rep["L"] = {}
    for scale in (0.8, 0.6):
        thin = I.generate(g=g, evidence_scale=scale)
        st = I.summarise(thin, [h3(g, calib)(i) for i in thin], g)
        say(f"L. evidence presence x{scale}: H3 right {st['right']}, abstained {st['abstained']}, wrong {st['wrong']}, "
            f"wrong@0.9 {st['wrong_at_0.9']}")
        rep["L"][str(scale)] = st

    OUT.mkdir(exist_ok=True)
    (OUT / "report.json").write_text(json.dumps(rep, indent=2, default=str))
    (OUT / "run-output.txt").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
