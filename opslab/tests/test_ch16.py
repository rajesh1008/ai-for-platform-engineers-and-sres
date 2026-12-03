"""Chapter 16 unit tests (no API server, no model)."""
import importlib.util

import numpy as np
import pytest

if importlib.util.find_spec("jsonschema") is None:
    pytest.skip("jsonschema not installed", allow_module_level=True)

from opslab import capacity16 as K
from opslab import cost16 as C


def test_black_friday_dates():
    assert str(K.black_friday(2024)) == "2024-11-29"
    assert str(K.black_friday(2025)) == "2025-11-28"
    assert str(K.black_friday(2026)) == "2026-11-27"


def test_lag_364_keeps_weekday():
    d = (K.black_friday(2026) - K.DAY0).days
    assert K.day_date(d - 364) == K.black_friday(2025)


def test_series_deterministic_and_event():
    a, b = K.series(), K.series()
    assert np.allclose(a["checkout-web"], b["checkout-web"])
    no = K.series(with_event=False)
    d = K.EVENT[1]
    assert a["catalogue-api"][d] == pytest.approx(no["catalogue-api"][d] * K.EVENT[3])


def test_origins_monthly():
    o = K.month_origins()
    assert o[0] == 730 and str(K.day_date(o[0])) == "2026-11-01" and len(o) == 12


def test_record_rules():
    rec = {"service": "auth-api", "tier": 1, "horizon": "x", "p50": 1, "p90": 2, "p99": 3, "quantile": 0.99,
           "quantile_rule": "tier 1: q 0.99", "capacity": 3, "cost_delta_core_days": 0, "backtest_mape": 0.05,
           "events": [], "assumptions": ["a"], "signature_required": True}
    assert K.check_record(rec) == (True, None)
    assert K.check_record(dict(rec, quantile=0.9))[0] is False
    assert K.check_record(dict(rec, p90=5))[1] == "band: quantiles out of order"
    assert K.check_record({k: v for k, v in rec.items() if k != "p99"})[0] is False


def test_quantity_parser():
    assert C.quantity("6410238689280m") == pytest.approx(6410238689.28)
    assert C.parse_mem("8Gi") == 8 and C.parse_cpu("250m") == 0.25


def test_estate_counts():
    W, Cl = C.workloads(), C.cloud()
    assert len(W) == 40 and len(Cl) == 20
    traps = [w for w in W if w["planted"].startswith("trap")] + [r for r in Cl if r["planted"].startswith("trap")]
    assert len(traps) == 6   # five trap kinds; blue/green is a pair


def test_commitment_math():
    spend = np.full(10, 10.0)
    c = C.commitment(spend, 10.0)
    assert c["unused_share"] == 0 and c["net_saving_month"] == pytest.approx(3.0 * C.HOURS_MONTH)
    c2 = C.commitment(spend, 20.0)
    assert c2["unused_share"] == 0.5 and c2["net_saving_month"] < 0
