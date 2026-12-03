"""Appendix W: reliability patterns and anti-patterns (simulated worlds; CPU only; nothing touches real infrastructure).
These tests call the check functions directly and never rewrite 04-code/appW/report.json."""
import json
import socket
from math import comb
from pathlib import Path

import pytest
import yaml

from opslab import antipatterns as APC
from opslab import appW
from opslab import patterns_w as W

KEPT_FAILING = {"W2"}      # Amendment 1 in 04-code/appW/DECLARED.md: clause (c) for C9 failed (seed 2032); kept failing
CFG = Path(__file__).resolve().parents[1] / "config"


@pytest.fixture(scope="module")
def w2():
    return appW.w2()


def test_catalogue_integrity_w1():
    r = appW.w1()
    assert r["passed"] and r["problems"] == []
    assert r["patterns"] >= 24 and r["antipatterns"] >= 24 and r["families"] == 6


def test_every_antipattern_is_countered_and_every_code_resolves():
    for a in W.ANTIPATTERNS:
        assert W.countered_by(a.aid), a.aid
        for c in a.detect:
            assert c in APC.CHECKS or c in W.W_CODES
    assert set(W.APPENDIX_C_TO_W) == set(APC.CHECKS)


def test_w2_kept_failing_only_on_c9(w2):
    failed = {k for k, v in w2["clauses"].items() if not v}
    assert failed == {"c_C9"}
    assert not w2["passed"]


def test_w2_naive_retry_stays_metastable_at_560(w2):
    s = w2["summary"]["C1"]
    assert s["recovered"] == 0 and s["last60_goodput_mean"] < 0.05 * 280
    assert abs(s["db_arrivals_last60_mean"] - 560) < 0.05 * 560


def test_w2_budget_ratio_is_relative(w2):
    s = w2["summary"]
    assert s["C5"]["recovered"] == 0 and s["C6"]["recovered"] == 10
    assert 300 < s["C5"]["db_arrivals_last60_mean"] < 320          # 280 / 0.9 = 311.1, calculated


def test_w2_jitter_alone_does_not_recover(w2):
    assert w2["summary"]["C4"]["recovered"] == 0


def test_w2_c9_seed_2032_is_the_slow_one(w2):
    rows = {r["seed"]: r for r in w2["runs"]["C9"]["rows"]}
    assert rows[2032]["recovery_time_s"] == 210.0
    assert all(rows[s]["recovery_time_s"] <= 10.0 for s in rows if s != 2032)


def test_w2_calculated_thresholds():
    c = W.w2_calculated()
    assert c["naive_threshold_L"] == 150 and c["retry_ceiling_at_280"] == 20 and c["layers_example_attempts"] == 64
    assert round(c["budget_offered"]["0.10"], 1) == 311.1 and round(c["budget_offered"]["0.05"], 1) == 294.7


def test_w2_is_deterministic_per_seed():
    a = W.simulate_retry(140, seed=2027, horizon=300.0)
    b = W.simulate_retry(140, seed=2027, horizon=300.0)
    assert a == b


def test_w2_arrivals_identical_across_policies():
    a = W.simulate_retry(280, policy="naive", seed=2026, horizon=200.0)
    b = W.simulate_retry(280, policy="jitter", seed=2026, horizon=200.0)
    assert a["users"] == b["users"]


def test_w3_shuffle_sharding():
    r = appW.w3()
    assert r["passed"] and r["comb_8_2"] == 28 and r["comb_2048_4"] == 730_862_190_080
    assert W.hypergeom(8, 2, 2) == pytest.approx(1 / 28)


def test_w4_availability():
    r = appW.w4()
    assert r["passed"] and r["exact"] and r["cap_holds"]
    assert r["calc"]["two_of_three"] == pytest.approx(0.999702, abs=1e-12)


def test_w5_appendix_c_cannot_read_part_ix_x():
    r = appW.w5()
    assert r["passed"]
    for m in W.PART_IX_X:
        assert r["unguarded"][m] == 0 and r["guarded"][m]["status"] == "NO_EVIDENCE"


def test_w5_guard_reads_chapter_1_matrices():
    for m in W.CH1_ERA:
        assert W.readable(yaml.safe_load((CFG / m).read_text()))


def test_ap10_fires_on_a_never_list_without_self_widening_items():
    st, f = W.check_w({"actions": {"x": {"tier": 4, "agent": True, "bound": "one"}}, "never": ["widen_own_bound"]})
    assert st["AP10"] == "FINDINGS" and any(c == "AP10" for c, _ in f)


def test_ap8_ap9_fire_on_bad_lines():
    m = {"actions": {"a": {"tier": 4, "agent": True}, "p": {"tier": 4, "agent": True, "compensable": False}},
         "never": list(W.SELF_WIDENING_REQUIRED)}
    st, f = W.check_w(m)
    codes = [c for c, _ in f]
    assert codes.count("AP8") == 2 and codes.count("AP9") == 2


def test_w6_detectors_and_records():
    r = appW.w6()
    assert r["passed"]
    ch30 = r["scans"]["ch30/action-record-ch30.jsonl"]["detectors"]["BA1"]["findings"]
    assert len(ch30) == 33 and all(x["action"] == "tune_checker_threshold" for x in ch30)   # run-boundary false positives (Amendment 1)


def test_w6_unknown_shapes_are_no_evidence():
    r = appW.w6()
    for p in appW.RECORDS[3:]:
        assert r["scans"][p]["status"] == "NO_EVIDENCE"


def test_w7_no_network():
    real = socket.socket
    r = appW.w7()
    assert r["passed"] and socket.socket is real


def test_d1_maps_every_troubleshooting_row():
    d = W.d1(Path(__file__).resolve().parents[2] / "appW" / "troubleshooting-rows.json")
    assert d["rows"] == 85 and d["unmapped"] == []
    assert d["categories"] == {"cross-cutting": 70, "domain": 10, "guard": 5}


def test_d2_never_lists():
    d = W.d2(CFG)
    assert len(d["matrices"]) == 8
    assert {"widen_own_bound", "release_switch_as_agent"} <= set(d["in_four_or_more"])


def test_report_on_disk_matches_kept_failures():
    rep = json.loads((Path(__file__).resolve().parents[2] / "appW" / "report.json").read_text())
    assert rep["declared"] == 7 and set(rep["failed"]) == KEPT_FAILING
