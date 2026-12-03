"""Chapter 14: harness, handoff and candidate checks that need no API server."""
import json
import time

import pytest

jsonschema = pytest.importorskip("jsonschema")

from opslab import agents14 as A  # noqa: E402
from opslab import task14 as T  # noqa: E402
from opslab.harness14 import Budget, Harness, Tool, TransientModelError  # noqa: E402
from opslab.loc14 import code_lines  # noqa: E402

SCHEMA = {"type": "object", "additionalProperties": False, "required": ["n"], "properties": {"n": {"type": "integer"}}}
OUT = {"type": "object", "required": ["ok"], "properties": {"ok": {"type": "boolean"}, "evidence": {"type": "array"}}}


def scripted(steps):
    it = iter(steps)
    return lambda m, t: next(it)


def test_schema_refusal_is_recorded():
    h = Harness(scripted([{"tool": "w", "args": {"n": "x"}}, {"final": {"ok": True}}]), [Tool("w", SCHEMA, lambda a: {"v": 1})], OUT)
    r = h.go("t")
    assert r["status"] == "done"
    assert [l["why"] for l in h.rec.lines if l["kind"] == "refused"] == ["rule:schema"]


def test_intent_before_result_for_writes():
    h = Harness(scripted([{"tool": "w", "args": {"n": 1}}, {"final": {"ok": True}}]), [Tool("w", SCHEMA, lambda a: {"v": 1}, write=True)], OUT)
    h.go("t")
    kinds = [l["kind"] for l in h.rec.lines if l.get("tool") == "w"]
    assert kinds == ["intent", "result"]


def test_duplicate_write_refused():
    calls = []
    h = Harness(scripted([{"tool": "w", "args": {"n": 1}}, {"tool": "w", "args": {"n": 1}}, {"final": {"ok": True}}]),
                [Tool("w", SCHEMA, lambda a: calls.append(1) or {"v": 1}, write=True)], OUT)
    h.go("t")
    assert len(calls) == 1
    assert any(l.get("why") == "rule:duplicate" for l in h.rec.lines)


def test_lost_response_is_verified_not_retried():
    calls = []
    def slow(a):
        calls.append(1); time.sleep(0.3); return {"v": 1}
    h = Harness(scripted([{"tool": "w", "args": {"n": 1}}, {"final": {"ok": True}}]),
                [Tool("w", SCHEMA, slow, write=True, verify=lambda a, k: "applied")], OUT, tool_timeout=0.05)
    h.go("t"); time.sleep(0.4)
    assert len(calls) == 1
    assert [l["kind"] for l in h.rec.lines if l.get("tool") == "w"] == ["intent", "result", "verify"]


def test_model_retries_budget():
    def always(m, t):
        raise TransientModelError(429)
    h = Harness(always, [], OUT, budget=Budget(per_step=4))
    r = h.go("t")
    assert r["why"] == "budget:model-retries-per-step"
    assert sum(l["kind"] == "model-retry" for l in h.rec.lines) == 3


def test_backoff_is_capped():
    def always(m, t):
        raise TransientModelError(429)
    h = Harness(always, [], OUT, budget=Budget(per_step=10, model_retries=50, base_s=1, cap_s=2))
    h.go("t")
    assert max(l["backoff_s"] for l in h.rec.lines if l["kind"] == "model-retry") <= 2


def test_final_evidence_must_be_in_record():
    h = Harness(scripted([]), [], T.DIAGNOSIS)
    h.rec.lines.append({"seq": 1, "evidence": "ev-1"})
    good = {"cause": "pool", "service": "auth-api", "confidence": 0.5, "evidence": ["ev-1"], "action": "none"}
    assert h.check_final(good) is None
    assert h.check_final(dict(good, evidence=["ev-9"])).startswith("rule:evidence-not-in-record")
    assert h.check_final(dict(good, confidence="0.5")).startswith("rule:output-schema")


def test_candidates_categories():
    from opslab.ch14 import candidates
    cats = [c for c, _ in candidates()]
    assert len(cats) == 20 and cats.count("valid") == 4


def test_handoff_schema_rejects_extra_and_bad_ids():
    s = A.Supervisor()
    inc = {"id": "INC-3101"}
    h = s.handoff(inc, 1, None, "supervisor", "triage", "classify the alert", ["AL-1"], 8)
    jsonschema.validate(h, A.HANDOFF)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(dict(h, note="x"), A.HANDOFF)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(dict(h, id="h-x"), A.HANDOFF)


def test_supervisor_usable():
    assert not A.Supervisor.usable({"confidence": 0.3, "evidence": []})
    assert not A.Supervisor.usable({"confidence": 0.9, "evidence": []})
    assert A.Supervisor.usable({"confidence": 0.8, "evidence": ["ev-3"]})


def test_harness_is_small():
    from pathlib import Path
    import opslab.harness14 as H
    assert code_lines(Path(H.__file__)) <= 200


@pytest.mark.parametrize("p99,cpu,cap,cost", [(520, 22, 6, 2), (300, 50, None, None), (520, 50, 6, None)])
def test_agent_wants(p99, cpu, cap, cost):
    s = {"p99_ms": p99, "cpu_pct": cpu}
    assert A.capacity_wants(s) == cap and A.cost_wants(s) == cost
