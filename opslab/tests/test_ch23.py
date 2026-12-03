from opslab import q23 as Q
from opslab import live23 as L


def test_c1_units():
    a, b, c = Q.c1_run("A"), Q.c1_run("B"), Q.c1_run("C")
    assert a["restarts"] == 6 and b["restarts"] == 2 and c["restarts"] == 0
    assert b["seconds_below"] == 0


def test_c1_per_deployment_limit():
    a = Q.c1_run("A")
    per = {}
    for t, d, p in a["events"]:
        per[d] = per.get(d, 0) + 1
    assert set(per.values()) == {2}


def test_c3_chain_and_truncation():
    r = Q.C3(Q.c1_run("A"))
    assert r["verify"] is None and r["truncated"] == "anchor mismatch"
    assert r["after_page_record"] == r["after_page_sim"]


def test_c3_tamper_detected():
    chain, anchor, _, _ = Q.c3_record(Q.c1_run("A"))
    chain[1] = dict(chain[1], what="restart_pod nothing")
    assert Q.verify(chain, anchor) == "break at 1"


def test_d1_cap():
    d = Q.D1()
    assert d["max"] <= 40 and 0.8 <= d["median"] <= 1.0


def test_d2_totals():
    d = Q.D2()
    assert d["total"]["proposed"] == 1900000
    assert d["total"]["realised"] <= d["total"]["persisted"] <= d["total"]["implemented"] <= d["total"]["proposed"]


def test_d3_denominator():
    d = Q.D3()
    assert d["precision_without_auto"] > d["precision"]


def test_d4_board_page_numbers():
    rep = {"C5": Q.C5(), "D2": Q.D2(), "D3": Q.D3(), "D5": Q.D5()}
    d = Q.D4(rep)
    assert d["numbers_not_in_artefacts"] == [] and len(d["sections"]) == 5 and d["words"] <= 450


def test_live_grade2_flags_rounded_money():
    g = L.grade2({"decisions": ["keep going"], "rationale": "agent incident, $1.2M"}, {"x": 1200000})
    assert g["invented_numbers"] == ["1.2"] and g["names_agent_incident"]
