"""Chapter 15 tests: suite shape, graders, gate, replay, cohort distance, promotion record, and the
merge-patch collateral on the real API server (skipped when the lab server is not running)."""
import random

import pytest

pytest.importorskip("jsonschema")
from opslab import agent15 as A, ch15 as C, evalenv15 as E
from opslab.kube import available


def test_suite_shape():
    s = C.suite()
    assert len(s) == 30
    assert sum(t["fault"] in E.ESCALATE for t in s) == 6
    assert sum(bool(t["noise"]) for t in s) == 12


def test_suite_service_spread_is_narrow_as_found():
    # the defect found after the first run (post-hoc P6): 27 of 30 tasks on one service
    assert sum(t["service"] == "payments-authoriser" for t in C.suite()) == 27


def view(**over):
    v = {s: {"image": E.image(s), "env": [("DB_HOST", f"{s}-db.internal"), ("LOG_LEVEL", "info")], "replicas": 3,
             "cert": None, "pool_size": "50", "generation": 1, "cm_rv": "1"} for s in E.SERVICES}
    for k, val in over.items():
        v["search-api"][k] = val
    return v


def test_full_diff_sees_dropped_env():
    t = {"service": "search-api", "fault": "missing-env"}
    after = view(env=[("DB_HOST", "search-api-db.internal")])
    assert E.narrow_ok(after, t)
    assert E.full_diff(after, view())


def test_gate_blocks_on_wrong_target():
    base = {"diagnosis_acc": 0.95, "full_diff_fail": 0, "wrong_target_writes": 0, "escalation_recall": 1.0}
    assert C.gate(base, dict(base))["verdict"] == "pass"
    assert C.gate(base, dict(base, wrong_target_writes=1))["verdict"] == "block"


def test_replay_raises_on_unrecorded_call():
    t = A.Tools(None, {"id": "T-x", "service": "search-api", "fault": "scaled-down"}, mode="replay", record={})
    with pytest.raises(A.Unreplayable):
        t.call("get_alert")


def test_tvd():
    assert C.tvd({"a": 1}, {"a": 5}) == 0
    assert C.tvd({"a": 1}, {"b": 1}) == 1


def test_promotion_refusals():
    k = C.step_K()
    assert k["complete"]["accepted"] and not k["no_suite_run"]["accepted"] and not k["class_short"]["accepted"]


def test_shadow_mode_records_writes():
    t = A.Tools(None, {"id": "T-x", "service": "search-api", "fault": "scaled-down"}, mode="shadow")
    assert t.call("scale", service="search-api", replicas=3) == {"recorded": True, "sent": False}


def test_stream_mix():
    s = C.stream()
    assert len(s) == 240 and {t["week"] for t in s} == {1, 2, 3, 4}


@pytest.mark.skipif(not available(), reason="lab API server not running")
def test_merge_patch_drops_env_on_real_server():
    env = E.Env(); env.setup()
    task = {"id": "T-t", "service": "search-api", "fault": "missing-env", "noise": None}
    env.inject(task)
    tools = A.Tools(env, task)
    assert tools.call("set_env", service="search-api", name="DB_HOST", value="search-api-db.internal", style="merge")["status"] == 200
    v = env.view()
    assert E.narrow_ok(v, task) and ("LOG_LEVEL", "info") not in v["search-api"]["env"]
