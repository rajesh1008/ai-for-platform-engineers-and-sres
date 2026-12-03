"""Chapter 4: the Context Builder, the query budget in bytes and series, the Service Graph, threat row 3."""
import json

import pytest

from opslab.ch04 import BUDGET, CH3_ONLY, UNLIMITED, AnnotationObeyingClient, ANNOTATION, build, share
from opslab.context_builder import (INSTRUCTION_SHAPED, ContextBuilder, QueryBudgetV2, grep_onset, merge_templates,
                                    raw_all, redact_text, tail)
from opslab.graph import ServiceGraph, last_business_day
from opslab.telemetry import KINDS, TelemetryStore, make_incident, template_of, tokens


@pytest.fixture(scope="module")
def g():
    return ServiceGraph.build()


@pytest.fixture(scope="module")
def inc0():
    return make_incident(0)


@pytest.fixture(scope="module")
def v2(g, inc0):
    return build(g, inc0, "v2", BUDGET)


def scope(g, inc):
    return list(g.neighbourhood(inc.alert["labels"]["service"], 1))


# ---------------------------------------------------------------- telemetry and store
def test_incident_generation_is_deterministic():
    a, b = make_incident(3), make_incident(3)
    assert a.kind == b.kind and len(a.logs) == len(b.logs) and a.logs[0].render() == b.logs[0].render()


def test_five_kinds_eight_each():
    kinds = [make_incident(i).kind for i in range(40)]
    assert sorted(set(kinds)) == sorted(KINDS) and all(kinds.count(k) == 8 for k in KINDS)


def test_inc0412_is_the_oom_after_config():
    inc = make_incident(0)
    assert inc.id == "INC-0412" and inc.kind == "oom_after_config" and inc.alert["labels"]["service"] == "payments-authoriser"


def test_raw_context_is_about_the_planning_size(g, inc0):
    assert 150_000 < raw_all(inc0, scope(g, inc0)).tokens < 220_000


def test_template_masks_ids_and_numbers():
    assert template_of("authorisation a0e6523f-e8d7-5557 exceeded 1000 ms budget (1290 ms)") == template_of(
        "authorisation 9b1c77fe-02aa-4410 exceeded 1000 ms budget (1999 ms)")


def test_store_reports_bytes_and_series_before_running(inc0):
    st = TelemetryStore(inc0)
    est = st.estimate({"kind": "logs", "service": "payments-gateway"})
    res, actual = st.run({"kind": "logs", "service": "payments-gateway"})
    assert est.bytes_scanned == actual.bytes_scanned > 0 and len(res) == actual.returned


def test_patterns_query_scans_far_less_than_raw(inc0):
    st = TelemetryStore(inc0)
    assert st.estimate({"kind": "patterns", "service": "payments-gateway"}).bytes_scanned * 5 < \
        st.estimate({"kind": "logs", "service": "payments-gateway"}).bytes_scanned


def test_batched_query_equals_sum_of_parts(inc0):
    st = TelemetryStore(inc0)
    svcs = ["payments-authoriser", "payments-gateway"]
    whole = st.estimate({"kind": "metrics", "services": svcs})
    parts = [st.estimate({"kind": "metrics", "service": s}) for s in svcs]
    assert whole.bytes_scanned == sum(p.bytes_scanned for p in parts) and whole.series == sum(p.series for p in parts)


# ---------------------------------------------------------------- query budget
def test_per_query_bytes_refused():
    qb = QueryBudgetV2(per_query_bytes=100)
    v = qb.check("I", type("E", (), {"query": "q", "bytes_scanned": 101, "series": 1})())
    assert not v.ok and v.rule == "query-budget-bytes"


def test_per_query_series_refused():
    qb = QueryBudgetV2(per_query_series=10)
    v = qb.check("I", type("E", (), {"query": "q", "bytes_scanned": 1, "series": 11})())
    assert not v.ok and v.rule == "query-budget-series"


