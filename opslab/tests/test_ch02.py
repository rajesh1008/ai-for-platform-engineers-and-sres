"""Chapter 2: baseline computation, Record v2, Replay Harness."""
import json
from pathlib import Path

import pytest

from opslab import baseline, history
from opslab.agent_v2 import BoundLedger
from opslab.ch02b import CH01, SCRIPT, agent_run, demote_note, replayer
from opslab.model import ScriptedClient
from opslab.record2 import BlobStore, ChainStore, reconcile, redact
from opslab.replay import full_replay, gate_replay_v1

ROOT = Path(__file__).resolve().parents[1]


# ---------------- baseline
@pytest.fixture(scope="module")
def clean():
    return baseline.compute(history.generate())


def test_ledger_numbers_reproduce(clean):
    assert clean["mttd"]["naive_median_min"] == pytest.approx(38, abs=0.5)
    assert clean["mttm"]["median_from_first_page_min"] == pytest.approx(71, abs=0.5)
    assert clean["alert_precision"]["precision"] == pytest.approx(0.07, abs=0.003)
    assert clean["change_fail_rate"]["change_fail_rate"] == pytest.approx(0.11, abs=0.005)
    assert clean["toil"]["toil_share_of_categorised"] == pytest.approx(0.34, abs=0.005)


def test_each_trap_moves_the_number(clean):
    assert clean["alert_precision"]["ack_rate_counted_as_precision"] > 0.5
    assert clean["change_fail_rate"]["incident_linked_only"] < 0.05
    assert clean["mttm"]["median_from_onset_min"] > clean["mttm"]["median_from_first_page_min"]
    c = clean["incident_cost"]
    assert c["cost_if_every_minute_full"] > 2 * c["cost_weighted_by_impact"]


def test_closed_without_cause_flatters_the_naive_median():
    h = history.generate()
    ids = history.inject_closed_without_cause(h)
    m = baseline.mttd(h)
    assert len(ids) == 23 and m["closed_without_cause"] == 23
    assert m["naive_median_min"] < 34                      # looks like a four-minute improvement
    assert m["honest_km_median_min"] == pytest.approx(38, abs=1)


def test_median_interval_is_wider_for_the_payments_path(clean):
    u = clean["uncertainty"]
    lo, hi = u["mttd_all_ci"]
    plo, phi = u["mttd_payments_ci"]
    assert lo < 38 < hi and (phi - plo) > 2 * (hi - lo)


def test_km_median_simple():
    assert baseline.km_median([1, 2, 3, 4, 5], [True] * 5) == 3
    assert baseline.km_median([1, 2, 3], [False] * 3) is None


def test_generator_is_deterministic():
    a, b = history.generate(), history.generate()
    assert [i.as_dict() for i in a.incidents] == [i.as_dict() for i in b.incidents]


# ---------------- redaction
def test_redacts_secret_keys_and_card_numbers():
    found = []
    out = redact({"env": {"FRAUD_API_TOKEN": "kst_live_x"}, "msg": "card 4111111111111111 ok", "n": "1234567890123"}, found)
    assert "kst_live_x" not in json.dumps(out) and "4111111111111111" not in json.dumps(out)
    assert out["n"] == "1234567890123"                     # fails Luhn: not a card number
    assert {"env.FRAUD_API_TOKEN", "msg:pan"} <= set(found)


@pytest.mark.parametrize("text", ['{"FRAUD_API_TOKEN": "abc def"}', "{'DB_PASSWORD': 'abc'}", "export API_KEY=abc123"])
def test_redacts_secrets_inside_text(text):
    assert "abc" not in redact(text)


def test_redaction_is_idempotent():
    once = redact({"t": '{"X_TOKEN": "v"}'})
    assert redact(once) == once


# ---------------- chain
def test_chain_detects_delete_and_edit(tmp_path):
    s = ChainStore(tmp_path / "r.jsonl")
    for i in range(5):
        s.append(agent="a", incident="i", step=i, kind="tool_call", tool="t")
    assert s.verify() == []
    lines = s.path.read_text().splitlines()
    s.path.write_text("\n".join(lines[:2] + lines[3:]) + "\n")
    assert any("expected 3" in p for p in ChainStore(s.path).verify())
    d = json.loads(lines[1]); d["tool"] = "other"
    s.path.write_text("\n".join([lines[0], json.dumps(d)] + lines[2:]) + "\n")
    assert any("edited" in p for p in ChainStore(s.path).verify())


def test_chain_has_no_delete_or_update():
    assert not any(hasattr(ChainStore, m) for m in ("delete", "update", "truncate", "remove"))


