"""Chapter 7: the triage agent and the hypothesis-led investigator."""
from opslab import investigate as I
from opslab import triage as T

G = T.ServiceGraph.build()
AL = T.generate(g=G)
H = T.history(G)
INCS = I.generate(g=G)


def test_triage_generator_is_deterministic():
    b = T.generate(g=G)
    assert [(a.id, a.label, a.owner, a.service) for a in AL] == [(a.id, a.label, a.owner, a.service) for a in b]


def test_history_shares_no_ids_with_replay():
    assert not {a.id for a in AL} & {h.id for h in H}


def test_new_rule_never_in_history():
    assert all(h.rule != T.NEW_RULE[0] for h in H)


def test_enrichment_raises_class_agreement():
    plain = T.score(AL, T.Triage(H, G, enriched=False, reroute=False))
    full = T.score(AL, T.Triage(H, G))
    assert full["class_agree"] > plain["class_agree"]
    assert full["class_agree"] / full["known"] >= 0.75


def test_severity_policy_meets_declared_floor():
    s = T.score(AL, T.Triage(H, G))
    assert s["severity_agree"] / s["known"] >= 0.80


def test_first_rerouting_rule_loses_to_paging_baseline():
    base = sum(T._owner(G, a.service) == a.owner for a in AL)
    v1 = T.score(AL, T.Triage(H, G))["route_first_time"]
    assert v1 < base


def test_classified_rerouting_beats_baseline_on_unseen_alerts():
    fresh = T.generate(g=G, seed=2027)
    base = sum(T._owner(G, a.service) == a.owner for a in fresh)
    assert T.score(fresh, T.Triage(H, G, reroute="classified"))["route_first_time"] > base


def test_novelty_floor_catches_new_type_and_spares_known():
    new = [a for a in T.generate(g=G, new_type=40) if a.new_type]
    t = T.new_type_table(new, G, H)
    assert t["without novelty floor"]["no_precedent"] == 0
    assert t["with novelty floor 0.5"]["no_precedent"] == 40
    assert T.score(AL, T.Triage(H, G))["no_precedent_on_known"] == 0


def test_no_suggestion_without_precedent():
    ag = T.Triage(H, G)
    new = [a for a in T.generate(g=G, new_type=5) if a.new_type]
    assert all(ag.triage(a)["suggestion"] is None for a in new)


def test_unowned_service_goes_to_incident_commander_pool():
    ag = T.Triage(H, G, enriched=False, reroute=False)
    a = next(a for a in AL if G.nodes[a.service].owner is None)
    assert ag.route(a)[0] == "sre-oncall"


def test_clustering_cuts_pages_but_not_owner_errors():
    pc = T.paging_compare(AL, G, T.Triage(H, G, reroute="classified"))
    per, cl, tri = pc.values()
    assert cl["pages"] < per["pages"]
    assert cl["minutes_to_owner"] == per["minutes_to_owner"]
    assert tri["minutes_to_owner"] < cl["minutes_to_owner"]


def test_enrichment_latency_median_under_declared_bound():
    assert T.score(AL[:100], T.Triage(H, G))["median_enrichment_s"] < 15


def test_incident_mix_and_determinism():
    assert [i.kind for i in INCS] == [i.kind for i in I.generate(g=G)]
    assert sum(i.kind == "cascade" for i in INCS) == 34 and len(INCS) == 120


def test_cascade_causes_precede_their_alerting_service():
    for i in INCS:
        if i.kind == "cascade":
            c = i.causes[0][0]
            assert i.anomalies[c].onset < i.anomalies[i.alerts[0]].onset


def test_bounded_beats_loudest_and_costs_less_than_free():
    lo = I.summarise(INCS, [I.loudest(i, G) for i in INCS], G)
    fr = I.summarise(INCS, [I.investigate(i, G, bounded=False) for i in INCS], G)
    h2 = I.summarise(INCS, [I.investigate(i, G, precedence=True) for i in INCS], G)
    assert h2["right"] > lo["right"] and h2["right"] > fr["right"]
    assert h2["queries_per_incident"] * 5 < fr["queries_per_incident"]


def test_first_version_is_confidently_wrong_on_some_cascade():
    rs = [I.investigate(i, G) for i in INCS]
    assert any(i.kind == "cascade" and r.answer and not I.correct(i, r) and r.confidence >= 0.9
               for i, r in zip(INCS, rs))


def test_precedence_helps_cascades():
    h1 = I.summarise(INCS, [I.investigate(i, G) for i in INCS], G)
    h2 = I.summarise(INCS, [I.investigate(i, G, precedence=True) for i in INCS], G)
    assert h2["by_kind"]["cascade"]["right"] > h1["by_kind"]["cascade"]["right"]


def _calib():
    cal = I.generate(400, seed=7, g=G, prefix="CAL")
    return I.fit_isotonic([(r.raw_confidence, int(I.correct(i, r))) for i in cal
                           for r in [I.investigate(i, G, precedence=True)]])


def test_isotonic_is_monotone():
    f = _calib()
    ys = [y for _, y in f.steps]
    assert ys == sorted(ys)


def test_h3_abstains_on_gaps_and_has_no_wrong_at_090():
    f = _calib()
    rs = [I.investigate(i, G, precedence=True, calib=f, abstain=True, residual=True) for i in INCS]
    s = I.summarise(INCS, rs, G)
    assert s["by_kind"]["gap"]["abstained"] == 12
    assert s["wrong_at_0.9"] == 0
    assert all(r.reason for r in rs if r.abstained)


def test_residual_check_flags_every_two_fault_incident():
    f = _calib()
    xs = [i for i in INCS if i.kind == "two-fault"]
    rs = [I.investigate(i, G, precedence=True, calib=f, abstain=True, residual=True) for i in xs]
    assert all(r.residual for r in rs)
    plain = [I.investigate(i, G, precedence=True) for i in xs]
    assert not any(all(c in r.answer for c in i.causes) for i, r in zip(xs, plain))


def test_ece_is_zero_for_perfect_calibration():
    assert I.ece([(1.0, 1), (0.0, 0)]) == 0.0
