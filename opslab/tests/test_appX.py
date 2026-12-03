"""Tests for Appendix X: Reference implementation deployment guide (opslab.deploy_x)."""
from __future__ import annotations

import json
import socket
from pathlib import Path

import pytest

from opslab import deploy_x as DX

REPO_ROOT = Path(__file__).resolve().parents[3]
APPX_DIR = REPO_ROOT / "04-code" / "appX"

# Declared kept-failing check (Amendment 1 in 04-code/appX/DECLARED.md):
# X6 clause e (R5_tight_rto_draining) breaches the 180 s rollback RTO ceiling on 4 of 10 seeds.
KEPT_FAILING = {"X6"}


def test_x1_manifest_schema():
    res = DX.check_x1_schema(APPX_DIR)
    assert res["passed"] is True, res["errors"]
    assert res["parsed_files"] == len(DX.MANIFEST_CATALOGUE)
    assert res["resolved_cross_service_urls"] >= 8


def test_x2_security_posture_and_negative_corpus():
    res = DX.check_x2_security_posture(APPX_DIR)
    assert res["passed"] is True, res["prod_findings"]
    assert res["workloads_audited"] == 11
    assert res["recall"] == 1.0
    assert res["precision"] == 1.0
    assert all(c["exact_match"] for c in res["negative_corpus"])


def test_x3_network_isolation_and_switch_rbac():
    res = DX.check_x3_network_rbac(APPX_DIR)
    assert res["passed"] is True, res["errors"]
    assert set(res["default_deny_namespaces"]) == set(DX.CANONICAL_NAMESPACES)
    assert res["switch_namespace"] == "governance"
    assert res["switch_service_account"] == "switch-operator"
    assert "postgres" not in res["agent_egress_targets"]
    assert "switch-controller" not in res["agent_egress_targets"]


def test_x4_secret_hygiene_and_spiffe():
    res = DX.check_x4_secrets(APPX_DIR, REPO_ROOT / "04-code" / "opslab" / "config")
    assert res["passed"] is True, res["repo_findings"]
    assert res["repo_findings"] == []
    assert res["recall"] == 1.0
    assert res["precision"] == 1.0
    assert res["external_secrets"] >= 1
    assert res["spiffe_workloads"] == res["total_workloads"]


def test_x5_probe_pdb_and_headroom_arithmetic():
    res = DX.check_x5_sizing(APPX_DIR)
    assert res["passed"] is True
    assert all(w["probe_ok"] and w["pdb_ok"] for w in res["workloads"])
    assert res["cpu_headroom_factor"] >= res["min_headroom_factor"]
    assert res["mem_headroom_factor"] >= res["min_headroom_factor"]


def test_x6_rollout_clauses_and_kept_failing():
    res = DX.check_x6_rollout_sim()
    cl = res["clauses"]
    assert cl["a_R1_clean"] is True
    assert cl["b_R2_probe_regression"] is True
    assert cl["c_R3_switch_miswired"] is True
    assert cl["d_R4_record_sink_down"] is True
    # Kept failing per Amendment 1 — do not "fix" without a new declared amendment
    assert cl["e_R5_tight_rto_draining"] is False
    assert res["passed"] is False
    assert res["summary"]["R5_tight_rto_draining"]["exceeding_seeds"] == [2028, 2029, 2032, 2034]


def test_x7_reproducibility_and_lockfile():
    res = DX.check_x7_reproducibility(REPO_ROOT)
    assert res["passed"] is True, res["errors"]


def test_x8_zero_side_effects_with_sockets_disabled(monkeypatch):
    def _deny_socket(*args, **kwargs):
        raise RuntimeError("network sockets disabled for X8 verification")

    monkeypatch.setattr(socket, "socket", _deny_socket)
    res = DX.check_x8_no_side_effects(REPO_ROOT / "04-code" / "opslab" / "src" / "opslab")
    assert res["passed"] is True, res["import_violations"]
    assert res["import_violations"] == []


def test_run_all_matches_saved_report_and_kept_failing():
    rep_live, events = DX.run_all(REPO_ROOT)
    assert set(rep_live["failed"]) == KEPT_FAILING
    assert rep_live["declared"] == 8
    assert len(rep_live["passed"]) == 7
    assert len(events) > 0

    saved = json.loads((APPX_DIR / "report.json").read_text(encoding="utf-8"))
    assert saved["failed"] == rep_live["failed"]
    assert saved["passed"] == rep_live["passed"]
    assert saved["results"] == rep_live["results"]
    assert saved["D1"] == rep_live["D1"]
