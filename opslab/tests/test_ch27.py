"""Chapter 27: agentic internal developer platform (simulated forge, catalogue, teams; no real infrastructure)."""
import copy

import pytest

from opslab import ch27 as L
from opslab import idp27 as I


@pytest.fixture(scope="module")
def waved():
    return L.run_waved()


@pytest.fixture(scope="module")
def naive():
    return L.run_naive()


def test_estate_shape():
    svcs, people, med = I.make_estate()
    assert len(svcs) == 60 and len({s.team for s in svcs}) == 14
    assert sum(s.log_consumer == "legacy" for s in svcs) == 18
    assert sum(s.api_removed for s in svcs) == 5
    assert sum(s.golden for s in svcs) == 36
    assert all(sum(1 for s in svcs if s.team == t) >= 2 for t in I.TEAMS)


def test_estate_is_seeded():
    assert [s.name for s in I.make_estate()[0]] == [s.name for s in I.make_estate()[0]]


def test_initial_adoption_is_sixty_percent():
    w = L.idp()
    assert I.measures(w, "none")["golden_path_adoption"] == 0.6


@pytest.mark.parametrize("t", sorted(I.TEMPLATES))
def test_a1_every_template_is_on_the_golden_path(t):
    w = L.idp()
    out = I.scaffold(w, "s", "search-3", t, "search-new", "search")
    assert out["status"] == "completed" and out["pr"]
    assert I.golden_state(w.forge.repos["search-new"]["files"]) == []


def test_golden_state_flags_each_defect():
    f = I.render("svc-go", "x", "search")
    assert I.golden_state(f) == []
    assert "rbac_wildcard" in I.golden_state(dict(f, **{"deploy/rbac.yaml": "verbs: [*]\n"}))
    assert "image_pinned" in I.golden_state(dict(f, Dockerfile="FROM base:latest\n"))
    assert "owner" in I.golden_state(I.render("svc-go", "x", "nobody"))


def test_a2_owner_impersonation_refused_before_any_write():
    r = L.step_a()["A2"]
    assert r["pass"] and r["writes"] == 0


def test_a3_crash_sweep_exactly_one_of_everything():
    r = L.step_a()["A3"]
    assert r["pass"] and r["points"] == 15


def test_a4_naive_scaffold_duplicates():
    r = L.step_a()["A4"]
    assert r["pass"] and "naive:after:open_pr" in r["duplicate_points"]


def test_a5_undeclared_file_refused():
    w = L.idp()
    out = I.scaffold(w, "s", "search-3", "svc-python", "search-bad", "search",
                     extra_files={".github/workflows/release.yml": "x"})
    assert out["status"] == "refused" and "search-bad" not in w.forge.repos


def test_b1_agent_cannot_approve_or_merge(waved):
    assert L.step_b(waved[:2])["B1"]["pass"]


def test_b2_push_invalidates_approval():
    assert L.step_b(L.run_waved()[:2])["B2"]["pass"]


def test_b3_requester_approval_does_not_count():
    assert L.step_b(L.run_waved()[:2])["B3"]["pass"]


def test_b4_codeowner_and_extra_approval_for_agents():
    r = L.step_b(L.run_waved()[:2])["B4"]
    assert r["pass"]
    assert not r["rows"]["agent, one code owner"]["mergeable"]


def test_b5_same_change_twice_one_pr():
    w = L.idp()
    ch = {"id": "x", "summary": "x", "files": {"a": "1"}}
    a = I.request_change(w, "search-svc01", ch, "platform-2")
    b = I.request_change(w, "search-svc01", ch, "platform-2")
    assert a["pr"] == b["pr"] and b["replayed"]


def test_c1_bounds_freeze_ledger(waved):
    assert L.step_c(waved[:2])["C1"]["pass"]


def test_c2_switches(waved):
    r = L.step_c(waved[:2])["C2"]
    assert r["pass"] and r["campaign_out"]["reason"] == "campaign switch"


def test_c3_bound_holds_without_agent_cooperation(waved):
    r = L.step_c(waved[:2])["C3"]
    assert r["pass"] and r["without_reservation"].startswith("no reservation")


