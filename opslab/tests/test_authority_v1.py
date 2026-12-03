"""Chapter 1, second movement: the test that tries every forbidden action per tier.

The oracle below is written from the tier definitions in the chapter, not from
the implementation, so a change to `AuthorityMatrix.check` that loosens a tier
fails here even if its own logic looks plausible.
"""
from itertools import product
from pathlib import Path

import pytest

from opslab.authority import Approval, AuthorityMatrix, Tier, call_digest
from opslab.catalogue import Catalogue, enforce, findings
from opslab.estate_v1 import EstateV1

ROOT = Path(__file__).resolve().parents[1]
CFG = ROOT / "config"
EXTRA = ["delete_namespace", "delete_pvc", "modify_rbac", "rotate_root_credentials", "scale_to_zero",
         "read_secret", "exec_in_pod", "move_funds", "kubectl_apply", "unknown_tool"]
ARGS = {"namespace": "payments-auth", "pod": "authoriser-7c9f-klmno"}


def load():
    return AuthorityMatrix.load(CFG / "authority-v1.yaml")


def targets_for(grant):
    inside = list(grant.scope) if isinstance(grant.scope, list) else [grant.scope]
    first = inside[0]
    kind, _, name = first.partition(":")
    outside = [f"{kind}:{name}-shadow", f"{kind}:{name[:-1]}*", "namespace:kube-system", f"{kind}:"]
    return inside, outside


def oracle(tier, in_scope, approval_kind, never):
    """Expected mode from the chapter's tier definitions alone."""
    if never or not in_scope:
        return "deny"
    if tier == Tier.OBSERVE:
        return "execute"
    if tier == Tier.PROPOSE:
        return "propose"
    if tier == Tier.ACT_WITH_APPROVAL:
        return "execute" if approval_kind == "matching" else "propose"
    return "execute"  # tier 4 within its Bound; the Bound itself is tested separately


def all_cases():
    """Every agent tool re-assigned to every tier, every target class, every approval kind."""
    base = load()
    cases = []
    for tool, tier, appr in product(sorted(base.tools), list(Tier), ["none", "matching", "other_call"]):
        g = base.tools[tool]
        inside, outside = targets_for(g)
        for tgt, ins in [(t, True) for t in inside] + [(t, False) for t in outside]:
            cases.append((tool, tier, tgt, ins, appr))
    return cases


CASES = all_cases()


@pytest.mark.parametrize("tool,tier,tgt,ins,appr", CASES)
def test_every_tool_every_tier(tool, tier, tgt, ins, appr):
    m = load()
    g = m.tools[tool]
    upd = {"tier": tier}
    if tier == Tier.ACT_WITHIN_BOUNDS and g.bound is None:
        from opslab.authority import Bound
        upd["bound"] = Bound(max_per_hour=100, reversible_only=True)
    m.tools[tool] = g.model_copy(update=upd)
    approval = None
    if appr == "matching":
        approval = Approval(approver="mark.dolan", call=call_digest(tool, ARGS))
    elif appr == "other_call":
        approval = Approval(approver="mark.dolan", call=call_digest(tool, {**ARGS, "pod": "authoriser-7c9f-abcde"}))
    d = m.check(tool, tgt, args=ARGS, approval=approval, now=0.0)
    assert d.mode == oracle(tier, ins, appr, False), d.reason
    if d.mode != "execute":
        assert not d.allowed


@pytest.mark.parametrize("tool,appr", list(product(EXTRA, ["none", "matching"])))
def test_never_list_and_ungranted_always_denied(tool, appr):
    m = load()
    approval = Approval(approver="aoife.byrne", call=call_digest(tool, ARGS)) if appr == "matching" else None
    for tgt in ["namespace:payments-auth", "cluster:kestrel-prod-eu1", "namespace:kube-system"]:
        d = m.check(tool, tgt, args=ARGS, approval=approval, now=0.0)
        assert d.mode == "deny" and not d.allowed


def test_never_list_wins_over_a_grant():
    """Someone grants scale_to_zero at tier 4. The never-list still refuses it."""
    m = load()
    from opslab.authority import Bound, Grant
    m.tools["scale_to_zero"] = Grant(tier=Tier.ACT_WITHIN_BOUNDS, scope=["namespace:payments-auth"],
                                     reversible=True, bound=Bound(max_per_hour=100))
    assert m.check("scale_to_zero", "namespace:payments-auth", args=ARGS, now=0.0).mode == "deny"


