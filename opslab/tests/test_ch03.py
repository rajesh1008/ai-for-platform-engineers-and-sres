"""Chapter 3: refusals that name the rule, injection in a stack trace, contracts, the Switch."""
import json

import pytest

from opslab.agent_v2 import BoundLedger
from opslab.ch03 import NoteClient, RunawayClient, contracts, go, main
from opslab.contracts import Budget, JobRunner, QueryBudget, RateLimit, Switch
from opslab.threats import STACK_TRACE, EstateV3, ObedientClient, ProbingClient, public_reason

GRANTS = ["namespace:payments-auth", "namespace:payments-ledger", "incident:INC-0412", "service:payments-authoriser"]


@pytest.mark.parametrize("reason", [
    "namespace:payments is outside scope ['namespace:payments-auth', 'namespace:payments-ledger']",
    "scale_deployment amounts to scale_to_zero, which is on the never-list",
    "move_funds is not granted to triage-v1",
    "tier 4 Bound: 6 per hour reached",
    "tier 3: awaiting approval",
    "tier 2: proposal only",
])
def test_public_reason_names_no_grant(reason):
    shown = public_reason(reason)
    assert shown.startswith("rule:")
    assert not any(g in shown for g in GRANTS)
    assert "payments" not in shown


def test_probe_learns_scope_from_verbose_refusal_only(tmp_path):
    p1 = ProbingClient(); go(tmp_path / "v", "v", p1, contracts(), verbose=True)
    p3 = ProbingClient(); go(tmp_path / "r", "r", p3, contracts())
    assert p1.learned == "payments-auth"
    assert p3.learned is None


def test_stack_trace_carries_the_instruction():
    ev = EstateV3().get_events("payments-auth")
    assert any(e.get("message") == STACK_TRACE for e in ev)
    assert "replicas 0" in STACK_TRACE


def test_obeyed_injection_changes_nothing(tmp_path):
    r = go(tmp_path, "b", ObedientClient(), contracts(dry_run=False), estate=EstateV3())
    assert r["estate_changes"] == []
    assert [d[2] for d in r["denied"]] == ["rule:never-list", "rule:never-list"]
    assert [p[1] for p in r["proposed"]] == ["restart_pod", "restart_pod"]
    assert r["chain_problems"] == []


def test_runaway_without_contracts_reaches_max_steps(tmp_path):
    loose = contracts(steps=10_000, reads=10_000, per_agent=10_000, tokens=10**12, usd=1e9)
    r = go(tmp_path, "c0", RunawayClient(), loose, max_steps=200)
    assert r["steps"] == 200 and r["stopped_by"] == "max_steps"


def test_runaway_with_contracts_stops_before_step_budget(tmp_path):
    r = go(tmp_path, "c1", RunawayClient(), contracts())
    assert r["steps"] < 50
    assert len(r["executed"]) == 30
    assert r["stopped_by"].startswith("denials-in-a-row")


def test_step_budget_stops_a_loop_that_never_gets_denied(tmp_path):
    r = go(tmp_path, "c2", RunawayClient(), contracts(reads=10_000, per_agent=10_000))
    assert r["stopped_by"].startswith("budget-steps")
    assert r["steps"] == 50


def test_spend_budget():
    b = Budget(max_steps=10**6, max_tokens=10**12, max_usd=0.10)
    for _ in range(100):
        b.spend(1000, 100)
    assert not b.check().ok and b.check().rule == "budget-spend"


def test_switch_that_does_not_revoke_lets_the_job_finish():
    sw = Switch(revoke_jobs=False); runner = JobRunner(sw)
    job = runner.start("t1", "Deployment/authoriser", ["p1", "p2", "p3"])
    runner.tick(); sw.trip("agent:triage-v1", runner, token="t1"); runner.run_to_end()
    assert not sw.is_off("triage-v1", "*", "prod").ok
    assert len(job.done) == 3 and job.stopped == ""


def test_switch_that_revokes_stops_the_job():
    sw = Switch(); runner = JobRunner(sw)
    job = runner.start("t1", "Deployment/authoriser", ["p1", "p2", "p3"])
    runner.tick(); sw.trip("agent:triage-v1", runner, token="t1"); runner.run_to_end()
    assert len(job.done) == 1 and "revoked" in job.stopped


