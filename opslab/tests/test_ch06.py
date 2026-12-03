"""Chapter 6: change correlation, the unrecorded change, the telemetry audit and abstention."""
from dataclasses import replace

from opslab import changes as C
from opslab import tel_audit as T

G = C.ServiceGraph.build()
INCS = C.generate()


def test_generator_is_deterministic():
    a, b = C.generate(), C.generate()
    assert [(i.id, i.cause_id, len(i.changes)) for i in a] == [(i.id, i.cause_id, len(i.changes)) for i in b]


def test_every_change_caused_incident_has_its_cause_in_the_window():
    for i in INCS:
        if i.cause == "change":
            c = next(x for x in i.changes if x.id == i.cause_id)
            assert 0 < c.ago_s < C.WINDOW_S and c.service == i.origin


def test_feed_holds_only_recorded_changes():
    for i in INCS[:20]:
        assert all(c.record for c in C.feed_view(i))


def test_scoped_beats_both_latest_baselines():
    fv = C.feed_view
    s = C.score(INCS, lambda i: C.rank_scoped(i, fv(i), G))["first"]
    assert s > C.score(INCS, lambda i: C.rank_latest(i, fv(i)))["first"]
    assert s > C.score(INCS, lambda i: C.rank_latest(i, fv(i), True))["first"]


def test_corroboration_cuts_accusations_on_non_change_incidents():
    fv = C.feed_view
    plain = C.score(INCS, lambda i: C.rank_scoped(i, fv(i), G))["accused_non_change"]
    corr = C.score(INCS, lambda i: C.rank_scoped(i, fv(i), G, corroborate=True))
    assert corr["accused_non_change"] <= corr["non_change"] // 4 < plain


def test_out_of_scope_changes_are_never_ranked():
    i = INCS[0]
    scope = G.neighbourhood(i.symptom, 2)
    r = C.rank_scoped(i, C.feed_view(i), G)
    ids = {c.id: c for c in i.changes}
    assert all(ids[x].service in scope for x, _ in r.ranked)


def test_injection_removes_the_cause_from_the_feed():
    for i in C.strip_cause_record(INCS):
        assert i.cause_id not in {c.id for c in C.feed_view(i)}
        assert C.rank_scoped(i, C.feed_view(i), G).accused != i.cause_id


def test_reconciliation_labels_unrecorded_candidates():
    for i in C.strip_cause_record(INCS)[:30]:
        cand, _ = C.reconcile(i)
        for c in cand:
            assert (c.record is None) == (c.source != "change-feed")


def test_reconciliation_finds_every_unrecorded_deploy():
    for i in C.strip_cause_record(INCS):
        c = next(x for x in i.changes if x.id == i.cause_id)
        if c.kind == "deploy":
            assert any(x.id == c.id for x in C.reconcile(i)[0])


def test_abstention_names_sources_without_history():
    hits = 0
    for i in C.strip_cause_record(INCS):
        cand, unseen = C.reconcile(i)
        r = C.rank_scoped(i, cand, G, unchecked=unseen, corroborate=True)
        if r.accused is None and unseen:
            assert all(u in r.reason for u in unseen)
            hits += 1
    assert hits > 0


def test_flag_case_named_only_after_reconciliation():
    f = C.flag_at_0200()
    assert C.rank_latest(f, C.feed_view(f)).accused == "D1"
    assert C.rank_scoped(f, C.feed_view(f), G, corroborate=True).accused is None
    cand, unseen = C.reconcile(f)
    assert C.rank_scoped(f, cand, G, unchecked=unseen, corroborate=True).accused == "F1"


def test_feed_digest_changes_with_the_feed():
    f = C.flag_at_0200()
    assert C.feed_digest(C.feed_view(f)) != C.feed_digest(C.reconcile(f)[0])


def test_audit_finds_exactly_the_designed_defects():
    au = T.audit(T.profiles())
    assert {n: set(v) for n, v in au["detail"].items()} == T.DESIGNED_FAILS


def test_one_percent_sampler_fails_the_audit():
    p = T.profiles()
    p["payments-authoriser"] = replace(p["payments-authoriser"], sampler=0.01)
    assert T.audit(p)["detail"]["payments-authoriser"] == ["sampler_ok"]


def test_abstention_at_one_percent_gives_reason_and_hypothesis():
    cul, reqs = T.requests(3)
    s = T.sample(reqs, 0.01, 7)
    b = T.sample(T.requests(3, 2027, slow_frac=0.0)[1], 0.01, 8)
    a = T.investigate(s, 0.01, False, baseline=b)
    assert a["abstained"] and "sampler 1%" in a["reason"] and a["hypothesis"].endswith("(unconfirmed)")


def test_tail_retention_keeps_every_slow_trace():
    _, reqs = T.requests(5)
    slow = sum(r[0] > T.SLOW_MS for r in reqs)
    assert sum(r[0] > T.SLOW_MS for r in T.sample(reqs, 0.01, 1, tail=True)) == slow


def test_baseline_attribution_right_at_full_sampling():
    cul, reqs = T.requests(2)
    b = T.requests(2, 2027, slow_frac=0.0)[1]
    assert T.attribute(reqs, b)["top"] == cul


def test_clock_offset_detected_and_corrected():
    o = T.ordering_run()
    assert o["first_to_fail_right_raw"] < o["n"] and o["right_after_correction"] == o["n"]
    assert abs(o["estimated_offset_ms"] - o["offset_ms"]) <= 50


def test_sli_dips_only_on_seeded_regression_days():
    sl = T.sli_run()
    top = max(x["sli"] for x in sl["series"])
    assert [x["day"] for x in sl["series"] if x["sli"] < top] == [9, 10, 11, 12, 20, 21]


def test_heavier_deploy_lag_lowers_deploy_cause_first():
    heavy = dict(C.LAG, deploy=(45 * 60, 1.0))
    fv = C.feed_view
    base = C.score(INCS, lambda i: C.rank_scoped(i, fv(i), G, corroborate=True))["by_kind"]["deploy"]["first"]
    h = C.generate(lag=heavy)
    assert C.score(h, lambda i: C.rank_scoped(i, fv(i), G, corroborate=True))["by_kind"]["deploy"]["first"] < base