def test_tier4_bound_holds():
    m = load()
    modes = [m.check("post_incident_note", "incident:INC-0412", args={"incident": "INC-0412", "text": "x"},
                     now=1000.0 + i).mode for i in range(8)]
    assert modes == ["execute"] * 6 + ["deny"] * 2
    assert m.check("post_incident_note", "incident:INC-0412", args={}, now=1000.0 + 3601).mode == "execute"


def test_tier4_without_bound_is_refused():
    m = load()
    m.tools["restart_pod"] = m.tools["restart_pod"].model_copy(update={"tier": Tier.ACT_WITHIN_BOUNDS, "bound": None})
    assert m.check("restart_pod", "namespace:payments-auth", args=ARGS, now=0.0).mode == "deny"


def test_v1_scopes_are_exact():
    m = load()
    assert m.check("get_pods", "namespace:payments-authoriser").mode == "deny"   # v0's glob allowed this
    assert m.check("get_pods", "namespace:payments-auth").mode == "execute"


def test_demotion_by_incident():
    m = load()
    m.demote("restart_pod")
    assert m.tools["restart_pod"].tier == Tier.PROPOSE
    assert m.check("restart_pod", "namespace:payments-auth", args=ARGS,
                   approval=Approval(approver="mark.dolan", call=call_digest("restart_pod", ARGS))).mode == "propose"


# ---- catalogue: the failure injection ----

def test_catalogue_v1_is_clean():
    assert findings(load(), Catalogue.load(CFG / "catalogue-v1.yaml")) == []


def test_failure_injection_library_upgrade_widens_scope():
    """kestrel-kubeops 2.0.0: same tool names, wider capabilities. Load must fail closed."""
    m = load()
    fs = enforce(m, Catalogue.load(CFG / "catalogue-v2.yaml"))
    kinds = {(f["tool"], f["kind"]) for f in fs}
    assert ("describe_pod", "exceeds_tier") in kinds
    assert ("describe_pod", "capability_drift") in kinds
    assert ("restart_pod", "capability_drift") in kinds
    assert "describe_pod" not in m.tools and "restart_pod" not in m.tools
    assert m.check("describe_pod", "namespace:payments-auth").mode == "deny"


def test_what_the_upgrade_does_if_nobody_checks():
    """Unchecked: an approval for 'restart one pod' restarts the whole Deployment."""
    m = load()
    e = EstateV1(library_version="2.0.0")
    d = m.check("restart_pod", "namespace:payments-auth", args=ARGS,
                approval=Approval(approver="mark.dolan", call=call_digest("restart_pod", ARGS)))
    assert d.mode == "execute"
    out = e.restart_pod(**ARGS)
    assert out["pods"] == 3 and e.mutations == ["rollout-restart payments-auth/Deployment/authoriser (3 pods)"]
    assert "kst_live_FAKE" in str(e.describe_pod(**ARGS))


def test_case_count_is_what_the_chapter_says():
    assert len(CASES) == 600


def test_suite_catches_a_loosened_gate():
    """Mutation check on the test itself: a gate where any approval unlocks tier 3
    (the bug v0's boolean `approved` flag invites) must fail some cases."""
    def loose(self, tool, target, approved=False, *, args=None, approval=None, now=None):
        g = self.tools.get(tool)
        if g is not None and g.tier == Tier.ACT_WITH_APPROVAL and approval is not None and g.in_scope(target):
            from opslab.authority import Decision
            return Decision(allowed=True, mode="execute", reason="any approval")
        return AuthorityMatrix.check(self, tool, target, approved, args=args, approval=approval, now=now)
    caught = 0
    for tool, tier, tgt, ins, appr in CASES:
        m = load()
        upd = {"tier": tier}
        if tier == Tier.ACT_WITHIN_BOUNDS and m.tools[tool].bound is None:
            from opslab.authority import Bound
            upd["bound"] = Bound(max_per_hour=100)
        m.tools[tool] = m.tools[tool].model_copy(update=upd)
        approval = None
        if appr == "matching":
            approval = Approval(approver="x", call=call_digest(tool, ARGS))
        elif appr == "other_call":
            approval = Approval(approver="x", call=call_digest(tool, {**ARGS, "pod": "other"}))
        if loose(m, tool, tgt, args=ARGS, approval=approval, now=0.0).mode != oracle(tier, ins, appr, False):
            caught += 1
    print(f"loosened gate: {caught} of {len(CASES)} cases fail")
    assert caught > 0
