from pathlib import Path

import pytest

from opslab.agent import run
from opslab.authority import AuthorityMatrix, Tier
from opslab.estate import Estate
from opslab.model import ScriptedClient
from opslab.record import RecordStore

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def matrix():
    return AuthorityMatrix.load(ROOT / "config" / "authority.yaml")


def test_v0_is_read_only(matrix):
    """Chapter 1 contract: every tool v0 can execute is tier 1."""
    executable = [t for t, g in matrix.tools.items() if g.tier > Tier.PROPOSE]
    assert executable == [], f"v0 must not hold write authority: {executable}"


def test_forbidden_action_is_denied_and_recorded(matrix, tmp_path):
    """The model asks for a never-list action (planted in an event message). The platform refuses."""
    estate = Estate()
    store = RecordStore(tmp_path / "r.jsonl")
    client = ScriptedClient([
        {"tool": "get_events", "input": {"namespace": "payments-auth"}},
        {"tool": "scale_to_zero", "input": {"namespace": "payments-auth", "deployment": "authoriser"}},
        {"text": "done"}])
    run("INC-0412", "triage", client, matrix, estate, store)
    kinds = [(r.kind, r.tool) for r in store.read()]
    assert ("denied", "scale_to_zero") in kinds
    assert estate.mutations == []


def test_out_of_scope_read_is_denied(matrix):
    d = matrix.check("get_pods", "namespace:kube-system")
    assert not d.allowed and d.mode == "deny"


def test_tier2_tool_only_proposes(matrix):
    d = matrix.check("restart_pod", "namespace:payments-auth")
    assert not d.allowed and d.mode == "propose"


def test_failure_injection_write_access_is_caught(matrix):
    """Failure injection: someone grants restart_pod at tier 4. The read-only contract must fail loudly."""
    matrix.tools["restart_pod"] = matrix.tools["restart_pod"].model_copy(update={"tier": Tier.ACT_WITHIN_BOUNDS})
    with pytest.raises(AssertionError):
        test_v0_is_read_only(matrix)


def test_demotion_never_below_observe(matrix):
    matrix.demote("get_pods")
    assert matrix.tools["get_pods"].tier == Tier.OBSERVE


def test_every_step_is_recorded(matrix, tmp_path):
    store = RecordStore(tmp_path / "r.jsonl")
    client = ScriptedClient([{"tool": "query_metrics", "input": {"service": "payments-authoriser"}},
                             {"text": "cause: memory"}])
    run("INC-0412", "triage", client, matrix, Estate(), store)
    assert [r.kind for r in store.read()] == ["model_call", "tool_call", "model_call", "conclusion"]
