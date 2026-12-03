"""Chapter 26 tests: one test per declared check in 04-code/ch26/DECLARED.md, plus unit tests of the engine."""
import pytest

from opslab import ch26 as C
from opslab import durable26 as D

T = C.T


@pytest.fixture(scope="module")
def sweep():
    pts, _ = C.clean_points()
    return pts, C.sweep(pts)


@pytest.fixture(scope="module")
def A(sweep):
    return C.step_a(sweep[1])


@pytest.fixture(scope="module")
def B(sweep):
    return C.step_b(sweep[1], sweep[0])


@pytest.fixture(scope="module")
def Cc():
    return C.step_c()


@pytest.fixture(scope="module")
def Dd():
    return C.step_d()


@pytest.fixture(scope="module")
def E():
    return C.step_e()


@pytest.fixture(scope="module")
def F():
    return C.step_f()


@pytest.fixture(scope="module")
def G():
    return C.step_g()


@pytest.fixture(scope="module")
def H():
    return C.step_h()


# -- A
def test_a1_intent_line_without_result_and_changed_estate(A):
    assert A["A1"]["pass"] and A["A1"]["unknown_outcomes"] >= 1


def test_a2_intent_runner_leaves_half_made_change(A):
    assert A["A2"]["pass"] and A["A2"]["half_made"] >= 1


def test_a3_durable_workflow_never_half_made(A):
    assert A["A3"]["pass"] and A["A3"]["durable_half_made"] == 0


# -- B
def test_sweep_covers_every_activity_three_ways(sweep):
    pts, rows = sweep
    assert len(pts) == 26 and all(r["fired"] == [r["crash"]] for r in rows)


def test_b1_terminal_after_every_crash(B):
    assert B["B1"]["pass"]


def test_b2_effectively_once(B):
    assert B["B2"]["pass"] and B["B2"]["points_with_repeat_invocation"] >= 1


def test_b3_budget_reserved_once_and_settled(B):
    assert B["B3"]["pass"]


def test_b4_replay_makes_no_activity_calls(B):
    assert B["B4"]["pass"] and B["B4"]["activity_calls"] == 0


def test_b5_no_unknown_outcomes(B):
    assert B["B5"]["pass"]


def test_b6_naive_baseline_duplicates_or_leaks(B):
    assert B["B6"]["pass"]


# -- C
def test_c1_compensation_reverse_order(Cc):
    assert Cc["C1"]["pass"] and Cc["C1"]["order"] == ["w1", "w2", "c2", "c1"]


def test_c2_crash_during_compensation(Cc):
    assert Cc["C2"]["pass"] and Cc["C2"]["points"] >= 6


def test_c3_pivot_last_and_escalates(Cc):
    assert Cc["C3"]["pass"]


# -- D
def test_d1_fencing_rejects_stale_write(Dd):
    assert Dd["D1"]["pass"]


def test_d2_without_fencing_stale_write_applies(Dd):
    assert Dd["D2"]["pass"]


def test_d3_tokens_monotonic(Dd):
    assert Dd["D3"]["pass"]


def test_d4_race_one_winner(Dd):
    assert Dd["D4"]["pass"]


# -- E
def test_e1_approval_bound_to_digest(E):
    assert E["E1"]["pass"]


def test_e2_late_approval_expires_across_crash(E):
    assert E["E2"]["pass"]


def test_e3_precondition_drift_is_stale(E):
    assert E["E3"]["pass"]


def test_e4_signal_while_no_worker(E):
    assert E["E4"]["pass"]


# -- F
def test_f1_outbox_exactly_one_card(F):
    assert F["F1"]["pass"]


def test_f2_dual_write_inconsistent(F):
    assert F["F2"]["pass"]


# -- G
def test_g1_unversioned_change_detected(G):
    assert G["G1"]["pass"]


def test_g2_version_marker(G):
    assert G["G2"]["pass"]


# -- H
def test_h1_two_workers_200_workflows(H):
    h = H["H1"]
    assert h["pass"] and h["crash_points_fired"] >= 80 and h["ledger_max_used"] <= h["ledger_cap"]


def test_h2_switch_stops_writes(H):
    assert H["H2"]["pass"]


# -- engine unit tests
def test_store_rejects_wrong_expected_seq():
    s = D.Store(D.Clock())
    s.append("x", "Started", {"kind": "k", "input": {}}, expect=0)
    with pytest.raises(D.ConcurrencyError):
        s.append("x", "Other", {}, expect=0)


def test_outbox_row_is_in_same_transaction():
    s = D.Store(D.Clock())
    s.append("x", "Started", {"kind": "k", "input": {}}, expect=0, outbox=("card:x", {"a": 1}))
    assert len(s.unpublished()) == 1
    with pytest.raises(D.ConcurrencyError):
        s.append("x", "Started", {}, expect=0, outbox=("card:x2", {}))
    assert len(s.unpublished()) == 1          # the failed append did not leave an outbox row


def test_estate_idempotency_key():
    e = D.Estate()
    e.write(T, "scale", 2, key="k")
    r = e.write(T, "scale", 2, key="k")
    assert r.get("deduplicated") and e.canary[T] == 2


def test_ledger_bound_refuses_over_cap():
    lg = D.Ledger(3)
    assert lg.reserve("a", 2)["ok"] and not lg.reserve("b", 2)["ok"] and lg.reserve("a", 2).get("repeat")


def test_late_signal_is_timeout():
    w, s = C.fresh()
    W = D.Worker("w", s, w)
    W.start("wf", "shift_traffic", D.standard_input(T, ttl=10), D.proposal_for(T))
    assert W.run("wf")["status"] == "waiting"
    w.clock.advance(11)
    D.approve(s, w, "wf", T)
    assert W.run("wf")["status"] == "expired"


def test_rejection_ends_without_write():
    w, s = C.fresh()
    W = D.Worker("w", s, w)
    W.start("wf", "shift_traffic", D.standard_input(T), D.proposal_for(T))
    W.run("wf")
    D.approve(s, w, "wf", T, decision="reject")
    assert W.run("wf")["status"] == "rejected" and not w.estate.writes


def test_lease_blocks_second_worker():
    w, s = C.fresh()
    W1, W2 = D.Worker("a", s, w), D.Worker("b", s, w)
    W1.start("wf", "shift_traffic", D.standard_input(T), D.proposal_for(T))
    assert W1.run("wf")["status"] == "waiting"
    assert W2.run("wf")["status"] == "busy"


def test_record_view_has_intents_and_outcomes():
    r = C.run_one()
    lines, unknown = D.record_from_history(r["s"].history("wf-1"))
    assert [l["kind"] for l in lines] == ["intent", "outcome", "intent", "outcome"] and not unknown
