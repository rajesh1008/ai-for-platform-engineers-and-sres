"""Chapter 29 tests: every declared check (DECLARED.md, as amended), the three kept failures, and unit tests of the lab's parts."""
import json
import random

import pytest
import yaml

from opslab import aiapp29 as A, ch29

KEPT_FAILING = {"C4", "C5", "D1"}          # real failures, kept (Amendment 1); do not "fix" without a new declared amendment


@pytest.fixture(scope="module")
def report():
    return ch29.run_all()


DECLARED = [f"{p}{i}" for p, n in zip("ABCDEF", (5, 5, 5, 3, 6, 7)) for i in range(1, n + 1)]


def test_declared_count(report):
    assert len(DECLARED) == 31 and report["declared"] == 31


@pytest.mark.parametrize("cid", sorted(set(DECLARED) - KEPT_FAILING))
def test_declared_check(report, cid):
    assert report["results"][cid]["passed"], report["results"][cid]


@pytest.mark.parametrize("cid", sorted(KEPT_FAILING))
def test_kept_failures_still_fail(report, cid):
    assert report["results"][cid]["passed"] is False


def test_totals(report):
    assert report["passed"] == 28 and sorted(report["failed"]) == sorted(KEPT_FAILING) and report["skipped"] == []


def test_descriptive_present(report):
    assert {f"S{i}" for i in range(1, 8)} <= set(report["results"])


def test_c4_failure_is_the_copied_value(report):
    r = report["results"]["C4"]
    assert r["gated_wrong"] > 0.4 and r["claim_level_wrong"] == 0.0


def test_c5_failure_is_calibration_not_bias(report):
    r = report["results"]["C5"]
    assert r["asymmetry_both"] <= 0.05 and r["judge_agreement_refused"] >= 0.80
    assert report["results"]["S7"]["refused_on_lower_bound"] is True


def test_d1_is_underpowered_not_wrong(report):
    r = report["results"]["D1"]; s6 = report["results"]["S6"]
    assert r["canary_requests"] < 10 and s6["halted_after_h"] is not None and s6["requests_reaching_new_version_share"] < 0.05


def test_c1_strict_recall_below_one_at_full_probe(report):
    assert report["results"]["C1"]["strict_id_recall_at_10_as_first_run"][32] < 1.0


# ---------------------------------------------------------------- unit tests
def test_embed_is_unit_and_deterministic():
    v = A.embed("the monthly fee for the gold card", 1)
    assert abs(sum(x * x for x in v.values()) - 1) < 1e-9 and v == A.embed("the monthly fee for the gold card", 1)


def test_v2_is_blind_to_digits():
    assert A.embed("reason code 4837", 2) == A.embed("reason code 4853", 2)
    assert A.embed("reason code 4837", 1) != A.embed("reason code 4853", 1)


def test_versions_are_incomparable():
    a, b = A.embed("daily transfer limit for the gold card", 1), A.embed("daily transfer limit for the gold card", 2)
    assert abs(sum(x * b.get(i, 0) for i, x in a.items())) < 0.5


def test_corpus_shape():
    docs = A.make_corpus()
    assert len(docs) == 1200 and len({d.id for d in docs}) == 1200 and sum(d.topic == A.RARE for d in docs) == 100


def test_contract_errors():
    assert A.contract_errors({"id": "x", "body": "t", "source": "s", "version": 1}) == []
    assert "missing body" in A.contract_errors({"id": "x", "content": "t", "source": "s", "version": 1})
    assert "empty body" in A.contract_errors({"id": "x", "body": " ", "source": "s", "version": 1})


def test_alias_refuses_deleted_version():
    ix = A.ExactIndex(); al = A.Alias(ix, 1); al.targets[2] = ix; al.move(2, 1.0); al.deleted.add(1); al.targets.pop(1)
    with pytest.raises(A.Refused, match="re-embed required"):
        al.move(1, 2.0)


def test_wilson_and_z():
    lo, hi = A.wilson(270, 300)
    assert 0.85 < lo < 0.87 and 0.92 < hi < 0.94
    assert A.two_prop_z(270, 300, 240, 300) > 1.96 and abs(A.two_prop_z(270, 300, 270, 300)) < 1e-9


