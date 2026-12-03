"""Chapter 12 tests: token verification, IAM stand-in semantics, lint, drift classes and holds."""
import copy
import time

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from opslab import cloud_id as CI
from opslab import drift as DR
from opslab import ch12


@pytest.fixture(scope="module")
def keypair():
    k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return k, [CI.key_to_jwk(k.public_key(), "k1")]


def claims(**kw):
    now = time.time()
    c = {"iss": "https://issuer.test", "aud": ["sts.cloud-a.example"], "sub": "system:serviceaccount:platform-system:agent-read",
         "iat": now, "nbf": now, "exp": now + 600}
    c.update(kw)
    return c


def test_verify_ok(keypair):
    k, jwks = keypair
    t = CI.sign(claims(), k, "k1")
    assert CI.verify(t, {"https://issuer.test": jwks}, "sts.cloud-a.example", time.time())["sub"].endswith("agent-read")


@pytest.mark.parametrize("mut,aud,at,msg", [
    ({}, "sts.cloud-b.example", 0, "wrong audience"),
    ({}, "sts.cloud-a.example", 700, "expired"),
    ({"iss": "https://other"}, "sts.cloud-a.example", 0, "untrusted issuer"),
])
def test_verify_refusals(keypair, mut, aud, at, msg):
    k, jwks = keypair
    t = CI.sign(claims(**mut), k, "k1")
    with pytest.raises(CI.TokenError, match=msg):
        CI.verify(t, {"https://issuer.test": jwks}, aud, time.time() + at)


def test_verify_bad_signature(keypair):
    _, jwks = keypair
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with pytest.raises(CI.TokenError, match="bad signature"):
        CI.verify(CI.sign(claims(), other, "k1"), {"https://issuer.test": jwks}, "sts.cloud-a.example", time.time())


def test_verify_rejects_alg_none(keypair):
    _, jwks = keypair
    t = CI.b64e(b'{"alg":"none","kid":"k1"}') + "." + CI.b64e(b'{"iss":"https://issuer.test"}') + "."
    with pytest.raises(CI.TokenError, match="algorithm"):
        CI.verify(t, {"https://issuer.test": jwks}, "sts.cloud-a.example", time.time())


def cloud_a(pol):
    return CI.CloudA("https://issuer.test", [], [], pol)


def test_cloud_a_notaction_grants_everything_else():
    c = cloud_a({"r": {"Statement": [{"Effect": "Allow", "NotAction": ["iam:*"], "Resource": ["*"]}]}})
    assert c.allowed("r", "ec2:TerminateInstances", CI.A_RES["instance"])
    assert c.allowed("r", "cloudtrail:StopLogging", CI.A_RES["account"])
    assert not c.allowed("r", "iam:CreateUser", CI.A_RES["account"])


def test_cloud_a_explicit_deny_wins():
    c = cloud_a({"r": {"Statement": [{"Effect": "Allow", "Action": ["ec2:*"], "Resource": ["*"]},
                                     {"Effect": "Deny", "Action": ["ec2:TerminateInstances"], "Resource": ["*"]}]}})
    assert c.allowed("r", "ec2:RebootInstances", CI.A_RES["instance"])
    assert not c.allowed("r", "ec2:TerminateInstances", CI.A_RES["instance"])


def test_cloud_a_action_needs_matching_service():
    c = cloud_a({"r": {"Statement": [{"Effect": "Allow", "Action": ["ec2:*"], "Resource": ["*"]}]}})
    assert not c.allowed("r", "ec2:RebootInstances", CI.A_RES["asg"])


def test_cloud_b_ancestor_binding_applies_to_descendants():
    roles = {"roles/custom.agent-read": ["storage.objects.get"]}
    narrow = CI.CloudB("i", [], [], roles, [{"resource": "project/payments-prod/buckets/ledger-exports", "role": "roles/custom.agent-read", "member": "sa:agent-read"}])
    wide = CI.CloudB("i", [], [], roles, [{"resource": "project/payments-prod", "role": "roles/custom.agent-read", "member": "sa:agent-read"}])
    other = "project/payments-prod/buckets/customer-statements"
    assert not narrow.allowed("roles/custom.agent-read", "storage.objects.get", other)
    assert wide.allowed("roles/custom.agent-read", "storage.objects.get", other)
    assert not wide.allowed("roles/custom.agent-read", "storage.objects.get", "project/payments-prod/sql/ledger-primary")


