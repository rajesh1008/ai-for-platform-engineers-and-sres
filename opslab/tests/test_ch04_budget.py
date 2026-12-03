"""Chapter 4 step H (run 7): the token budget is a ceiling the context never passes, and v2 does not pad to it."""
from opslab.budget_sweep import sweep
from opslab.ch04 import BUDGET
from opslab.context_builder import ContextBuilder, QueryBudgetV2
from opslab.graph import ServiceGraph
from opslab.telemetry import TelemetryStore, make_incident

G = ServiceGraph.build()


def _cx(budget, i=0, version="v2"):
    inc = make_incident(i)
    return inc, ContextBuilder(G, TelemetryStore(inc), budget_tokens=budget, version=version,
                               qbudget=QueryBudgetV2(**BUDGET)).build(inc)


def test_small_budget_is_not_overshot():
    for b in (500, 750, 1000, 1500):
        _, cx = _cx(b)
        assert cx.tokens <= b
        assert "over_budget" not in cx.manifest


def test_cause_survives_1000_tokens_for_inc0412():
    inc, cx = _cx(1000)
    assert inc.evidence <= cx.evidence()


def test_always_items_over_budget_are_kept_and_flagged():
    inc, cx = _cx(100)
    assert cx.tokens > 100
    assert "over_budget" in cx.manifest
    assert any(i.id == "owners" for i in cx.items)


def test_trimming_records_what_it_dropped():
    _, small = _cx(600)
    _, big = _cx(22_000)
    assert sum(small.manifest["dropped"].values()) > sum(big.manifest["dropped"].values())


def test_default_budget_digest_unchanged_by_fix():
    _, cx = _cx(22_000)
    assert cx.digest == "754d6cf345a0066e"


def test_v2_does_not_pad_to_the_budget():
    for b in (4_000, 8_000, 22_000):
        _, cx = _cx(b)
        assert cx.tokens < 0.9 * b


def test_sweep_shape_small_n():
    r = sweep(n=5, budgets=[1000, 22000])
    assert r["22000"]["v2"]["over_90pct_of_budget"] == 0
    assert r["1000"]["v2"]["over_90pct_of_budget"] == 5
    assert r["22000"]["v2"]["evidence_in_context"] == 5
