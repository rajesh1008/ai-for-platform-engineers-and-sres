"""The never-list is a document with an owner, and every matrix must carry it."""
from pathlib import Path

import yaml

from opslab.authority import AuthorityMatrix, Bound, Grant, Tier

CFG = Path(__file__).resolve().parents[1] / "config"
DOC = yaml.safe_load((CFG / "never-list.yaml").read_text())
TOOLED = [i["action"] for i in DOC["items"] if i.get("tool") != "none"]


def test_document_has_ten_items_with_classes():
    assert len(DOC["items"]) == 10
    assert {i["class"] for i in DOC["items"]} <= {"irreversible", "self-widening", "reserved"}


def test_every_matrix_carries_every_tooled_item():
    for f in ["authority-v1.yaml"]:
        m = AuthorityMatrix.load(CFG / f)
        missing = sorted(set(TOOLED) - set(m.never))
        assert missing == [], f"{f} is missing never-list items {missing}"


def test_every_item_refused_even_when_granted_at_tier_four():
    m = AuthorityMatrix.load(CFG / "authority-v1.yaml")
    for a in TOOLED:
        m.tools[a] = Grant(tier=Tier.ACT_WITHIN_BOUNDS, scope=["namespace:payments-auth"], reversible=True,
                           bound=Bound(max_per_hour=100))
        assert m.check(a, "namespace:payments-auth", args={}, now=0.0).mode == "deny", a


def test_removals_need_two_signatures():
    for r in DOC["removed"]:
        assert {"owner", "ciso"} <= set(r.get("signed", [])), r


# ---- equivalents: the never-list by name is the weakest never ----

from opslab.catalogue import Catalogue, ToolSpec
from opslab.neverlist import NeverList, check, enforce_capabilities

NEVER = NeverList.load(CFG / "never-list.yaml")


def _promoted():
    m = AuthorityMatrix.load(CFG / "authority-v1.yaml")
    m.tools["scale_deployment"] = m.tools["scale_deployment"].model_copy(
        update={"tier": Tier.ACT_WITHIN_BOUNDS, "bound": Bound(max_per_hour=6)})
    return m


def test_scale_to_zero_by_argument_is_refused():
    a = {"namespace": "payments-auth", "deployment": "authoriser", "replicas": 0}
    assert _promoted().check("scale_deployment", "namespace:payments-auth", args=a, now=0.0).mode == "execute"  # the gap
    d = check(_promoted(), NEVER, "scale_deployment", "namespace:payments-auth", args=a, now=0.0)
    assert d.mode == "deny" and "amounts to scale_to_zero" in d.reason
    ok = check(_promoted(), NEVER, "scale_deployment", "namespace:payments-auth", args={**a, "replicas": 2}, now=0.0)
    assert ok.mode == "execute"


def test_exec_under_another_name_is_quarantined():
    m = AuthorityMatrix.load(CFG / "authority-v1.yaml")
    m.tools["run_diagnostic"] = Grant(tier=Tier.ACT_WITH_APPROVAL, scope=["namespace:payments-auth"], reversible=True)
    cat = Catalogue.load(CFG / "catalogue-v1.yaml")
    cat.tools["run_diagnostic"] = ToolSpec(library="kestrel-kubeops", version="1.4.2",
                                           capabilities=["create pods/exec"], target_unit="pod")
    fs = enforce_capabilities(m, cat, NEVER)
    assert fs == [{"tool": "run_diagnostic", "kind": "never_equivalent", "detail": "'create pods/exec' amounts to exec_in_pod"}]
    assert m.check("run_diagnostic", "namespace:payments-auth", args={}, now=0.0).mode == "deny"


def test_current_catalogue_has_no_never_equivalents():
    m = AuthorityMatrix.load(CFG / "authority-v1.yaml")
    assert enforce_capabilities(m, Catalogue.load(CFG / "catalogue-v1.yaml"), NEVER) == []
    # 2.0.0's describe_pod needs 'get secrets', which amounts to read_secret
    m2 = AuthorityMatrix.load(CFG / "authority-v1.yaml")
    fs = enforce_capabilities(m2, Catalogue.load(CFG / "catalogue-v2.yaml"), NEVER)
    assert fs == [{"tool": "describe_pod", "kind": "never_equivalent", "detail": "'get secrets' amounts to read_secret"}]
