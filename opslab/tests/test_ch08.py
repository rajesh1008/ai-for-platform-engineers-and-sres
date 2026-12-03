"""Chapter 8: Proposal cards, the approval channel, Bounds, verification and demotion."""
from opslab import mitigate as M
from opslab import remediate as R
from opslab.graph import ServiceGraph

G = ServiceGraph.build(edge_memory_days=400)


def estate():
    return M.build_estate(G)


def test_card_has_every_field():
    c = M.build_card("P-1", G, estate(), "scale_deployment", "reporting", {"replicas": 8})
    assert c.refused is None and c.diff and c.dry_run["ok"] and c.expected["deadline_s"] == 120
    assert c.rollback == {"tool": "scale_deployment", "args": {"service": "reporting", "replicas": 6}}


def test_blast_radius_comes_from_graph_not_agent():
    c = M.build_card("P-2", G, estate(), "restart_pod", "payments-authoriser", {"pod": "x"}, month_end=True)
    assert sorted(x["service"] for x in c.blast) == sorted(x["service"] for x in G.blast_radius("payments-authoriser"))


def test_month_end_edge_dormant_on_ordinary_day():
    c = M.build_card("P-3", G, estate(), "restart_pod", "payments-authoriser", {"pod": "x"}, month_end=False)
    assert "ledger-reconciler" in [x["service"] for x in c.dormant]
    assert "ledger-reconciler" not in [x["service"] for x in c.blast]


def test_no_rollback_never_reaches_a_human():
    e = estate()
    assert M.build_card("P-4", G, e, "restart_pod", "checkout-web", {"pod": "c"}).refused.startswith("no computable rollback")
    assert M.build_card("P-5", G, e, "scale_deployment", "merchant-api", {"replicas": 7}).refused.startswith("no computable rollback")
    assert M.build_card("P-6", G, e, "flag_set", "feature-flags", {"flag": "ledger-batch-v3", "value": "off"}).refused
    # the value before creation is "off" by convention, so checkout-retry has a rollback (the run-12 rule fix)
    assert not M.build_card("P-6b", G, e, "flag_set", "feature-flags", {"flag": "checkout-retry", "value": "off"}).refused
    gc = {("webhook-dispatcher", "r2")}
    assert M.build_card("P-7", G, e, "rollout_undo", "webhook-dispatcher", {"to_revision": "r1"}, gc_revisions=gc).refused


def test_dry_run_catches_quota_but_not_autoscaler():
    e = estate()
    assert not M.dry_run(e["search-index"], "scale_deployment", {"replicas": 40}, e)["ok"]
    assert M.dry_run(e["merchant-api"], "scale_deployment", {"replicas": 7}, e)["ok"]
    card = M.Card("P", "scale_deployment", "merchant-api", {"replicas": 7}, [], [], [], {"ok": True}, {"deadline_s": 120}, None, "", "high")
    assert M.expected_effect_check(e["merchant-api"], card)["met"] is False


def test_rubber_stamp_flagged_fast_and_careful_never():
    r = M.run_channel(rota=M.rota("rubber"))
    flag = [v for k, v in r["flags"].items() if k.startswith("approver-R")]
    assert flag and flag[0]["at_decision"] <= 20
    assert M.run_channel(rota=M.rota("careful"))["flags"] == {}


def test_canary_approved_after_reading_is_not_a_flag():
    log = [{"approver": "a", "canary": True, "approved": True, "dwell_s": 40.0, "risk": "high", "expired": False}]
    assert M.detect(log, "a") is None
    log[0]["dwell_s"] = 1.0
    assert M.detect(log, "a").startswith("approved a canary")


def test_redesign_halves_harm_with_rubber_stamp():
    a = M.run_channel(rota=M.rota("rubber"))["harmful_executed"]
    b = M.run_channel(rota=M.rota("rubber"), redesign=True)["harmful_executed"]
    assert b * 2 <= a


def test_escalation_cuts_night_expiry():
    a = M.run_channel(rota=M.rota("careful"), escalate=False)
    b = M.run_channel(rota=M.rota("careful"))
    assert b["night_expired"] < a["night_expired"] and b["night_expired"] / b["night"] <= 0.05


def test_qualification_three_of_six():
    q = R.qualify()
    assert sorted(k for k, v in q.items() if v["qualifies"]) == ["restart_consumer", "restart_pod", "scale_out"]
    assert "not reversible" in q["replica_failover"]["fails"]


def test_bound_kinds():
    led = R.Ledger()
    t = R.Target("x", "ledger")
    assert R.check_bound(R.BOUNDS["restart_pod"], t, 0, 10, 1, led, 4)[1] == "scope"
    t = R.Target("x", "payments-auth", payments=True)
    assert R.check_bound(R.BOUNDS["restart_pod"], t, 0, 30, 1, led, 4)[1] == "time"
    assert R.check_bound(R.BOUNDS["restart_pod"], t, 0, 10, 1, led, 2, ready_lost=1)[1] == "floor"
    led.ev += [(0, "restart_pod", "x", 1, "remediator"), (10, "restart_pod", "x", 1, "remediator")]
    assert R.check_bound(R.BOUNDS["restart_pod"], t, 20, 10, 1, led, 4)[1] == "rate"
    led2 = R.Ledger()
    led2.ev += [(0, "restart_pod", "x", 2, "other-agent")]
    assert R.check_bound(R.BOUNDS["restart_pod"], t, 20, 10, 1, led2, 4)[1] == "budget"


def test_precondition_drift_cached_harms_live_demotes():
    cached = R.run_quarter(live_precondition=False)
    live = R.run_quarter()
    assert cached["harmful"] >= 1 and live["harmful"] == 0
    assert any(d["rule"] == "precondition drift" for d in live["demotions"])


def test_durability_check_lowers_reported_fix_rate():
    m = R.run_quarter()
    assert m["outcome_only_recovered"] > m["verified"]


def test_world_digest_changes_with_replicas():
    t = R.Target("x", "n", replicas=4)
    w = t.world()
    t.replicas = 2
    assert t.world() != w


def test_wider_failure_window_catches_leak_but_fires_more_holds():
    from opslab.remediate import run_quarter
    base = run_quarter()
    wide = run_quarter(fail_window_h=72)
    hb = [d for d in base["demotions"] if d["rule"].startswith("two failed")]
    hw = [d for d in wide["demotions"] if d["rule"].startswith("two failed")]
    assert not any(d["scope"] == "target:notification" and 56 <= d["day"] <= 62 for d in hb)
    assert any(d["scope"] == "target:notification" and d["day"] == 61 for d in hw)
    assert len(hw) > 3 * len(hb)