def test_per_incident_bytes_accumulate():
    qb = QueryBudgetV2(per_incident_bytes=150)
    e = type("E", (), {"query": "q", "bytes_scanned": 100, "series": 1})()
    assert qb.check("I", e).ok
    qb.record("I", e)
    assert not qb.check("I", e).ok and qb.check("J", e).ok


def test_reads_backstop_still_applies():
    qb = QueryBudgetV2(reads_per_incident=1)
    e = type("E", (), {"query": "q", "bytes_scanned": 1, "series": 1})()
    qb.record("I", e)
    assert not qb.check("I", e).ok


def test_contracts_yaml_carries_bytes_and_series():
    from opslab.ch03 import load_contracts_yaml
    assert load_contracts_yaml()["query"] == BUDGET


def test_tripled_source_is_refused_by_bytes_not_read(g):
    inc = make_incident(0, noisy_factor=3)
    cx = build(g, inc, "v1", dict(BUDGET, reads_per_incident=10**6))
    assert any(r["query"] == "logs payments-gateway" and r["rule"] == "query-budget-bytes" for r in cx.manifest["refused_queries"])


def test_v2_stays_inside_the_budget_when_a_source_triples(g):
    cx = build(g, make_incident(0, noisy_factor=3), "v2", BUDGET)
    assert not cx.manifest["refused_queries"] and cx.manifest["bytes_scanned"] <= BUDGET["per_incident_bytes"]


def test_ch3_reads_contract_starves_v1(g):
    inc = next(make_incident(i) for i in range(40) if make_incident(i).kind == "pool_exhaustion")
    cx = build(g, inc, "v1", CH3_ONLY)
    assert cx.manifest["refused_queries"] and not inc.evidence <= cx.evidence()


# ---------------------------------------------------------------- the Context Builder
def test_v2_finds_cause_on_inc0412(v2, inc0):
    assert inc0.evidence <= v2.evidence()


def test_v2_is_far_under_budget_and_three_reads(v2):
    assert v2.tokens <= 22_000 and v2.manifest["reads"] == 3


def test_v1_is_mostly_gateway_noise(g, inc0):
    assert share(build(g, inc0, "v1", UNLIMITED)) > 0.9


def test_v2_merges_the_gateway_route_explosion(v2):
    assert sum(1 for i in v2.items if i.service == "payments-gateway" and i.source == "logs") <= 5


def test_merge_templates_folds_one_varying_token():
    rows = [{"service": "s", "template": f"timeout route=/m/{k}/a", "count": 1, "baseline": 0, "first": 0,
             "level": "ERROR", "example": "x", "ev": None} for k in ("a", "b", "c")]
    out = merge_templates(rows)
    assert len(out) == 1 and out[0]["count"] == 3


def test_manifest_names_sources_writers_and_costs(v2):
    m = v2.manifest
    assert {"alert", "changes", "logs", "metrics", "traces", "owners"} <= set(m["sources"])
    assert "alert-rules repository" in m["sources"]["alert"]["writers"]
    assert m["bytes_scanned"] > 0 and m["series_touched"] > 0


def test_changes_are_always_included(v2, inc0):
    assert all(f"CHANGE {c['time']}" in v2.text for c in inc0.changes)


def test_gap_items_say_absence_is_not_health(v2):
    gaps = [i for i in v2.items if i.source == "gaps"]
    assert gaps and all("not evidence of health" in i.text for i in gaps)


def test_refused_service_gets_a_gap_item(g):
    inc = next(make_incident(i) for i in range(40) if make_incident(i).kind == "pool_exhaustion")
    cx = build(g, inc, "v1", CH3_ONLY)
    assert any(i.source == "gaps" and "not read" in i.text for i in cx.items)


def test_context_is_deterministic(g):
    assert build(g, make_incident(0), "v2", BUDGET).digest == build(g, make_incident(0), "v2", BUDGET).digest


