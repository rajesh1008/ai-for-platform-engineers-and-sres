"""Tests for Appendix Z: Research evidence and reproducibility register (opslab.register_z)."""
from __future__ import annotations

import json
import socket
from pathlib import Path

from opslab import register_z as RZ

REPO_ROOT = Path(__file__).resolve().parents[3]
APPZ_DIR = REPO_ROOT / "04-code" / "appZ"
WORKSPACE_ROOT = REPO_ROOT.parents[2]
EPUB_TEXT_DIR = WORKSPACE_ROOT / "02-manuscript" / "epub-unpacked" / "EPUB" / "text"


def test_z1_artifact_manifest():
    res = RZ.check_z1_artifact_manifest(REPO_ROOT)
    assert res["passed"] is True, res["missing_required_declared"]
    assert res["units_audited"] >= 37


def test_z2_six_tier_register():
    res = RZ.check_z2_evidence_register()
    assert res["passed"] is True, res["errors"]
    assert res["total_entries"] >= 40


def test_z3_historical_discrepancies():
    res = RZ.check_z3_historical_discrepancies(REPO_ROOT, EPUB_TEXT_DIR)
    assert res["passed"] is True
    assert res["discrepancies_audited"] == 6


def test_z4_kept_failing_registry():
    res = RZ.check_z4_kept_failing_registry(REPO_ROOT)
    assert res["passed"] is True, res["missing"]
    assert res["kept_failing_units"] == 8


def test_z5_environment_disclosure():
    res = RZ.check_z5_environment_disclosure()
    assert res["passed"] is True
    assert "CPU-only" in res["gpu_disclosure"]


def test_z6_zero_side_effects(monkeypatch):
    def _deny_socket(*args, **kwargs):
        raise RuntimeError("network sockets disabled for Z6")

    monkeypatch.setattr(socket, "socket", _deny_socket)
    res = RZ.check_z6_no_side_effects(REPO_ROOT / "04-code" / "opslab" / "src" / "opslab")
    assert res["passed"] is True, res["import_violations"]


def test_run_all_matches_saved_report():
    rep_live, events = RZ.run_all(REPO_ROOT, EPUB_TEXT_DIR)
    assert rep_live["failed"] == []
    assert rep_live["declared"] == 6
    assert len(events) == 6
    saved = json.loads((APPZ_DIR / "report.json").read_text(encoding="utf-8"))
    assert saved["failed"] == rep_live["failed"]
    assert saved["results"]["Z2"] == rep_live["results"]["Z2"]
    assert saved["results"]["Z4"] == rep_live["results"]["Z4"]
