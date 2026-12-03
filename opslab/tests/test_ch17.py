"""Chapter 17 unit tests (no API server, no model)."""
import numpy as np
import pytest

from opslab import slo17 as S
from opslab import unitcost17 as U


def test_token_estimator():
    assert U.tokens("") == 0
    assert U.tokens("ERROR") == 2            # ERRO + R
    assert U.tokens("12345") == 2            # 123 + 45
    assert U.tokens("a.b") == 3


def test_incidents_deterministic_and_hidden():
    a, b = U.incidents(), U.incidents()
    assert [x.type for x in a] == [x.type for x in b]
    assert len(a) == 240 and sum(x.hidden_dependency for x in a) == 6


def test_log_window_deterministic():
    inc = U.incidents()[0]
    assert U.log_page(inc, inc.service, 0)[0] == U.log_page(inc, inc.service, 0)[0]


def test_harness_charges_whole_transcript():
    h = U.Harness(None)
    run = U.Run(U.incidents()[0], "t")
    h.step(run, "alerts", {}, "x " * 100, out_tokens=10)
    h.step(run, "alerts", {"n": 2}, "y", out_tokens=10)
    assert run.steps[1]["input"] == U.PREFIX_TOKENS + U.tokens("x " * 100) + 10


def test_detector_refuses_third_identical_call():
    h = U.Harness(None, detector=True)
    run = U.Run(U.incidents()[0], "t")
    assert h.step(run, "logs", {"s": 1}, "a", out_tokens=1)
    assert h.step(run, "logs", {"s": 1}, "a", out_tokens=1)
    assert not h.step(run, "logs", {"s": 1}, "a", out_tokens=1)
    assert run.ended.startswith("repeated call refused")


def test_budget_stops_before_overspend():
    h = U.Harness(None, budget=0.01)
    run = U.Run(U.incidents()[0], "t")
    while h.step(run, "logs", {"n": len(run.steps)}, "z " * 2000, out_tokens=10):
        pass
    assert run.cost <= 0.01 and run.ended.startswith("budget")


def test_budget_arithmetic():
    T = S.traffic()
    assert T["checkout-api"].shape == (S.TOTAL,)
    r = S.simulate("P0", services=["search-api"])
    assert r["search-api"]["allowed_bad_window"] == round((1 - S.SLO["search-api"]) * T["search-api"][-S.WIN:].sum())


def test_vap_shape():
    pol, binds = S.vap()
    assert pol["spec"]["paramKind"]["kind"] == "ConfigMap" and len(binds) == 4
    assert all(b["spec"]["paramRef"]["parameterNotFoundAction"] == "Deny" for b in binds)