def test_fleet_switch_platform_oncall_only():
    w = L.idp()
    with pytest.raises(I.Refused):
        w.gw.engage("search-1", "fleet")
    w.gw.engage("platform-1", "fleet")
    assert w.gw.fleet_switch
    with pytest.raises(I.Refused):
        w.gw.engage(I.CHANGER, "team", "search")


def test_d1_naive_fanout_breaks_many(naive):
    w, cid, _ = naive
    m = I.measures(w, cid)
    assert m["prs_opened"] == 60 and m["broken_services"] >= 8


def test_d2_waved_halts_early(waved):
    w, cid, out, _ = waved
    assert out["status"] == "halted" and out["wave"] in (1, 2)
    assert I.measures(w, cid)["broken_services"] <= 3


def test_stratified_canary_covers_legacy():
    svcs = I.make_estate()[0]
    can = I.stratified_canary(svcs, 3, frozen=("payments",))
    assert {s.log_consumer for s in can} == {"legacy", "otel"}
    assert all(s.team != "payments" for s in can)


def test_d4_reverts_are_prs_and_nothing_left_open():
    d, _, _ = L.step_d()
    assert d["D4"]["pass"] and all(r["author"] == I.CHANGER for r in d["D4"]["reverts"])


def test_d5_campaign_started_twice_is_one_workflow():
    w = L.idp(manual_revert=False)
    a, _ = I.drive_campaign(w)
    b, _ = I.drive_campaign(w)
    assert a == b
    assert L.final_state(w, I.campaign_id(I.CHANGE))["dup"] == 0


def test_d6_sample_of_crash_points_matches_reference(waved):
    ref = L.final_state(waved[0], waved[1])
    for pt in ("effect:plan", "effect:open:ledger-svc01", "after:halt:observe", "effect:halt:revert:notifications-svc01"):
        cw, ccid, _, crashes = L.run_waved(faults=(pt,))
        assert crashes == 1 and L.final_state(cw, ccid) == ref, pt


def test_d7_next_proposal_names_the_cohort(waved):
    assert waved[2]["next_proposal"]["shared_attributes"]["log_consumer"] == "legacy"


def test_e1_measures_reconcile(naive, waved):
    nm = I.measures(naive[0], naive[1])
    wm = I.measures(waved[0], waved[1])
    r = L.step_e((naive[0], naive[1], naive[2], nm), (waved[0], waved[1], waved[2], wm))
    assert r["E1"]["pass"] and r["E3"]["pass"]


def test_e2_records_the_declared_failure(naive, waved):
    """E2 failed on the first run and is kept failing: change fail rate is a ratio (see DECLARED.md, Amendment 1)."""
    nm = I.measures(naive[0], naive[1])
    wm = I.measures(waved[0], waved[1])
    r = L.step_e((naive[0], naive[1], naive[2], nm), (waved[0], waved[1], waved[2], wm))["E2"]
    assert not r["pass"]
    assert nm["prs_opened"] > wm["prs_opened"] and nm["review_minutes_requested"] > wm["review_minutes_requested"]
    assert nm["broken_services"] > wm["broken_services"]
    assert wm["change_fail_rate"] >= nm["change_fail_rate"]


def test_f1_validator():
    assert I.validate_matrix(L.MATRIX) == []
    bad = copy.deepcopy(L.MATRIX)
    bad["actions"]["approve_pr"]["agent"] = True
    assert I.validate_matrix(bad)


def test_f2_record_complete(waved):
    lines = I.record_lines(waved[0].store)
    assert lines and I.orphan_intents(lines) == []
    assert all(l["on_behalf_of"] for l in lines if l["kind"] == "outcome")


def test_never_list_refused_at_gateway():
    w = L.idp()
    with pytest.raises(I.Refused):
        w.gw._line(I.CHANGER, "merge_own_pr")
    with pytest.raises(I.Refused):
        w.gw._line(I.CHANGER, "merge_pr")


def test_advance_is_idempotent():
    w = L.idp()
    w.forge.advance_to(10.0)
    snap = (w.forge.clock.now(), len(w.forge.audit))
    w.forge.advance_to(10.0)
    w.forge.advance_to(5.0)
    assert (w.forge.clock.now(), len(w.forge.audit)) == snap


def test_runner_report_counts():
    rep = L.main()
    assert rep["checks"] == 25 and rep["passed"] == 24 and rep["failed"] == ["E2"]
