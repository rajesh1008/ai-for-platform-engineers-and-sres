"""Appendix T: the PromQL/LogQL/TraceQL cookbook. PromQL syntax is checked with promql-parser (pinned in pyproject); everything else is a
reference implementation or a lint, and no query is run against a real engine."""
import math
import random

import pytest

from opslab import appT, cookbook_t as C

promql_parser = pytest.importorskip("promql_parser")


def test_all_declared_checks_pass():
    rep = appT.run_all()
    assert rep["declared"] == 8 and rep["failed"] == [], rep["failed"]


@pytest.mark.parametrize("q", [q.query for q in C.PROMQL] + C.alert_rule_exprs())
def test_promql_parses(q):
    promql_parser.parse(q)


@pytest.mark.parametrize("q", C.MALFORMED_PROMQL)
def test_malformed_promql_rejected(q):
    with pytest.raises(Exception):
        promql_parser.parse(q)


def test_rate_fixtures():
    steady = [(15.0 * k, 30.0 * k) for k in range(1, 21)]
    assert C.ref_rate(steady, 0, 300) == pytest.approx(2.0, abs=1e-12)
    assert C.ref_rate(steady, 0, 300, is_rate=False) == pytest.approx(600.0, abs=1e-9)
    reset = [(15.0 * k, 30.0 * k if k <= 10 else 30.0 * (k - 10)) for k in range(1, 21)]
    assert C.ref_rate(reset, 0, 300) == pytest.approx(2.0, abs=1e-12)
    starts = [(15.0 * k, 30.0 * (k - 10)) for k in range(11, 21)]
    assert C.ref_rate(starts, 0, 300) == pytest.approx(0.95, abs=1e-12)
    assert C.ref_rate([(1.0, 1.0)], 0, 300) is None


def test_quantile_cases():
    b = [(0.1, 20.0), (0.5, 80.0), (1.0, 95.0), (math.inf, 100.0)]
    assert C.ref_quantile(0.9, b) == pytest.approx(0.8333333333, abs=1e-9)
    assert C.ref_quantile(0.95, b) == 1.0 and C.ref_quantile(0.99, b) == 1.0
    assert C.ref_quantile(-1, b) == -math.inf and C.ref_quantile(2, b) == math.inf and math.isnan(C.ref_quantile(math.nan, b))
    assert math.isnan(C.ref_quantile(0.5, [(1.0, 5.0), (2.0, 9.0)]))


def test_pooled_beats_mean_of_quantiles():
    fx = C.skewed_fixture(random.Random("2026-T3"))
    assert fx["err_pooled"] < fx["err_mean"]


def test_burn_rate_table():
    assert [round(C.budget_consumed(b, w), 12) for _, b, w, _ in C.WORKBOOK_ROWS] == [0.02, 0.05, 0.1]
    assert [round(C.threshold_ratio(b, 0.999), 12) for b in (14.4, 6, 1)] == [0.0144, 0.006, 0.001]


def test_detection_matches_closed_form():
    sim = C.simulate_incident(0.0005, 0.02, 120, 45, 300)
    assert sim["first_fire"] == C.analytic_first_fire(0.0005, 0.02, 120) == 163


def test_lint_accepts_cookbook_and_rejects_malformed():
    assert all(C.lint(q) == [] for q in C.LOGQL + C.TRACEQL)
    assert all(C.lint_logql(q) or C.lint_traceql(q) for q in C.MALFORMED_LANG)


def test_cardinality_budget_and_unbounded_label():
    assert sum(C.series(m) for m in C.CATALOGUE) <= C.SERIES_BUDGET and C.validate_catalogue(C.CATALOGUE) == []
    bad = C.CATALOGUE + [C.Metric("x_total", "counter", (("proposal_id", 50_000),))]
    assert any("proposal_id" in e for e in C.validate_catalogue(bad))
