"""Chapter 28 tests: every declared check (DECLARED.md, as amended) plus unit tests of the lab's parts."""
import sqlite3

import pytest
import yaml

from opslab import ch28, stateful28 as S


@pytest.fixture(scope="module")
def report():
    return ch28.run_all()


DECLARED = [f"{p}{i}" for p, n in zip("ABCDEF", (5, 5, 3, 5, 4, 5)) for i in range(1, n + 1)]


def test_declared_count(report):
    assert len(DECLARED) == 27 and report["declared"] == 27


@pytest.mark.parametrize("cid", DECLARED)
def test_declared_check(report, cid):
    assert report["results"][cid]["passed"], report["results"][cid]


def test_all_pass(report):
    assert report["passed"] == 27 and report["failed"] == []


def test_descriptive_present(report):
    assert {"S1", "S2", "S3"} <= set(report["results"])
    assert report["results"]["S2"]["plan_days"] == 91.0


def test_soak_one_misses_unregistered_reader(report):
    assert report["results"]["B2"]["soak1_missed_it"] is True


def test_analytic_lag():
    # 2,000,000 rows, replica 6,000 rows/s, foreground 1,000 rows/s: peak lag unthrottled = (2.0M + 100k - 600k)/6,000 = 250 s
    r = S.backfill_lag(throttle=False)
    assert r["peak_lag_s"] == 250.0 and r["backfill_done_s"] == 100.0


def test_minutes_to_reuse():
    assert round(S.minutes_to_reuse(3865.0), 1) == 35.5
    assert S.minutes_to_reuse(100_000) == 60.0         # capped by max suppress time


def test_fires_in_edges():
    assert S.fires_in(24, 5, 0, 6) and not S.fires_in(24, 5, 6, 28) and S.fires_in(24, 5, 6, 30)


def test_plan_requires_all_gates():
    con = S.make_db(50); ctx = S.Ctx(con); steps = S.make_steps(ctx); r = S.Runner(ctx, steps)
    ctx.registry = [x for x in ctx.registry if x[0] != "regulator-extract"]
    r.run(stop_before="drop_column")
    with pytest.raises(S.Refused):               # no attestation, no archive, no approval
        steps[-1].apply()
    ctx.attestations = {"annual-audit"}
    with pytest.raises(S.Refused, match="archive"):
        steps[-1].apply()
    S.archive_column(ctx)
    with pytest.raises(S.Refused, match="approval"):
        steps[-1].apply()
    ctx.approval = "forged"
    with pytest.raises(S.Refused, match="approval"):
        steps[-1].apply()
    ctx.approval = S.pivot_digest(ctx); steps[-1].apply()
    assert S.old_col(con) is None


def test_approval_is_bound_to_state():
    con = S.make_db(50); ctx = S.Ctx(con); steps = S.make_steps(ctx); r = S.Runner(ctx, steps)
    ctx.registry = [x for x in ctx.registry if x[0] != "regulator-extract"]; ctx.attestations = {"annual-audit"}
    r.run(stop_before="drop_column"); S.archive_column(ctx); ctx.approval = S.pivot_digest(ctx)
    S.App(con, 3).write(3, "New Name")             # state changes after approval
    with pytest.raises(S.Refused, match="approval"):
        steps[-1].apply()


def test_compensate_never_undoes_pivot():
    con = S.make_db(50); ctx = S.Ctx(con); steps = S.make_steps(ctx); r = S.Runner(ctx, steps)
    ctx.registry = [x for x in ctx.registry if x[0] != "regulator-extract"]; ctx.attestations = {"annual-audit"}
    r.run(stop_before="drop_column"); S.archive_column(ctx); ctx.approval = S.pivot_digest(ctx); r.run()
    with pytest.raises(S.Refused):
        r.compensate()


def test_resume_skips_journaled_steps():
    con = S.make_db(50); ctx = S.Ctx(con); steps = S.make_steps(ctx); r = S.Runner(ctx, steps)
    r.run(stop_before="backfill"); n = len(ctx.effects); r.run(stop_before="backfill")
    assert len(ctx.effects) == n


def test_lag_throttle_increases_duration_to_done():
    on, off = S.backfill_lag(throttle=True), S.backfill_lag(throttle=False)
    assert on["backfill_done_s"] > off["backfill_done_s"] and on["peak_lag_s"] < off["peak_lag_s"]


def test_drain_both_uplinks_partitions():
    r = S.whatif_drain([("l2", "s1"), ("l2", "s2")])
    assert r["partitioned"] and not r["allowed"]


def test_rollout_without_hidden_fault_completes():
    f = S.Fleet(hidden_static=()); res = S.rollout(f)
    assert res["halted_in_wave"] is None and len(res["changed_after"]) == 12


def test_commit_confirmed_without_timer_loses_devices():
    f = S.Fleet()
    for d in f.dev: f.apply(d)
    assert sorted(d for d in f.dev if f.confirm_or_expire(d, False) == "lost") == sorted(f.mgmt_cut)


def test_damping_decay_formula():
    d = S.damping([(0.0, "w")]); assert d["penalty"] == 1000.0
    d = S.damping([(0.0, "w"), (15.0, "a")]); assert abs(d["penalty"] - 1500.0) < 1e-9     # 1000 halves in 15 minutes, +1000... = 500+1000


def test_cluster_sync_has_zero_lag_on_standby():
    c = S.Cluster(7, mode="sync"); assert c.lost_if_promoted("r2") == 0


def test_matrix_validator_rejects_variants():
    m = yaml.safe_load(ch28.MATRIX.read_text())
    assert ch28.validate_matrix(m) == []
    for mutate in (lambda a: a["drop_column"].update(tier=4), lambda a: a["promote_replica"].update(requires=[]),
                   lambda a: a["drop_column"].pop("compensable")):
        v = yaml.safe_load(ch28.MATRIX.read_text()); mutate(v["actions"]); assert ch28.validate_matrix(v)
    v = yaml.safe_load(ch28.MATRIX.read_text()); v["never"].remove("approve_own_pivot"); assert ch28.validate_matrix(v)


def test_table_hash_changes_with_row():
    con = S.make_db(20); h = S.table_hash(con); con.execute("UPDATE customers SET tier='Z' WHERE id=1"); assert S.table_hash(con) != h


def test_runner_report_counts():
    rep = ch28.main(write=False)
    assert rep["declared"] == 27 and rep["passed"] == 27
