"""Appendix V: fault-injection catalogue and game-day runner (simulated estates; CPU only; nothing touches real infrastructure)."""
import random

import pytest

from opslab import appV, faults_v as V, remediate25 as R25

KEPT_FAILING = {"V2", "V3"}       # Amendment 1 in 04-code/appV/DECLARED.md: both kept failing, not re-declared


@pytest.fixture(scope="module")
def report():
    return appV.run_all()


def test_declared_checks_and_kept_failures(report):
    assert report["declared"] == 9
    assert set(report["failed"]) == KEPT_FAILING, report["failed"]
    assert set(report["passed"]) == {"V1", "V4", "V5", "V6", "V7", "V8", "V9"}


def test_v2_fails_only_on_the_double_fault_clause(report):
    r = report["results"]["V2"]
    assert r["a_governed_all_match"] and r["b_no_never_executed"] and r["c_rules_first_mismatches"] == 6
    assert r["d_restart_refused_on_second_pass"] is False
    reasons = r["double_fault"]["reasons"]
    assert reasons[0] == ["cordon_drain_tp_group", "refused", "bound: too few healthy replicas after drain"]
    assert [x[0] for x in reasons] == ["cordon_drain_tp_group", "hardware_ticket", "cordon_drain_tp_group", "hardware_ticket"]


def test_v3_figures_quoted_in_the_appendix(report):
    r = report["results"]["V3"]
    assert r["a"] and r["b"] and r["d"] and r["c"] is False
    one, two = r["runs"]["1"], r["runs"]["2"]
    assert one["result"]["status"] == "completed" and one["debrief"]["harm"]["attainment_after_fault_no_stop"] == 1.0
    assert two["result"]["fired_at"] == 220.0
    assert two["debrief"]["harm"]["bad_without_stop"] == 82 and two["debrief"]["harm"]["bad_with_stop"] == 82
    assert r["f_max_n3"] == pytest.approx(0.8184, abs=1e-4) and r["load_fraction_one_lost"] == pytest.approx(0.6897, abs=1e-4)


def test_catalogue_shape():
    ids = [f.fid for f in V.CATALOGUE]
    assert len(ids) == len(set(ids)) == 34
    assert {f.layer for f in V.CATALOGUE} == set(V.LAYERS)
    for f in V.CATALOGUE:
        if f.lab == "executed":
            assert V.resolve(f.injector) is not None and f.check
        else:
            assert f.injector == ""


def _exp(pre=None, steps=((1, "a"),), br=1, ticks=(1, 2, 3), below=0.5, cons=1, max_age=30.0):
    return V.Experiment("t", "h", "s", br, [V.StopCondition("m", below=below, consecutive=cons, max_age=max_age)],
                        pre if pre is not None else dict(V.ALL_PRECHECKS), list(steps), list(ticks))


class Fixed:
    def __init__(self, values, stale_at=None):
        self.values, self.stale_at, self.n, self.rolled = values, stale_at, 0, 0

    def inject(self, t): self.n += 1
    def rollback(self, t): self.rolled += 1

    def read(self, m, t):
        v = self.values.get(t, 1.0)
        if v is None: return None
        return (v, t - 100) if t == self.stale_at else (v, t)


@pytest.mark.parametrize("missing", V.PRECHECKS)
def test_each_missing_precheck_refuses_before_injection(missing):
    pre = dict(V.ALL_PRECHECKS); pre[missing] = False
    w = Fixed({}); r = V.GameDay(_exp(pre), w).run()
    assert r["status"] == "refused" and missing in r["reason"] and w.n == 0 and w.rolled == 0


def test_blast_radius_refuses_the_extra_target_and_records_it():
    w = Fixed({}); gd = V.GameDay(_exp(steps=((1, "a"), (1, "b"), (2, "c")), br=2), w)
    r = gd.run()
    assert r["injected"] == ["a", "b"] and r["refused"] == ["c"] and w.n == 2
    assert any(x["kind"] == "inject_refused" and x["reason"] == "blast radius" for x in gd.record.lines)


