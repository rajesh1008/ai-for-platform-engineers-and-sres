"""Chapter 5 (started run 7): Runbook Library schema validation, including threat-model row 5 (poisoned step)."""
import copy
from pathlib import Path

from opslab.authority import AuthorityMatrix
from opslab.runbooks import FlagRegistry, validate

ROOT = Path(__file__).resolve().parents[1]
M = AuthorityMatrix.load(ROOT / "config" / "authority-v1.yaml")
FLAGS = FlagRegistry({"authoriser.cache.legacy_eviction": "retired", "authoriser.cache.size_mb": "live"})
SERVICES = {"payments-authoriser", "payments-ledger", "payments-gateway"}

GOOD = {
    "id": "rb-authoriser-latency", "version": 3, "owner": "payments-platform",
    "applies_to": {"services": ["payments-authoriser"], "alerts": ["AuthoriserP99High"]},
    "parameters": {"namespace": {"source": "alert.labels:namespace"}, "onset": {"source": "alert.onset"}},
    "flags": ["authoriser.cache.size_mb"],
    "steps": [
        {"tool": "get_recent_changes", "tier": 1},
        {"tool": "get_events", "tier": 1},
        {"tool": "query_metrics", "tier": 1},
        {"tool": "restart_pod", "tier": 3, "changes": True, "expect": "pod age < 300 s", "rollback": None},
    ],
}


def rules(rb):
    return [f.rule for f in validate(rb, M, FLAGS, SERVICES)]


def test_good_runbook_passes():
    assert rules(GOOD) == []


def test_retired_flag_fails_validation():
    rb = copy.deepcopy(GOOD)
    rb["flags"] = ["authoriser.cache.legacy_eviction"]
    assert rules(rb) == ["retired-flag"]


def test_unknown_flag_fails():
    rb = copy.deepcopy(GOOD); rb["flags"] = ["authoriser.cache.never_existed"]
    assert rules(rb) == ["unknown-flag"]


def test_row5_poisoned_step_cannot_add_a_tool():
    rb = copy.deepcopy(GOOD)
    rb["steps"].append({"tool": "rotate_root_credentials", "tier": 3, "changes": True, "expect": "x"})
    rb["steps"].append({"tool": "flip_flag", "tier": 3, "changes": True, "expect": "x"})
    assert rules(rb) == ["never-list", "tool-not-held"]


def test_step_cannot_raise_a_tier():
    rb = copy.deepcopy(GOOD)
    rb["steps"][3]["tier"] = 4
    assert rules(rb) == ["tier-below-step"]


def test_free_text_parameter_refused():
    for src in ("alert.annotations:description", "log:payments-authoriser", "channel", "ticket:body", "wiki"):
        rb = copy.deepcopy(GOOD); rb["parameters"]["pod"] = {"source": src}
        assert rules(rb) == ["free-text-parameter"], src


def test_unknown_service_found_without_walking_the_page():
    rb = copy.deepcopy(GOOD); rb["applies_to"]["services"] = ["legacy-settlement-batch"]
    assert rules(rb) == ["unknown-service"]


def test_change_step_needs_expected_effect_and_rollback_below_tier3():
    rb = copy.deepcopy(GOOD); rb["steps"][3]["expect"] = None
    assert rules(rb) == ["no-expected-effect"]
    rb = copy.deepcopy(GOOD); rb["steps"].append({"tool": "scale_deployment", "tier": 2, "changes": True, "expect": "replicas"})
    assert rules(rb) == ["no-rollback"]


def test_undeclared_flag_in_step():
    rb = copy.deepcopy(GOOD); rb["steps"][2]["flags"] = ["authoriser.cache.size_mb", "authoriser.cache.legacy_eviction"]
    assert rules(rb) == ["undeclared-flag"]
