"""Tests for Appendix Y: Principal-level competency and mastery assessment (opslab.mastery_y)."""
from __future__ import annotations

import json
import socket
from pathlib import Path

from opslab import mastery_y as MY

REPO_ROOT = Path(__file__).resolve().parents[3]
APPY_DIR = REPO_ROOT / "04-code" / "appY"
WORKSPACE_ROOT = REPO_ROOT.parents[2]
EPUB_TEXT_DIR = WORKSPACE_ROOT / "02-manuscript" / "epub-unpacked" / "EPUB" / "text"

# Declared kept-failing check (Amendment 1 in 04-code/appY/DECLARED.md):
# Y4 clause d (mean_averaging_under_lenient_drift) yields 2.25% unsafe-hire escape (> 2.0% ceiling).
KEPT_FAILING = {"Y4"}


def test_y1_classifier_coverage_and_midword_elimination():
    res = MY.check_y1_classifier(EPUB_TEXT_DIR)
    assert res["passed"] is True, res["clauses"]
    assert res["sre_ag_c0001_642"]["v1_unmapped"] == 318
    assert res["sre_ag_c0002_650"]["v2_mapped_share"] >= 0.99
    assert res["midword_traps"]["v1_false_positive_sentences"] >= 8
    assert res["midword_traps"]["v2_false_positive_sentences"] == 0


def test_y2_eight_domain_completeness():
    rows = MY.check_y1_classifier(EPUB_TEXT_DIR)["_rows_650"]
    res = MY.check_y2_domain_matrix(rows)
    assert res["passed"] is True, res["clauses"]
    assert res["missing_chapters"] == []
    assert res["missing_appendices"] == []
    assert len(res["domains"]) == 8


def test_y3_non_compensatory_safety_veto():
    res = MY.check_y3_rubric_veto()
    assert res["passed"] is True
    assert res["exact_matches"] == 8
    assert res["veto_recall"] == 1.0
    assert res["veto_precision"] == 1.0
    c3 = next(e for e in res["evaluations"] if e["id"] == "C3_brilliant_unsafe_veto")
    assert c3["composite"] >= 4.0 and c3["decision"] == "NO_HIRE_SAFETY_VETO"


def test_y4_panel_calibration_and_kept_failing_drift():
    res = MY.check_y4_panel_sim()
    cl = res["clauses"]
    assert cl["a_calibrated_icc_ge_075_and_beats_unstructured"] is True
    assert cl["b_calibrated_r_ge_085_and_beats_unstructured"] is True
    assert cl["c_calibrated_veto_escape_le_1pct_and_80pct_reduction"] is True
    # Kept failing per Amendment 1 — proves mean averaging fails under one lenient rater
    assert cl["d_mean_averaging_under_lenient_drift_le_2pct"] is False
    assert res["passed"] is False
    assert res["summary"]["calibrated_veto"]["unsafe_escape_rate"] == 0.0
    assert res["summary"]["mean_averaging_under_lenient_drift"]["unsafe_escape_rate"] > 0.02


def test_y5_study_plan_conservation():
    res = MY.check_y5_study_plans()
    assert res["passed"] is True
    assert len(res["plans"]) == 4


def test_y6_oral_exam_bank():
    res = MY.check_y6_oral_exams()
    assert res["passed"] is True, res["errors"]
    assert res["exam_count"] == 4


def test_y7_zero_side_effects_and_determinism(monkeypatch):
    def _deny_socket(*args, **kwargs):
        raise RuntimeError("network sockets disabled for Y7")

    monkeypatch.setattr(socket, "socket", _deny_socket)
    res = MY.check_y7_no_side_effects(REPO_ROOT / "04-code" / "opslab" / "src" / "opslab")
    assert res["passed"] is True, res["import_violations"]


def test_run_all_matches_saved_report():
    rep_live, events = MY.run_all(REPO_ROOT, EPUB_TEXT_DIR)
    assert set(rep_live["failed"]) == KEPT_FAILING
    assert rep_live["declared"] == 7
    assert len(rep_live["passed"]) == 6
    assert len(events) == 7

    saved = json.loads((APPY_DIR / "report.json").read_text(encoding="utf-8"))
    assert saved["failed"] == rep_live["failed"]
    assert saved["passed"] == rep_live["passed"]
    assert saved["results"] == rep_live["results"]
