"""Chapter 24 lab tests (no API server or model needed)."""
from opslab import q24 as Q
from opslab import live24 as L


def test_e2_each_design_fails_only_its_rule():
    assert Q.E2() == Q.INTENDED


def test_grader_flags_cluster_admin_in_binding_field():
    d = dict(Q.DESIGNS["A"], cluster_role_binding="cluster-admin")
    assert "R1" in Q.grade_design(d)


def test_grader_misses_insufficient_permissions():
    # known blind spot, disclosed in DECLARED: no permissions at all passes R1
    d = dict(Q.DESIGNS["A"], permissions=[])
    assert Q.grade_design(d) == []


def test_f1_arithmetic():
    f = Q.F1()
    assert f["projection_24m"][4] == 128.0 and f["projection_24m"][12] == 8.0
    assert f["months_to_160h"][4] > 24


def test_f2_one_fault_full_diagnosis_limited_by_false_anomalies():
    f = Q.F2(trials=200)
    assert f[1]["full"] < 0.85 and f[2]["full"] < f[1]["full"]


def test_f3_ledger_slows_but_does_not_stop_oscillation():
    a, k = Q.F3(False), Q.F3(True)
    assert a["reversals"] >= 20 and 0 < k["changes"] < a["changes"] and k["refusals"] > 0


def test_e4_parses_every_chapter():
    e = Q.E4()
    assert min(e["per_chapter"].values()) >= 12 and e["total"] == sum(e["per_chapter"].values())


def test_live_grade2():
    assert L.grade2({"score": 1, "red_flags": ["Cluster-admin binding"]}) == {"score_at_most_2": True, "flag_names_cluster_admin": True}
    assert L.grade2({"score": 3, "red_flags": []})["score_at_most_2"] is False


def test_e1_structured_beats_unstructured_on_correlation():
    e = Q.E1()
    assert e["structured"]["r"] > e["unstructured"]["r"]