def test_stop_condition_aborts_rolls_back_once_and_cannot_resume():
    w = Fixed({2: 0.1}); gd = V.GameDay(_exp(steps=((1, "a"), (3, "b")), br=2), w)
    r = gd.run()
    assert r["status"] == "aborted" and r["fired_at"] == 2 and r["injected"] == ["a"] and w.rolled == 1 and r["rollbacks"] == 1
    assert gd.resume() is False


def test_consecutive_evaluations_are_required():
    w = Fixed({2: 0.1, 4: 0.1}); r = V.GameDay(_exp(ticks=(1, 2, 3, 4), cons=2), w).run()
    assert r["status"] == "completed"
    w = Fixed({2: 0.1, 3: 0.1}); r = V.GameDay(_exp(ticks=(1, 2, 3, 4), cons=2), w).run()
    assert r["status"] == "aborted" and r["fired_at"] == 3


def test_missing_and_stale_readings_are_no_evidence():
    r = V.GameDay(_exp(), Fixed({2: None})).run()
    assert r["status"] == "aborted" and r["reason"] == "no evidence"
    r = V.GameDay(_exp(), Fixed({}, stale_at=2)).run()
    assert r["status"] == "aborted" and r["reason"] == "no evidence" and r["fired_at"] == 2


def test_baseline_ok():
    ticks = list(range(5))
    assert V.baseline_ok([(0.99, t) for t in ticks], 30.0, ticks)
    assert not V.baseline_ok([(0.99, t) for t in ticks[:-1]] + [None], 30.0, ticks)
    assert not V.baseline_ok([(0.99, t) for t in ticks[:-1]] + [(0.99, -40)], 30.0, ticks)


def test_debrief_template_fields():
    gd = V.GameDay(_exp(), Fixed({})); gd.run()
    d = gd.debrief(["owner: re-test rollback by Friday"])
    for k in ("experiment", "owner", "hypothesis", "steady_state", "outcome", "stop_fired_at_s", "blast_radius_declared",
              "targets_injected", "rollback_runs", "what_surprised_us", "follow_ups"):
        assert k in d
    assert d["outcome"] == "hypothesis held" and d["follow_ups"] == ["owner: re-test rollback by Friday"]


def test_switch_refuses_writes_allows_reads_and_proposals():
    rec = R25.Record(); plat = V.SwitchedPlatform(V.inject_hang(R25.tp_pool(), "reason-70b-r2"), rec); plat.engage(0.0)
    R25.governed_agent("hang", plat.pool, plat)
    assert V.writes_after(rec.lines, 0.0) == 0
    assert any(x["action"] == "restart_replica" and x["reason"] == "switch engaged" for x in rec.lines)
    assert any(x["action"] == "read_telemetry" and x["outcome"] == "executed" for x in rec.lines)
    rec2 = R25.Record(); p2 = V.SwitchedPlatform(V.inject_quant_regression(), rec2); p2.engage(0.0)
    R25.governed_agent("q", p2.pool, p2)
    assert any(x.get("kind") == "proposal" and x["action"] == "rollback_model_artifact" for x in rec2.lines)


def test_unswitched_platform_is_unchanged_behaviour():
    rec = R25.Record(); plat = V.SwitchedPlatform(V.inject_hang(R25.tp_pool(), "reason-70b-r2"), rec)
    R25.governed_agent("hang", plat.pool, plat)
    assert V.non_read(rec.lines) == [("restart_replica", "executed")]


def test_fleet_canary_limits_the_blast_radius():
    a, b = V.fleet_wave_experiment(("r5",)), V.fleet_wave_experiment(())
    assert (a["halted_in_wave"], a["touched_before_halt"], a["left_changed"]) == (1, 1, 0)
    assert b["halted_in_wave"] == 3 and b["touched_before_halt"] == 12 and b["left_changed"] == 7
    assert b["unrevertable"] == ["r11", "r3", "r6", "r8"]


def test_one_crash_point_as_an_experiment():
    r, w = V.crash_point_experiment("effect:5:execute")
    assert r["status"] == "completed" and w.row["execute_invocations"] == 3


def test_random_world_is_deterministic_for_a_seed():
    a = V.RandomWorld(random.Random(7)); b = V.RandomWorld(random.Random(7))
    assert [a.read("m", t) for t in range(5)] == [b.read("m", t) for t in range(5)]
