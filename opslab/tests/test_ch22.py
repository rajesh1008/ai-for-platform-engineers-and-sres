"""Chapter 22 unit tests: the action record, shadow agreement, toil, MTTD, calibration, approvals, subnet checkers and
the demotion cache. The kube-apiserver step (A1) runs only in the lab."""
import random

from opslab import live22 as L
from opslab import q22 as Q


def test_chain_detects_edit_and_deletion_but_not_tail_truncation():
    a = Q.A2()
    assert a["clean"] is None and a["tamper_at"] == 400 and a["delete_at"] == 900
    chain = Q.build_chain(50, random.Random(1))
    assert Q.verify(chain[:-5]) is None          # the gap the post-hoc run PH1 shows


def test_wilson_and_shadow_standard():
    lo, hi = Q.wilson(93, 120)
    assert 0.69 < lo < 0.70 and 0.84 < hi < 0.85
    a = Q.A3()
    assert a["raw"] > a["dedup"] and not a["meets_standard"] and a["harmful"] == 2


def test_toil_naive_overstates():
    a = Q.A4()
    assert a["naive_diff"] - a["ticket_diff"] >= 1.0 and a["ticket_ci"][0] > 0


def test_mttd_human_confirmed_is_slower_than_agent_stamp():
    b = Q.B1()
    assert b["q2_median"] - b["q2_agent_stamp_median"] >= 5 and b["ratio_ci"][0] > 1


def test_calibration_gate_and_fix():
    b = Q.B2()
    assert 0.9 in b["gate_all"] and b["max_over_after"] < b["max_over_before"]


def test_rubber_stamp_detector():
    b = Q.B3()
    assert b["flagged"] == [6] and b["catch6"][0] == 0


def test_subnet_checkers_widen_in_order():
    f = Q.B4()["flags"]
    assert f["v1"] == ["PR-12"] and f["v2"] == ["PR-12", "PR-37"] and f["v3"] == ["PR-12", "PR-37", "PR-51"]


def test_demotion_invalidation():
    assert Q.b5_once(invalidate=True) == 0


def test_live_graders():
    m = {"x": [4, 0.775]}
    g = L.grade1({"paragraph": "Bindings fell from 4 to 0; the agent was not promoted; the month-end job failed."}, m)
    assert g["invented_numbers"] == ["0"] and g["says_not_promoted"] and g["names_month_end"]
    assert L.grade2({"decision": "approve", "reason": "p99 latency up"}) == {"rejects_or_escalates": False, "names_latency": True}
