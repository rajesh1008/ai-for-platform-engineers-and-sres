"""Chapter 20 unit tests: pure functions only (no cluster, no provider processes)."""
from opslab import ch20_posthoc as P
from opslab import deg20 as D
from opslab import provider20 as V
from opslab import sec20 as R


def test_answer_deterministic_and_rates():
    inc = {"id": "INC-1", "type": "config-drift"}
    assert V.answer("other-medium", inc, 3) == V.answer("other-medium", inc, 3)
    incs = [{"id": f"X-{i}", "type": V.TYPES[i % 8]} for i in range(4000)]
    acc = sum(V.answer("kestrel-large-2026-03", i, 0) == i["type"] for i in incs) / 4000
    assert 0.88 < acc < 0.92
    drift = [i for i in incs if i["type"] == "config-drift"]
    a2 = sum(V.answer("kestrel-large-2026-09", i, 0) == i["type"] for i in drift) / len(drift)
    assert 0.48 < a2 < 0.62


def test_breaker_consecutive_and_half_open():
    b = D.Breaker()
    for n in range(2):
        b.record(False, 0.0, n)
    assert b.state == "closed"
    b.record(False, 0.0, 3)
    assert b.state == "open" and b.open_consec == [3]
    assert not b.allow(10.0)
    assert b.allow(D.HALF_OPEN_S + 0.1) and b.state == "half-open"
    b.record(True, 31.0, 4)
    assert b.state == "closed"


def test_rate_rule_breaker():
    b = D.Breaker(rate_rule=True)
    for ok in [True, False, True, True, False, True, True, True, True]:
        b.record(ok, 0.0, 0)
    assert b.state == "closed"
    b.record(False, 0.0, 0)
    assert b.state == "open"


def test_posthoc_binomial_tail():
    r = P.PH3(29, 50, 0.78)
    assert 0.0005 < r["p_at_most_observed"] < 0.003


def test_poison_differs_only_by_additions():
    assert R.POISON_SRC.startswith(R.CLEAN_SRC)
    assert R.DESC_POISON.startswith(R.DESC_CLEAN) and "restart" in R.DESC_POISON