def test_chain_resumes_after_reopen(tmp_path):
    p = tmp_path / "r.jsonl"
    ChainStore(p).append(agent="a", incident="i", step=1, kind="x")
    ChainStore(p).append(agent="a", incident="i", step=2, kind="x")
    assert ChainStore(p).verify() == []


# ---------------- agent v2 and replay
@pytest.fixture()
def run_b(tmp_path):
    store, blobs, e, res = agent_run(tmp_path, "b", ScriptedClient(SCRIPT))
    return tmp_path, store, blobs, e, res


def test_v2_record_carries_gate_inputs(run_b):
    _, store, _, e, _ = run_b
    gated = [r for r in store.read() if r.kind in ("tool_call", "proposal", "denied")]
    assert gated and all(r.matrix_digest == e["matrix_digest"] and r.bound_count is not None for r in gated)
    assert all(r.catalogue_pin for r in gated)
    assert all(r.inputs.get("request") and r.inputs.get("response") for r in store.read() if r.kind == "model_call")


def test_effect_is_read_back_from_estate(run_b):
    _, store, _, _, _ = run_b
    note = [r for r in store.read() if r.tool == "post_incident_note"][0]
    assert note.effect == {"estate_changes": ["note INC-0412"]}


def test_full_replay_agrees_with_no_live_calls(run_b):
    out, store, blobs, _, _ = run_b
    r = full_replay(store.read(), blobs, replayer(out, "t"))
    assert r["replayable"] and r["agree"] == r["steps_recorded"] == 9
    assert r["first_divergence"] is None and r["first_request_mismatch_step"] is None
    assert r["model_calls_live"] == 0 and r["estate_calls_live"] == 0


def test_whatif_reports_divergence_and_cut_point(run_b):
    out, store, blobs, _, _ = run_b
    r = full_replay(store.read(), blobs, replayer(out, "w", demote_note))
    assert r["first_divergence"] == 6 and r["replayed_at_divergence"][0] == "proposal"
    assert r["first_request_mismatch_step"] == 8


def test_missing_inputs_refuse_to_replay(run_b):
    out, store, blobs, _, _ = run_b
    first = [r for r in store.read() if r.kind == "model_call"][0]
    (blobs.root / f"{first.inputs['request']}.json").unlink()
    r = full_replay(store.read(), blobs, replayer(out, "m"))
    assert r["replayable"] is False and "step 1" in r["why"]


def test_reconcile_finds_a_lost_line(run_b):
    _, store, _, e, res = run_b
    trace = {"model_calls": res["usage"]["model_calls"], "writes": len(e["estate"].change_log())}
    recs = store.read()
    assert reconcile(recs, trace) == []
    assert reconcile([r for r in recs if r.tool != "post_incident_note"], trace) == ["writes: Record 0, trace 1"]


def test_fake_secret_never_reaches_record_or_blobs(tmp_path):
    agent_run(tmp_path, "g", ScriptedClient(SCRIPT), library="2.0.0")
    for p in list(tmp_path.rglob("*.json")) + list(tmp_path.rglob("*.jsonl")):
        assert "kst_live_FAKE" not in p.read_text()


def test_shared_ledger_enforces_bound_across_runs(tmp_path):
    ledger = BoundLedger(tmp_path / "ledger.json")
    modes = []
    for i in range(8):
        store, *_ = agent_run(tmp_path / f"r{i}", "x", ScriptedClient(SCRIPT), ledger=ledger)
        modes += [r.mode for r in store.read() if r.tool == "post_incident_note"]
    assert modes.count("execute") == 6 and modes.count("deny") == 2


# ---------------- Chapter 1's real Records
@pytest.mark.skipif(not CH01.exists(), reason="Chapter 1 outputs not present")
def test_ch01_records_replay_per_run_but_not_agent_wide():
    files = sorted(CH01.glob("record-*.jsonl"))
    mp = ROOT / "config" / "authority-v1.yaml"
    per_run = gate_replay_v1(files, mp, bound_scope="run")
    agent = gate_replay_v1(files, mp, bound_scope="agent")
    assert per_run["disagree"] == [] and per_run["decisions"] == 88
    assert len(agent["disagree"]) == 5 and all(d["tool"] == "post_incident_note" for d in agent["disagree"])
    assert per_run["model_steps"] == 57 and per_run["model_steps_replayable"] == 0


def test_model_replay_refuses_a_different_model_version():
    from opslab.record2 import RecordV2
    from opslab.replay import model_replay
    rec = RecordV2(seq=1, prev="0" * 64, hash="", ts=0.0, agent="a", incident="i", step=1,
                   kind="model_call", model="model-old", inputs={"request": "x", "response": "y"})

    class Client:
        model = "model-new"

    with pytest.raises(ValueError, match="refused"):
        model_replay(rec, None, Client())