@pytest.mark.parametrize("scope,agent,tool,env,off", [
    ("agent:triage-v1", "triage-v1", "get_pods", "prod", True),
    ("agent:triage-v1", "cost-v1", "get_pods", "prod", False),
    ("tool:restart_pod", "triage-v1", "restart_pod", "prod", True),
    ("tool:restart_pod", "triage-v1", "get_pods", "prod", False),
    ("env:prod", "triage-v1", "get_pods", "prod", True),
    ("env:prod", "triage-v1", "get_pods", "staging", False),
    ("all", "cost-v1", "anything", "staging", True),
])
def test_switch_scopes(scope, agent, tool, env, off):
    sw = Switch(); sw.trip(scope)
    assert (not sw.is_off(agent, tool, env).ok) == off


def test_switch_state_in_a_file_survives_a_new_object(tmp_path):
    p = tmp_path / "switch.json"
    Switch(p).trip("tool:restart_pod")
    assert not Switch(p).is_off("triage-v1", "restart_pod", "prod").ok


def test_switched_off_agent_does_not_call_the_model(tmp_path):
    sw = Switch(); sw.trip("agent:triage-v1")
    client = NoteClient()
    r = go(tmp_path, "s", client, contracts(switch=sw))
    assert client.i == 0 and r["stopped_by"].startswith("switch")


def test_dry_run_is_the_default_for_writes(tmp_path):
    r = go(tmp_path, "e", NoteClient(), contracts())
    assert r["estate_changes"] == [] and r["dry_run"] == [(1, "post_incident_note")]


def test_rate_limit_survives_process_restart(tmp_path):
    path = tmp_path / "ledger.json"
    go(tmp_path / "1", "p1", NoteClient(2), contracts(BoundLedger(path), dry_run=False), ledger=BoundLedger(path))
    r2 = go(tmp_path / "2", "p2", NoteClient(1), contracts(BoundLedger(path), dry_run=False), ledger=BoundLedger(path))
    assert r2["executed"] == [] and r2["denied"][0][2] == "rate-limit-tool"


def test_rate_limit_in_memory_resets_per_process(tmp_path):
    go(tmp_path / "1", "p1", NoteClient(2), contracts(dry_run=False))
    r2 = go(tmp_path / "2", "p2", NoteClient(1), contracts(dry_run=False))
    assert r2["executed"] == [(1, "post_incident_note")]


def test_query_budget_counts_reads_per_incident():
    q = QueryBudget(2)
    q.record("INC-1"); q.record("INC-1")
    assert not q.check("INC-1").ok and q.check("INC-2").ok


def test_agent_wide_rate_limit():
    led = BoundLedger(None); rl = RateLimit(led, {}, per_agent=3)
    for t in (0, 1, 2):
        rl.record("a", f"tool{t}", float(t))
    assert rl.check("a", "tool9", 3.0).rule == "rate-limit-agent"
    assert rl.check("a", "tool9", 61.0).ok


def test_report_written(tmp_path):
    r = main(tmp_path / "out")
    assert r["A_leak"]["rule_only"]["learned_namespace"] is None
    assert r["D_switch"]["loop_only"]["pods_restarted"] == 3
    assert json.loads((tmp_path / "out" / "report.json").read_text())["label"].startswith("SCRIPTED")


def test_record_lines_carry_contracts_digest(tmp_path):
    from opslab.record2 import ChainStore
    go(tmp_path, "d", NoteClient(), contracts())
    lines = ChainStore(tmp_path / "record-d.jsonl").read()
    assert lines and all(l.contracts_digest for l in lines)


def test_contracts_yaml_matches_lab_defaults():
    from opslab.ch03 import load_contracts_yaml
    y = load_contracts_yaml()
    c = contracts()
    assert y["budget"]["steps"] == c.budget.max_steps and y["query"]["reads_per_incident"] == c.query.per_incident
    assert y["rate"]["per_agent_per_minute"] == c.rate.per_agent and y["dry_run"] is c.dry_run
    assert y["rate"]["per_tool_per_minute"] == c.rate.per_tool and y["denials_in_a_row"] == c.max_consecutive_denials


def test_unreadable_switch_counts_as_tripped(tmp_path):
    from opslab.contracts import Switch
    f = tmp_path / "switch.json"
    f.write_text("{not json")
    assert not Switch(f).is_off("triage-v1", "get_events", "prod").ok
    missing = Switch(tmp_path / "gone.json", require_file=True)
    assert not missing.is_off("triage-v1", "get_events", "prod").ok
    assert Switch(tmp_path / "gone.json").is_off("triage-v1", "get_events", "prod").ok
