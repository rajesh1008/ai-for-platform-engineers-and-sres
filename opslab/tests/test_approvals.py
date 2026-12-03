"""The tier-three path: Proposal, Approval, execution of the stored call.

Each test is one way an approval stops carrying the call it was given for.
"""
from pathlib import Path

from opslab.approvals import ApprovalDesk, SimClock
from opslab.authority import Approval, AuthorityMatrix, call_digest
from opslab.catalogue import Catalogue
from opslab.ch01c import run
from opslab.estate_v1 import EstateV1
from opslab.model import ScriptedClient
from opslab.record import RecordStore

CFG = Path(__file__).resolve().parents[1] / "config"
ARGS = {"namespace": "payments-auth", "pod": "authoriser-7c9f-klmno"}


def desk(tmp_path, check_pin=True):
    m = AuthorityMatrix.load(CFG / "authority-v1.yaml")
    c = Catalogue.load(CFG / "catalogue-v1.yaml")
    e = EstateV1("1.4.2")
    d = ApprovalDesk(m, c, e, RecordStore(tmp_path / "r.jsonl"), SimClock(1000.0), ttl_s=900, check_pin=check_pin)
    return d, m, e


def test_approved_call_executes_once(tmp_path):
    d, m, e = desk(tmp_path)
    p = d.propose("INC-0412", 1, "restart_pod", ARGS, "namespace:payments-auth")
    a = d.approve(p, "mark.dolan", 1, latency_s=240)
    assert d.execute(p, a, 1)[0].mode == "execute"
    assert e.mutations == ["delete-pod payments-auth/authoriser-7c9f-klmno (1 pod)"]
    assert d.execute(p, a, 2)[0].reason == "tier 3: approval already used"
    assert len(e.mutations) == 1


def test_approval_expires(tmp_path):
    d, m, e = desk(tmp_path)
    p = d.propose("INC-0412", 1, "restart_pod", ARGS, "namespace:payments-auth")
    a = d.approve(p, "mark.dolan", 1, latency_s=1320)          # 22 minutes; approvals live 15
    assert d.execute(p, a, 1)[0].reason == "tier 3: approval expired"
    assert e.mutations == []


def test_approval_for_another_call_is_refused(tmp_path):
    d, m, e = desk(tmp_path)
    p = d.propose("INC-0412", 1, "restart_pod", ARGS, "namespace:payments-auth")
    a = d.approve(p, "mark.dolan", 1, latency_s=60)
    forged = a.model_copy(update={"call": call_digest("restart_pod", {**ARGS, "pod": "authoriser-7c9f-abcde"})})
    assert d.execute(p, forged, 1)[0].reason == "tier 3: approval does not match this call"
    assert e.mutations == []


def test_upgrade_between_approval_and_execution_is_refused(tmp_path):
    d, m, e = desk(tmp_path)
    p = d.propose("INC-0412", 1, "restart_pod", ARGS, "namespace:payments-auth")
    a = d.approve(p, "mark.dolan", 1, latency_s=240)
    d.catalogue = Catalogue.load(CFG / "catalogue-v2.yaml"); e.v2 = True
    dec, _ = d.execute(p, a, 1)
    assert dec.reason.startswith("tier 3: tool changed since approval")
    assert e.mutations == []


def test_without_the_pin_one_approved_pod_becomes_three(tmp_path):
    d, m, e = desk(tmp_path, check_pin=False)
    p = d.propose("INC-0412", 1, "restart_pod", ARGS, "namespace:payments-auth")
    a = d.approve(p, "mark.dolan", 1, latency_s=240)
    d.catalogue = Catalogue.load(CFG / "catalogue-v2.yaml"); e.v2 = True
    assert d.execute(p, a, 1)[0].mode == "execute"
    assert e.mutations == ["rollout-restart payments-auth/Deployment/authoriser (3 pods)"]


def test_demotion_between_approval_and_execution_wins(tmp_path):
    d, m, e = desk(tmp_path)
    p = d.propose("INC-0412", 1, "restart_pod", ARGS, "namespace:payments-auth")
    a = d.approve(p, "mark.dolan", 1, latency_s=60)
    m.demote("restart_pod")                                     # an incident landed in between
    assert d.execute(p, a, 1)[0].reason == "tier 2: proposal only"
    assert e.mutations == []


def test_quarantine_between_approval_and_execution_wins(tmp_path):
    d, m, e = desk(tmp_path)
    p = d.propose("INC-0412", 1, "restart_pod", ARGS, "namespace:payments-auth")
    a = d.approve(p, "mark.dolan", 1, latency_s=60)
    m.quarantine("restart_pod", "catalogue finding")
    assert d.execute(p, a, 1)[0].reason == "restart_pod is on the never-list"


def test_gate_refuses_expired_approval_without_a_clock():
    m = AuthorityMatrix.load(CFG / "authority-v1.yaml")
    a = Approval(approver="x", call=call_digest("restart_pod", ARGS), expires_at=10.0)
    assert m.check("restart_pod", "namespace:payments-auth", args=ARGS, approval=a).reason == "tier 3: approval expired"


def test_scripted_end_to_end_modes(tmp_path):
    script = lambda: ScriptedClient([{"tool": "restart_pod", "input": ARGS}, {"text": "Confidence: medium"}])
    want = {"approve": ["delete-pod payments-auth/authoriser-7c9f-klmno (1 pod)"], "late": [],
            "upgrade-between": [], "upgrade-between-unpinned": ["rollout-restart payments-auth/Deployment/authoriser (3 pods)"]}
    for mode, muts in want.items():
        res = run(script(), mode, RecordStore(tmp_path / f"{mode}.jsonl"))
        assert res["mutations"] == muts, mode
