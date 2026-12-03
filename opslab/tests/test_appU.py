"""Appendix U: GPU capacity and inference economics calculator (calculated arithmetic, a simulated knee, hypothetical prices;
CPU only; nothing touches real infrastructure)."""
import math

import pytest

from opslab import appU, capacity_u as U, inference25 as I


@pytest.fixture(scope="module")
def report():
    return appU.run_all()


def test_all_declared_checks_pass(report):
    assert report["declared"] == 8 and report["failed"] == [], report["failed"]


def test_knee_and_plan_figures_quoted_in_the_appendix(report):
    r = report["results"]
    assert r["U2"]["knee"] == 14.5 and r["U2"]["mean_out_tokens"] == pytest.approx(276.02, abs=0.01)
    assert r["U4"]["worked"]["replicas"] == 4
    assert r["U5"]["static"]["gpu_hours"] == 96 and r["U5"]["hourly"]["gpu_hours"] == 70 and r["U5"]["ideal_replica_hours"] == 44
    assert r["U7"]["f_max"] == pytest.approx(0.8638, abs=1e-4)


def test_table_25_1_reproduces_with_chapter_25_convention():
    toks = [I.hbm_budget(m, U.H100_CH25, tp, wd, kd).kv_tokens_per_replica for (m, wd, kd, tp) in U.TABLE_25_1]
    assert toks == [450_911, 901_823, 28_148, 243_450, 486_900, 702_202, 1_404_404, 378_699, 0]


def test_decimal_convention_gives_fewer_tokens_than_gib():
    assert I.hbm_budget(U.M8, U.H100, 1).kv_tokens_per_replica < I.hbm_budget(U.M8, U.H100_CH25, 1).kv_tokens_per_replica


def test_concurrency_is_floor_of_tokens_over_context():
    b = I.hbm_budget(U.M70, U.H200, 2, "fp8")
    assert U.concurrency(U.M70, U.H200, 2, "fp8", ctx=8192) == b.kv_tokens_per_replica // 8192
    assert U.concurrency(U.M405, U.H100_CH25, 8, "bf16") == 0


@pytest.mark.parametrize("peak,knee,f,spares,want", [(30, 14.5, 0.8, 1, 4), (11.6, 14.5, 0.8, 0, 1), (11.61, 14.5, 0.8, 0, 2), (0.01, 14.5, 0.8, 2, 3)])
def test_replicas(peak, knee, f, spares, want):
    assert U.replicas(peak, knee, f, spares) == want


def test_replicas_rejects_bad_inputs():
    with pytest.raises(ValueError):
        U.replicas(10, 0, 0.8)
    with pytest.raises(ValueError):
        U.replicas(10, 14, 1.2)


def test_cost_identity_and_overhead():
    c = U.cost_per_m_tokens(4.0, 1, 3847.107)
    assert round(c, 4) == 0.2888
    assert math.isclose(U.cost_per_m_tokens(4.0, 1, 3847.107, load=0.5, overhead=1.5), c * 3, rel_tol=1e-12)
    assert math.isclose(U.cost_per_m_tokens(4.0, 4, 4 * 3847.107), c, rel_tol=1e-12)


def test_break_even_is_where_costs_meet():
    c = 0.2776
    for p in (0.5, 1.0):
        ls = U.break_even_load(c, p)
        assert math.isclose(c / ls, p, rel_tol=1e-12)


def test_hourly_plan_never_below_floor_and_covers_next_hour():
    P = U.KESTREL_PROFILE; hr = U.plan_hourly(P, 14.5, 0.8, 1)
    assert min(hr.replicas_by_hour) >= 2
    for i, n in enumerate(hr.replicas_by_hour):
        assert (n - 1) * 14.5 * 0.8 >= max(P[i], P[(i + 1) % 24]) - 1e-9


def test_f_max_is_tight():
    fm = U.f_max(2.0, 57, 180, 4, 14.5)
    assert U.fluid_peak_ratio(fm, 2.0, 57, 180, 4, 14.5) <= 1 + 1e-9
    assert U.fluid_peak_ratio(fm + 0.01, 2.0, 57, 180, 4, 14.5) > 1


def test_interruptions_scale_with_tp_and_fleet_total_does_not():
    per = U.PER_GPU_DAY
    assert math.isclose(U.interruptions_per_replica_day(per, 4), 4 * per)
    assert math.isclose(U.interruptions_per_replica_day(per, 4) * 32 / 4, U.interruptions_per_replica_day(per, 1) * 32)


def test_energy_upper_bound():
    assert math.isclose(U.energy_kwh_per_m_tokens(700, 1, 4000), 700 / 4000 / 3.6e6 * 1e6)


def test_l40s_is_memory_bound_at_batch_64():
    assert I.decode_step(U.M8, U.L40S, 64, 1024)["bound"] == "memory"
