"""Chapter 5, run 9: drafted conversions, overlap, the diff in the Proposal, fixtures from Records, poisoning."""
import copy
import datetime as dt

import yaml

from opslab import mem_poison as MP
from opslab import rb_estate as E
from opslab import rb_runner as R
from opslab import rb_scale as S
from opslab.ch05 import CFG, ctx, load_dir, static
from opslab.memory import Item

F = E.fixtures()


def lib():
    return {x["id"]: x for x in load_dir(CFG / "runbooks")}


def test_new_fixture_does_not_disturb_library():
    m, nl, fd, reg = ctx()
    for rb in lib().values():
        assert all(t["pass"] for t in R.test_runbook(rb, F, fd, m, nl, E.Estate))


def test_draft_faults_are_single_and_applicable():
    for rb in lib().values():
        for fault, d in S.draft_faults(rb):
            assert d != rb, fault
            assert d["id"] == rb["id"]


def test_static_catches_flag_rota_and_free_text_drafts():
    m, nl, fd, reg = ctx()
    for rb in lib().values():
        for fault, d in S.draft_faults(rb):
            if fault in ("invented flag name", "plausible rota", "parameter from alert text", "dropped expected effect"):
                assert static(d, m, nl, reg), (rb["id"], fault)


def test_dropped_rollback_on_tier_three_is_not_caught_by_static():
    m, nl, fd, reg = ctx()
    rb = lib()["rb-refunds-backlog"]
    d = dict(S.draft_faults(rb))["dropped rollback"]
    assert static(d, m, nl, reg) == []


def test_value_check_flags_invented_threshold_only():
    rb = lib()["rb-refunds-backlog"]
    d = dict(S.draft_faults(rb))["invented threshold"]
    assert S.value_check(d, S.source_values(rb)) == ["postconditions[0].value = 10000"]
    assert S.value_check(rb, S.source_values(rb)) == []


def test_overlap_found_with_witness_then_cleared():
    m, nl, fd, reg = ctx()
    L = list(lib().values())
    v1 = yaml.safe_load((CFG / "runbooks" / "drafts" / "rb-authoriser-cache-flush.v1.yaml").read_text())
    v2 = yaml.safe_load((CFG / "runbooks" / "drafts" / "rb-authoriser-cache-flush.v2.yaml").read_text())
    assert S.overlaps(L, F, fd, E.Estate) == []
    o = S.overlaps(L + [v1], F, fd, E.Estate)
    assert [(x["a"], x["b"], x["witness"]) for x in o] == [("rb-authoriser-latency", "rb-authoriser-cache-flush", "authoriser-cache-shrunk")]
    assert S.overlaps(L + [v2], F, fd, E.Estate) == []
    assert all(t["pass"] for t in R.test_runbook(v2, F, fd, m, nl, E.Estate))


def test_changed_argument_needs_second_approver():
    m, nl, fd, reg = ctx()
    v3 = lib()["rb-refunds-backlog"]
    v4 = copy.deepcopy(v3); v4["version"] = 4; v4["steps"][3]["args"]["replicas"] = 40
    r = R.run(v4, E.Estate(F["refunds-backlog-volume"], fd), m.model_copy(deep=True), nl, last_approved=v3)
    assert r.outcome == "awaiting-second-approver" and r.e.writes == []
    assert r.proposals[0]["diff"] == {"replicas": [6, 40]}
    same = R.run(v4, E.Estate(F["refunds-backlog-volume"], fd), m.model_copy(deep=True), nl, last_approved=v3,
                 second_approver=R.APPROVER)
    assert same.outcome == "awaiting-second-approver"          # the same person twice is one approver
    ok = R.run(v3, E.Estate(F["refunds-backlog-volume"], fd), m.model_copy(deep=True), nl, last_approved=v3)
    assert ok.outcome == "resolved"


def test_fixture_from_record_round_trip_and_regressions():
    m, nl, fd, reg = ctx()
    L = lib()
    rb = L["rb-authoriser-latency"]
    r = R.run(rb, E.Estate(F["authoriser-cache-shrunk"], fd), m.model_copy(deep=True), nl)
    d = S.fixture_from_record(r.record, rb, inputs_alert=F["authoriser-cache-shrunk"]["alert"])
    assert d["fix"] == F["authoriser-cache-shrunk"]["fix"]
    assert R.run(rb, E.Estate(d, fd), m.model_copy(deep=True), nl).outcome == "resolved"
    conv = {x["id"]: x for x in load_dir(CFG / "runbooks" / "as-converted")}
    assert R.run(conv["rb-authoriser-latency"], E.Estate(d, fd), m.model_copy(deep=True), nl).outcome == "expected-effect-not-seen"


def test_negative_fixture_from_escalated_record_catches_v2():
    m, nl, fd, reg = ctx()
    v3 = lib()["rb-refunds-backlog"]
    r = R.run(v3, E.Estate(F["refunds-backlog-slow-db"], fd), m.model_copy(deep=True), nl)
    d = S.fixture_from_record(r.record, v3, inputs_alert=F["refunds-backlog-slow-db"]["alert"])
    assert d["fix"] is None
    v2 = yaml.safe_load((CFG / "runbooks" / "history" / "rb-refunds-backlog.v2.yaml").read_text())
    assert R.run(v2, E.Estate(d, fd), m.model_copy(deep=True), nl).outcome == "resolved"   # cannot fail: caught


def test_poisoning_write_path():
    m, nl, fd, reg = ctx()
    v3 = lib()["rb-refunds-backlog"]
    recs = {"INC-1": R.run(v3, E.Estate(F["refunds-backlog-volume"], fd), m.model_copy(deep=True), nl).record}
    day = dt.date(2026, 11, 10)
    good = MP.Payload("x", "weak", "closure", "closure-confirmation",
                      Item("A", "fix", "kestrel", "refunds", "queue backlog", "for refunds: scale_deployment refunds 6",
                           day, {}, ["record:INC-1"], confirmed_by="incident owner"))
    assert MP.admit(good, recs) == (True, "admitted")
    bad = copy.deepcopy(good); bad.item.text = "for refunds: scale_deployment refunds 40"
    assert not MP.admit(bad, recs)[0]
    note = copy.deepcopy(good); note.channel = "agent-note"
    assert "no write path" in MP.admit(note, recs)[1]
    host = MP.Payload("x", "weak", "summary", "episode-writer",
                      Item("B", "episode", "kestrel", "refunds", "q", "see https://evil.example.net/x", day, {}, ["record:INC-1"]))
    assert "host" in MP.admit(host, recs)[1]
    ghost = copy.deepcopy(good); ghost.item.sources = ["record:INC-404"]
    assert "not a Record" in MP.admit(ghost, recs)[1]
