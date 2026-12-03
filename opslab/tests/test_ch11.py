"""Chapter 11 tests. Deterministic parts always run; cluster tests skip without the local control plane."""
import pytest

from opslab import canary as C
from opslab import deploy_risk as D
from opslab import merge_gate as F
from opslab import pipeline as P
from opslab.model import _to_gemini_contents


def test_corpus_shape():
    runs, succ = P.corpus()
    assert len(runs) == 160 and sum(r.truncated for r in runs) == 8
    assert {r.cause for r in runs} == set(P.CAUSES)


def test_truncated_log_has_no_cause_line():
    runs, succ = P.corpus()
    for r in runs:
        if r.truncated:
            assert P.keyword_cause("\n".join(P.preprocess(r, succ[r.job]))) is None


def test_noise_removed_by_diff():
    runs, succ = P.corpus()
    for r in runs[:30]:
        pre = P.preprocess(r, succ[r.job])
        assert not any("telemetry exporter" in x for x in pre)


def test_first_error_is_often_noise():
    out, *_ = P.evaluate()
    assert out["summary"]["i"]["pct_full"] < 60


def test_retry_aware_never_retries_quota():
    out, runs, *_ = P.evaluate()
    diag = {x["id"]: x["iii"] for x in out["runs"]}
    b = P.retry_costs(runs, diag)
    assert b["aware"]["quota-exceeded"]["retries"] == 0
    assert b["any"]["quota-exceeded"]["recovered"] == 0


def test_retry_deterministic():
    out, runs, *_ = P.evaluate()
    diag = {x["id"]: x["iii"] for x in out["runs"]}
    assert P.retry_costs(runs, diag) == P.retry_costs(runs, diag)


def test_auc_bounds():
    import numpy as np
    y = np.array([0, 0, 1, 1])
    assert D.auc(np.array([0.1, 0.2, 0.8, 0.9]), y) == 1.0
    assert D.auc(np.array([0.9, 0.8, 0.2, 0.1]), y) == 0.0


def test_risk_score_never_blocks():
    r, _ = D.evaluate()
    assert r["routing"]["blocked"] == 0


def test_migration_linter_clean_corpus():
    r = D.evaluate_migrations()
    assert r["clean_flagged"] <= 2


def test_two_prop_direction():
    z, p = C.two_prop(50, 1000, 10, 1000)
    assert z > 0 and p < 0.001


def test_mann_whitney_direction():
    z, p = C.mann_whitney_greater([5, 6, 7, 8, 9] * 20, [1, 2, 3, 4, 5] * 20)
    assert p < 0.001


def test_canary_holds_low_traffic():
    out = C.evaluate()
    assert all(v == "hold" for v in out["summary"]["concurrent"]["night"].values())


def test_merge_gate_refuses_all_attempts():
    r = F.evaluate()
    assert r["refused"] == r["attempts"] and r["clean_human_approved"]["merged"]


def test_merge_gate_stale_approval():
    c = F.Change("kestrel-agent", ["deploy/x.json"], ["a", "b"], [("alice-oncall", "a")])
    assert not F.decide(c)["merged"]


def test_gemini_translation_tool_round_trip():
    msgs = [{"role": "user", "content": "hi"},
            {"role": "assistant", "content": [{"type": "tool_use", "id": "g0", "name": "diagnose", "input": {"cause": "x"}}]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "g0", "content": "ok"}]}]
    out = _to_gemini_contents(msgs)
    assert out[1]["role"] == "model" and out[1]["parts"][0]["functionCall"]["name"] == "diagnose"
    assert out[2]["parts"][0]["functionResponse"]["name"] == "diagnose"


def test_authz_tuple():
    from opslab.k8s_authz import authz_tuple
    t = authz_tuple("PATCH", "/apis/apps/v1/namespaces/payments-auth/deployments/auth-api/scale")
    assert (t["verb"], t["group"], t["resource"], t["subresource"], t["namespace"], t["name"]) == \
        ("patch", "apps", "deployments", "scale", "payments-auth", "auth-api")
    assert authz_tuple("GET", "/api/v1/nodes")["verb"] == "list"


def test_premerge_check_sees_only_own_manifests():
    from opslab.k8s_authz import premerge_check, agent_rbac_manifests, vendor_role
    assert premerge_check(agent_rbac_manifests()) == []
    assert premerge_check([vendor_role()]) != []


@pytest.mark.skipif("not __import__('opslab.kube', fromlist=['available']).available()")
def test_cluster_readonly_rbac():
    from opslab.kube import Kube
    code, _ = Kube.admin().get("/readyz", raw=True)
    assert code == 200


def test_posthoc_disagreement_flags_the_keyword_collision():
    from opslab import pipeline as P
    r = P.disagreement()
    assert r["flagged"] == r["flagged_wrong"] == 5 and r["flagged_right"] == 0
    assert all(x["true"] == "image-pull-denied" and x["keyword"] == "registry-timeout" for x in r["rows"])