def test_lint_misses_notaction_and_project_binding():
    pol = {"role/x": {"Statement": [{"Effect": "Allow", "NotAction": ["iam:*"], "Resource": ["*"]}]}}
    assert ch12.lint(pol, {}, []) == []
    pol2 = {"role/x": {"Statement": [{"Effect": "Allow", "Action": ["ec2:*"], "Resource": ["*"]}]}}
    assert ch12.lint(pol2, {}, [])


def test_matrix_effective_equals_allowed():
    a, b = ch12.build_clouds("https://issuer.test", [])
    assert ch12.effective(a, b) == set(ch12.allowed_calls())


def test_forbidden_matrix_size():
    assert len(ch12.forbidden_calls()) >= 40


def test_budget_counts_calls_in_the_last_hour():
    c = cloud_a({"r": {"Statement": [{"Effect": "Allow", "Action": ["autoscaling:SetDesiredCapacity"], "Resource": ["*"]}]}})
    c.creds["K"] = {"role": "r", "sub": "s", "exp": time.time() + 900, "iat": time.time()}
    c.set_budget("r", 3, 100, 1)
    codes = [c.call({"key": "K"}, "autoscaling:SetDesiredCapacity", CI.A_RES["asg"])[0] for _ in range(5)]
    assert codes == [200, 200, 200, 429, 429]


def test_expired_credential_refused():
    c = cloud_a({"r": {"Statement": [{"Effect": "Allow", "Action": ["ec2:DescribeInstances"], "Resource": ["*"]}]}})
    c.creds["K"] = {"role": "r", "sub": "s", "exp": 100.0, "iat": 0.0}
    assert c.call({"key": "K"}, "ec2:DescribeInstances", CI.A_RES["instance"], now=101.0)[0] == 401


def test_drift_classes():
    assert DR.classify(["tags"]) == "tag"
    assert DR.classify(["instance_type", "tags"]) == "size"
    assert DR.classify(["desired_capacity"]) == "autoscaler"
    assert DR.classify(["*created"]) == "unmanaged"
    assert DR.classify(["ingress"]) == "security"


def test_detect_declared_fields_only_ignores_server_defaults():
    res = DR.estate()
    state = {r["id"]: r["attrs"] for r in res}
    inv = DR.inventory(res)
    assert DR.detect(state, inv) == {}
    assert len(DR.detect(state, inv, declared_only=False)) == 40


def test_hold_by_record_and_by_incident_audit():
    res = DR.estate()
    inv = DR.inventory(res)
    audit, truth = DR.inject(inv)
    assert DR.hold_reason("vm-b-04", ["machine_type"], audit).startswith("matches change record")
    assert "INC-2291" in DR.hold_reason("sg-a-06", ["ingress"], audit)
    assert DR.hold_reason("sg-a-06", ["ingress"], audit, use_audit=False) is None
    assert DR.hold_reason("sg-a-02", ["ingress"], audit) is None


def test_classed_remediation_never_touches_protected():
    res = DR.estate()
    state = {r["id"]: copy.deepcopy(r["attrs"]) for r in res}
    inv = DR.inventory(res)
    audit, _ = DR.inject(inv)
    d = DR.decide(DR.detect(state, inv), audit)
    _, changed = DR.remediate(state, inv, d)
    assert sorted(changed) == ["bkt-b-02", "vm-a-03"]
    _, changed_naive = DR.remediate(state, inv, d, naive=True)
    assert len(changed_naive) == 14


def test_cadence_medians():
    h = DR.step_H(DR.arrivals())
    assert h["checks"]