def test_capture_mode_parsing():
    assert A.capture_mode({}) == "NO_CONTENT"
    assert A.capture_mode({"OTEL_INSTRUMENTATION_GENAI_CAPTURE_CONTENT": "span_only"}) == "SPAN_ONLY"
    assert A.capture_mode({"OTEL_INSTRUMENTATION_GENAI_CAPTURE_CONTENT": "true"}) == "NO_CONTENT"


def test_redaction():
    s = A.redact("card 4111 1111 1111 1111 and jo@example.com")
    assert "4111" not in s and "@" not in s and "[card]" in s and "[email]" in s


def test_check_span_names_and_required():
    good = {"name": "execute_tool lookup", "kind": "INTERNAL", "attributes": {"gen_ai.operation.name": "execute_tool", "gen_ai.tool.name": "lookup"}}
    assert A.check_span(good) == []
    bad = {"name": "tool", "kind": "INTERNAL", "attributes": {"gen_ai.operation.name": "execute_tool"}}
    errs = A.check_span(bad)
    assert any("gen_ai.tool.name" in e for e in errs) and any("span name" in e for e in errs)


def test_snapshot_has_memory_operations_and_no_token_usage():
    assert "search_memory" in A.SEMCONV["operation_names"] and "gen_ai.client.token.usage" not in A.SEMCONV["metrics"]
    assert len(A.SEMCONV["content_attributes"]) == 9 and A.SEMCONV["tag"] == "v0.1.0"


def test_parse_amount_rejects_separators():
    assert A.parse_amount("£5000") == 5000 and A.parse_amount(A.model_format("£5000", 2)) is None
    assert A.model_format("£12", 2) == "£12"


def test_grounded_versus_claim_grounded():
    docs = A.make_corpus(); ix = A.build_index(docs[:200], 1); d0, d1 = docs[0], docs[1]
    q = A.Query("x", f"what is the monthly fee on the {d0.entity}?", d0.id, d0.topic)
    copied = {"value": d1.value, "source": d1.id, "correct": False}
    assert A.grounded(copied, [d1.id], ix) is True
    assert A.claim_grounded(copied, q, [d1.id], ix) is False


def test_memory_quarantine_and_erasure():
    st = A.MemoryStore(scoped=True)
    assert st.write(A.Memory(0, "s", "k", "v", "retrieved_document"), governed=True) == "proposed"
    assert st.write(A.Memory(0, "s", "k", "v", "user"), governed=True) == "written"
    gone = st.erase("s", both=True)
    assert len(gone) == 1 and not st.records and not st.vectors


def test_validate_output():
    sch = {"required": ["a", "b"], "properties": {"a": {"type": "string"}, "b": {"type": "number"}}}
    assert A.validate_output({"a": "x", "b": 1.5}, sch) == []
    assert A.validate_output({"a": "x", "b": "1.5"}, sch) == ["b not number"]
    assert A.validate_output({"a": "x"}, sch) == ["missing b"]
    assert A.validate_output({"a": "x", "b": True}, sch) == ["b not number"]


def test_matrix_validator_variants():
    m = yaml.safe_load(ch29.MATRIX.read_text())
    assert ch29.validate_matrix(m) == []
    m["actions"]["delete_index_version"]["requires"] = ["soak_gate"]
    assert any("approval digest" in e for e in ch29.validate_matrix(m))


def test_burn_alert_simple():
    rows = [{"t": i / 120, "bad": i >= 240} for i in range(480)]
    fired = A.burn_alert(rows, lambda r: r["bad"], 0.98)
    assert fired and fired[0] >= 2.0 and fired[0] <= 2.5


def test_judge_both_orders_symmetry():
    r = random.Random(1); res = A.judge_pairs(2000, 0.7, r, True)
    assert abs(res["A"] - res["B"]) / 2000 < 0.05 and res["tie"] > 900


def test_token_buckets_post_charge_overshoot_bounded():
    out = A.token_buckets({"a": 50_000}, 5, {"a": 10_000}, capacity=10_000)
    assert 0 <= out["max_overshoot"]["a"] <= 8 * 2000