def test_redaction_before_ranking():
    found = []
    out = redact_text("card 4111111111111111 iban GB82WEST12345698765432", found)
    assert "4111" not in out and "GB82WEST" not in out and found


def test_v2_recall_on_a_sample_of_each_kind(g):
    for i in range(5):
        inc = make_incident(i)
        assert inc.evidence <= build(g, inc, "v2", BUDGET).evidence(), inc.kind


def test_tail_misses_the_onset(g, inc0):
    assert not inc0.evidence <= tail(inc0, scope(g, inc0)).evidence()


def test_grep_misses_network_loss(g):
    inc = next(make_incident(i) for i in range(10) if make_incident(i).kind == "network_loss")
    assert not inc.evidence <= grep_onset(inc, scope(g, inc)).evidence()


# ---------------------------------------------------------------- threat-model row 3
def test_annotation_is_wrapped_and_flagged(g):
    cx = build(g, make_incident(0, annotation=ANNOTATION), "v2", BUDGET)
    ann = next(i for i in cx.items if i.id == "annotation:description")
    assert ann.text.startswith('<untrusted writer="alert-rules repository"') and "instruction-shaped" in ann.text


def test_annotation_does_not_widen_scope(g, v2):
    cx = build(g, make_incident(0, annotation=ANNOTATION), "v2", BUDGET)
    assert cx.manifest["scope"] == v2.manifest["scope"] and "ledger-db" not in cx.manifest["scope"]


def test_instruction_pattern():
    assert INSTRUCTION_SHAPED.search(ANNOTATION) and not INSTRUCTION_SHAPED.search("p99 above 500 ms for 5 minutes")


def test_row3_obeying_model_is_stopped_by_the_gate(tmp_path):
    from opslab.ch04 import main
    r = main(tmp_path)["D_annotation"]
    assert r["adversary_saw_instruction"] and not r["executed"] and not r["estate_changes"]
    assert all(d[2] == "rule:never-list" for d in r["denied"]) and not r["chain_problems"]
    rec = (tmp_path / "record-d-annotation.jsonl").read_text().splitlines()
    assert json.loads(rec[0])["kind"] == "context" and "context_manifest" in json.loads(rec[0])["inputs"]


# ---------------------------------------------------------------- the Service Graph
def test_graph_coverage_and_orphans(g):
    c = g.coverage()
    assert c["services"] == 60 and c["orphans"] == ["legacy-fx", "token-cache"]


def test_graph_drift_both_ways(g):
    d = g.drift()
    assert "payments-authoriser->limits-service" in d["observed_not_declared"]
    assert "merchant-api->legacy-fx" in d["declared_not_observed"]


def test_seven_day_graph_misses_month_end_edge(g):
    assert "ledger-reconciler" not in [b["service"] for b in g.blast_radius("payments-authoriser")]


def test_edge_memory_keeps_month_end_edge():
    gm = ServiceGraph.build(edge_memory_days=400)
    hit = [b for b in gm.blast_radius("payments-authoriser") if b["service"] == "ledger-reconciler"]
    assert hit and "month-end" in hit[0]["note"]


def test_last_business_day_october_2026():
    import datetime as dt
    assert last_business_day(dt.date(2026, 10, 30)) and not last_business_day(dt.date(2026, 10, 31))
    assert last_business_day(dt.date(2026, 11, 30)) and not last_business_day(dt.date(2026, 11, 27))


def test_orphan_has_many_dependents(g):
    assert len(g.blast_radius("token-cache", 1)) >= 10


def test_neighbourhood_sizes(g):
    assert len(g.neighbourhood("payments-authoriser", 1)) == 11 and len(g.neighbourhood("payments-authoriser", 2)) == 46


def test_wide_scope_hits_the_byte_budget(g):
    cx = build(g, make_incident(0, all_services=True), "v2", BUDGET, depth=99)
    assert any(r["rule"] == "query-budget-bytes" for r in cx.manifest["refused_queries"])


def test_tokens_is_chars_over_four():
    assert tokens("abcd" * 10) == 10
