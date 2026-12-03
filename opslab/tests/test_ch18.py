"""Chapter 18 unit tests (no API server, no model)."""
import copy

import numpy as np

from opslab import team18 as T
from opslab import vendor18 as V


def test_model_files_parse():
    m, dr = T.load_model()
    assert len(m["agents"]) == 8 and len(dr["decisions"]) == 10


def test_registry_flags_only_unowned_agent():
    m, _ = T.load_model()
    cluster = {a["name"]: (T.annotations_for(a) or {}) for a in m["agents"]}
    f = T.owner_findings(T.registry_check(m, cluster))
    assert {x["agent"] for x in f} == {"capacity-forecaster"}


def test_registry_flags_agent_missing_from_model():
    m, _ = T.load_model()
    cluster = {a["name"]: (T.annotations_for(a) or {}) for a in m["agents"]}
    cluster["shadow-agent"] = {"opslab.io/owner": "x", "opslab.io/oncall": "y", "opslab.io/tier": "read"}
    f = T.registry_check(m, cluster)
    assert any(x["agent"] == "shadow-agent" and "not in operating model" in x.get("missing", []) for x in f)


def test_decision_check_finds_injected_faults():
    _, dr = T.load_model()
    assert sorted(x["decision"] for x in T.decision_check(dr)) == ["raise-autonomy-tier", "retire-agent"]
    d2 = copy.deepcopy(dr)
    d2["decisions"]["raise-autonomy-tier"]["platform-lead"] = "C"
    d2["decisions"]["retire-agent"]["platform-lead"] = "D"
    assert T.decision_check(d2) == []


def test_catch_all_queue_waits_for_working_hours():
    # Saturday 03:00 of week 1 -> Monday 09:30 of week 2
    t = 5 * 1440 + 180
    assert T.next_business_check(t) == 7 * 1440 + 570


def test_routing_owned_fast_unowned_slow():
    m, _ = T.load_model()
    rt = T.route(m, T.alerts(m))
    own = [x["ack_min"] for x in rt if x["routed"] != "catch-all"]
    un = [x["ack_min"] for x in rt if x["routed"] == "catch-all"]
    assert np.median(own) < 10 and min(un) > 10


def test_population_deterministic():
    t1, a1, b1 = V.population(); t2, a2, b2 = V.population()
    assert (t1 == t2).all() and (a1 == a2).all() and (b1 == b2).all()


def test_crossover_and_cost():
    assert abs(V.crossover() - 292 / 5.75) < 1e-9
    a, b = V.cost(240)
    assert a == 1440.0 and b == 352.0


def test_reconcile_by_id_and_by_name():
    ev = [{"user": {"username": "system:serviceaccount:ch18-pilot:vendor-b"}, "verb": "patch", "stage": "ResponseComplete",
           "responseStatus": {"code": 200}, "auditID": "x1", "objectRef": {"name": "svc-01"}}]
    r = V.reconcile(ev, "vendor-b", [{"audit_id": "x1"}])
    assert r["matched_by_id"] == 1
    ev2 = [dict(ev[0], user={"username": "system:serviceaccount:ch18-pilot:vendor-a"}, auditID=i) for i in ("a", "b")]
    r2 = V.reconcile(ev2, "vendor-a", "Scaled svc-01 up by two replicas.\nScaled svc-01 up by two replicas.")
    assert r2["matched_by_id"] == 0 and r2["name_only_ambiguous"] == 2


def test_weights_share_bounds():
    sc = {"A": {"accuracy": 5, "evidence": 1, "authority": 1, "cost": 1, "lock-in": 1},
          "B": {"accuracy": 1, "evidence": 5, "authority": 5, "cost": 5, "lock-in": 5}}
    w = V.weights(sc, n=2000)
    assert 0 < w["A_wins_share"] < 0.2
