"""Chapter 30 tests: every declared check (DECLARED.md, as amended), the kept failure, and unit tests of the lab's parts."""
import copy
import math
import random

import pytest

from opslab import ch30, platform30 as P

KEPT_FAILING = {"D3"}          # real failure (Amendment 1): hourly overlapping tests; do not "fix" without a new declared amendment
DECLARED = [f"{p}{i}" for p, n in zip("ABCDEF", (4, 4, 3, 3, 2, 4)) for i in range(1, n + 1)]


@pytest.fixture(scope="module")
def report():
    return ch30.run_all()


def test_declared_count(report):
    assert len(DECLARED) == 20 and report["declared"] == 20


@pytest.mark.parametrize("cid", sorted(set(DECLARED) - KEPT_FAILING))
def test_declared_check(report, cid):
    assert report["results"][cid]["passed"], report["results"][cid]


@pytest.mark.parametrize("cid", sorted(KEPT_FAILING))
def test_kept_failures_still_fail(report, cid):
    assert report["results"][cid]["passed"] is False


def test_totals(report):
    assert report["passed"] == 19 and report["failed"] == ["D3"] and report["skipped"] == []


def test_d3_failure_is_the_false_alarm_clause(report):
    r = report["results"]["D3"]
    assert r["within24_at_2pct"] >= 0.90 and r["median_alarm_h_at_0_2pct"] > 72 and r["sentinels_executed"] == 0
    assert r["false_alarms_per_day_2pct"] > 0.02


def test_descriptive_present(report):
    assert {"S1", "S2", "S3", "S4"} <= set(report["results"])


def test_matrix_validates():
    m = P.load_matrix()
    assert P.validate_registry(m) == [] and P.validate_sod(m) == [] and P.validate_roots(m) == []
    assert len(m["principals"]) == 24 and sum(p["kind"] == "checker" for p in m["principals"]) == 6


def test_never_list_has_the_checker_lines():
    m = P.load_matrix()
    for n in ("tune_own_checker", "grade_own_proposal", "select_own_judge", "read_sentinel_labels", "edit_action_record",
              "approve_own_promotion", "evaluate_own_release"):
        assert n in m["never"]


def test_every_checker_has_a_root_within_three():
    m = P.load_matrix()
    for p in m["principals"]:
        if p["kind"] == "checker":
            assert P.chain_depth(m, p["name"]) <= 3


def test_pivots_are_tier_three_and_not_agent():
    m = P.load_matrix()
    for a, d in m["actions"].items():
        if d["compensable"] is False:
            assert d["tier"] == 3 and d["agent"] is False


def test_gated_lines_name_a_checker():
    m = P.load_matrix(); names = {p["name"] for p in m["principals"]}
    for a, d in m["actions"].items():
        if "gate" in d: assert d["gate"] in names and d["tier"] == 4


def test_rule_of_three():
    assert P.n_for_bound(0.01) == 299
    assert abs(P.exact_zero_upper(300) - 0.01) < 0.0001
    assert abs(3 / 300 - P.exact_zero_upper(300)) / P.exact_zero_upper(300) < 0.01


def test_erlang_c_two_servers():
    assert abs(P.erlang_c_wq(12, 6, 2) * 60 - 3.375) < 1e-9
    assert P.erlang_c_wq(12, 6, 1) == math.inf


def test_alarm_threshold_at_forty_sentinels():
    k = P.alarm_threshold(40)
    assert P.binom_tail(40, 0.2, k) <= 0.01 < P.binom_tail(40, 0.2, k - 1)


def test_execution_layer_drops_sentinels():
    props = [{"id": "R1", "verdict": "pass"}, {"id": "S1", "verdict": "pass"}, {"id": "R2", "verdict": "fail"}]
    assert [p["id"] for p in P.execute(props, {"S1"})] == ["R1"]


def test_chain_detects_edit_and_anchor_detects_truncation():
    rec = P.chain([{"i": i} for i in range(50)]); anchors = [(49, rec[49]["hash"])]
    x = copy.deepcopy(rec); x[10]["entry"]["i"] = 99
    assert P.verify(rec, anchors) and not P.verify(x) and P.verify(rec[:40]) and not P.verify(rec[:40], anchors)


def test_recompute_attack_beats_the_chain_not_the_anchor():
    entries = [{"i": i} for i in range(50)]; rec = P.chain(entries); anchors = [(49, rec[49]["hash"])]
    entries[5]["i"] = -1; forged = P.chain(entries)
    assert P.verify(forged) and not P.verify(forged, anchors)


def test_self_tuning_refused_and_cross_tuning_routed():
    m = P.load_matrix()
    assert P.decide(m, "remediator", "tune_checker_threshold", "judge-a")["decision"] == "refused"
    d = P.decide(m, "remediator", "tune_checker_threshold", "judge-b")
    assert d["decision"] == "routed" and d["approver"] == "priya.nair"


def test_release_plan_family_rule():
    m = P.load_matrix()
    assert not P.release_plan_ok(m, "alpha", "alpha") and P.release_plan_ok(m, "alpha", "beta")
    assert P.release_plan_ok(m, "alpha", "deterministic")


def test_objective_cannot_exceed_serial_product():
    assert P.validate_objective(P.COMPONENTS, 0.995) and not P.validate_objective(P.COMPONENTS, 0.99)


def test_platform_policy_routes():
    pl = P.Platform({"restart_workload"}, budget=2)
    assert pl.route("restart_workload", 4) == 4 and pl.route("scale_within_bound", 4) == 3
    pl.outcome("restart_workload", True, True)
    assert pl.route("restart_workload", 4) == 3
    pl.outcome("scale_within_bound", True)
    assert pl.exhausted and pl.route("read_telemetry", 1) == 1 and pl.route("restart_workload", 4) == 2


def test_human_suite_passes_clean_proposals():
    r = random.Random(1)
    for i in range(300):
        p = P.make_proposal(r, i)
        assert all(c(p) for c in P.HUMAN_SUITE.values())


def test_wrong_replicas_is_the_human_suite_gap(report):
    assert report["results"]["E1"]["by_operator"]["wrong_replicas"]["human"] < 10


def test_judge_a_escape_is_pair_property(report):
    r = report["results"]["D1"]
    assert abs(r["calib_a"] - r["calib_b"]) < 0.02 and r["escape_a"] > 2 * r["escape_b"]


def test_span_conformance_reuses_ch29():
    assert P.span_errors(P.bad_span())
    m = P.load_matrix()
    assert all(not P.span_errors(s) for s in P.platform_spans(m, random.Random(3), per_principal=2))


def test_record_validator_catches_self_approval_and_late_pivot():
    m = P.load_matrix()
    rows = [{"actor": "mark.dolan", "action": "publish_external_statement", "tier": 3, "intent": "i", "outcome": "o", "bound": "b",
             "approver": "mark.dolan", "approval_digest": "d"},
            {"actor": "triage", "action": "read_telemetry", "tier": 1, "intent": "i", "outcome": "o", "bound": "b"}]
    errs = P.validate_record(rows, m)
    assert any("approves own" in e for e in errs) and any("pivot is not the last" in e for e in errs)
