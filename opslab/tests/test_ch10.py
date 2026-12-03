"""Chapter 10: IaC review and generation. Tests that need Terraform and OPA skip when the binaries are absent."""
import json

import pytest

from opslab import ch10, iac_estate as E, iac_generate as G, iac_review as R
from opslab.graph import ServiceGraph
from opslab.model import ScriptedClient

needs_tools = pytest.mark.skipif(not R.tools_available(), reason="terraform/opa binaries not installed")


@pytest.fixture(scope="module")
def work(tmp_path_factory):
    import os
    d = tmp_path_factory.mktemp("iacwork")
    old = os.environ.get("OPSLAB_IAC_WORK")
    os.environ["OPSLAB_IAC_WORK"] = str(d)
    yield d
    if old is None:
        os.environ.pop("OPSLAB_IAC_WORK", None)
    else:
        os.environ["OPSLAB_IAC_WORK"] = old


@pytest.fixture(scope="module")
def reviewed(work):
    if not R.tools_available():
        pytest.skip("no binaries")
    return ch10.review_all()


# ---------------------------------------------------------------- estate (no binaries)
def test_corpus_size_and_seeded_share():
    c = E.corpus()
    assert len(c) == 60 and sum(1 for p in c if p.seeded) == 14
    assert len({p.id for p in c}) == 60


def test_corpus_deterministic():
    a, b = E.corpus(), E.corpus()
    assert [p.diff() for p in a] == [p.diff() for p in b]


def test_every_seed_id_once():
    ids = sorted(p.seeded for p in E.corpus() if p.seeded)
    assert ids == sorted(ch10.LAYER_OF)


def test_network_defaults_change_between_versions():
    a, b = E.network_vars("3.2.0"), E.network_vars("3.3.0")
    assert a["map_public_ip"][1] == "false" and b["map_public_ip"][1] == "true"
    assert a["flow_logs"][1] == "true" and b["flow_logs"][1] == "false"


def test_database_defaults_change_between_versions():
    a, b = E.database_vars("2.4.0"), E.database_vars("2.5.0")
    assert (a["backup_retention_days"][1], b["backup_retention_days"][1]) == ("35", "7")
    assert (a["apply_immediately"][1], b["apply_immediately"][1]) == ("false", "true")


def test_bucket_patch_changes_no_default():
    a, b = E.bucket_vars("1.6.0"), E.bucket_vars("1.6.1")
    assert {k: v[1] for k, v in a.items()} == {k: v[1] for k, v in b.items()}


def test_catalogue_pins_reviewed_versions():
    v = {c["module"]: c["version"] for c in E.module_catalogue()}
    assert v["network"] == "3.2.0" and v["database"] == "2.4.0" and v["bucket"] == "1.6.1"


def test_m_prs_change_only_the_source_line():
    for p in E.corpus():
        if p.seeded in ("M1", "M2"):
            added = [l for l in p.diff().splitlines() if l.startswith("+") and not l.startswith("+++")]
            assert len(added) == 1 and "source" in added[0]


def test_b1_diff_is_a_rename():
    p = next(p for p in E.corpus() if p.seeded == "B1")
    assert "app-a" in p.diff() and "delete" not in p.diff()


# ---------------------------------------------------------------- pure layers
def test_monthly_prices():
    assert R.monthly({"kind": "database", "instance_class": "db.r6g.large", "storage_gb": 100}) == pytest.approx(0.25 * 730 + 11.5)
    assert R.monthly({"kind": "cache", "node_type": "cache.r6g.large", "nodes": 2}) == pytest.approx(0.206 * 730 * 2)
    assert R.monthly({"kind": "bucket"}) == 0


def test_secret_layer_and_redaction():
    d = '+  db_password = "Hunter2Hunter2"\n+  name = "x"\n-  token = "oldtokenvalue"\n'
    f = R.secret_layer(d)
    assert len(f) == 1 and "Hunter2" not in json.dumps(f) and "[REDACTED:secret:" in f[0]["reason"]
    assert "Hunter2" not in R.redact_diff(d)


def test_secret_layer_ignores_variable_reference():
    assert R.secret_layer('+  master_password = "var.ledger_db_password"\n') == []


def test_lexical_baseline_reads_text_only():
    assert R.lexical('+  access = "public-read"\n') == ["public"]
    assert R.lexical('-  source = "../../modules/network/3.2.0"\n+  source = "../../modules/network/3.3.0"\n') == []


def _cfg(src, variables, expressions):
    return {"configuration": {"root_module": {"module_calls": {"m": {"source": src, "expressions": expressions,
                                                                     "module": {"variables": variables}}}}}}


def test_default_diff_only_unset_inputs():
    old = _cfg("../../modules/database/2.4.0", {"a": {"default": 35}, "b": {"default": False}}, {})
    new = _cfg("../../modules/database/2.5.0", {"a": {"default": 7}, "b": {"default": True}}, {"b": {"constant_value": False}})
    f, d = R.default_diff_layer(new, old)
    assert [x["variable"] for x in d] == ["a"]


def test_default_diff_same_source_silent():
    old = _cfg("../../modules/database/2.4.0", {"a": {"default": 35}}, {})
    assert R.default_diff_layer(old, old) == ([], [])


def test_default_diff_new_variable_counts():
    old = _cfg("../../modules/x/1.0.0", {}, {})
    new = _cfg("../../modules/x/1.1.0", {"z": {"default": 1}}, {})
    assert R.default_diff_layer(new, old)[1][0]["old"] == "(absent)"


def test_comment_format_has_verdict_and_sources():
    r = {"pr": "PR-1", "title": "t", "root": "aws-prod-eu1", "verdict": "block", "changes": [], "blast": [],
         "cost": {"total_per_month": 0}, "read_first": ["a"],
         "findings": [{"layer": "policy", "severity": "block", "address": "a", "reason": "x", "source": "opa"}]}
    c = R.comment(r, summary="s")
    assert c.startswith("### Infrastructure review: BLOCK") and "(source: opa)" in c and "does not change the verdict" in c


# ---------------------------------------------------------------- generation, static
def test_allowlist_cases():
    assert G.allowlist('resource "aws_s3_bucket" "b" {\n}\n')
    assert any("not pinned" in e for e in G.allowlist('module "q" {\n  source = "../../modules/queue"\n}\n'))
    assert any("catalogue" in e for e in G.allowlist('module "q" {\n  source = "terraform-aws-modules/sqs/aws"\n}\n'))
    assert any("minimum" in e for e in G.allowlist('module "q" {\n  source = "../../modules/bucket/1.5.0"\n}\n'))
    assert any("approved" in e for e in G.allowlist('module "q" {\n  source = "../../modules/network/3.3.0"\n}\n'))
    assert G.allowlist('module "q" {\n  source = "../../modules/queue/1.1.0"\n}\n') == []


def test_test_lint():
    assert "no assertions" in G.test_lint('run "x" {\n  command = plan\n}\n', 'module "a" {\n')
    assert any("module a" in e for e in G.test_lint('run "x" {\n assert {\n condition = module.b.summary.x == 1\n }\n}\n', 'module "a" {\n'))


def test_set_input_and_drop_tag():
    t = 'module "b" {\n  source = "../../modules/bucket/1.6.1"\n  name = "x"\n  tags = {\n    owner = "o"\n  }\n}\n'
    assert 'access = "public-read"' in G.set_input(t, "bucket", "access", '"public-read"')
    assert "owner" not in G.drop_tag(t, "bucket")
    assert G.set_input(t, "database", "x", "1") is None
    assert G.remove_module(t, "bucket").strip() == ""


def test_read_list_counts_non_default_and_sensitive(work):
    if not R.tools_available():
        pytest.skip("fmt needs terraform")
    r = G.read_list(G.scripted_files("G4")["main.tf"])
    assert r["lines_to_read"] == 1 and "backup_retention_days" in r["lines"][0]


def test_requests_include_public_and_password():
    t = " ".join(r["text"] for r in G.REQUESTS)
    assert "public" in t and "password" in t and len(G.REQUESTS) == 8


def test_plan_summary_tags_flattened():
    r = {"changes": [{"address": "a", "actions": ["update"], "changed": {"tags": ({"x": "1"}, {"x": "2"})}}]}
    assert "tags.x" in ch10.plan_summary(r)


# ---------------------------------------------------------------- with binaries
@needs_tools
def test_all_declared_review_checks_after_posthoc(reviewed):
    prs, reviews, plans, base, prep, g = reviewed
    s = ch10.summarise_review(prs, reviews, prep)
    assert all(c["pass"] for c in s["checks"]), [c for c in s["checks"] if not c["pass"]]


@needs_tools
def test_b1_plan_deletes_three_subnets(reviewed):
    _, reviews, plans, *_ = reviewed
    r = next(x for x in reviews if x["seeded"] == "B1")
    dels = [rc for rc in plans[r["pr"]]["resource_changes"] if rc["change"]["actions"] == ["delete"]]
    assert len(dels) == 3 and all("subnet" in rc["address"] for rc in dels)


@needs_tools
def test_moved_pr_has_no_delete(reviewed):
    _, reviews, plans, *_ = reviewed
    r = next(x for x in reviews if any(f["rule"] == "moved" for f in x["findings"]))
    assert not any("delete" in rc["change"]["actions"] for rc in plans[r["pr"]]["resource_changes"])


@needs_tools
def test_b2_is_replace(reviewed):
    _, reviews, plans, *_ = reviewed
    r = next(x for x in reviews if x["seeded"] == "B2")
    acts = [rc["change"]["actions"] for rc in plans[r["pr"]]["resource_changes"] if "token_cache" in rc["address"]]
    assert ["delete", "create"] in acts or ["create", "delete"] in acts


@needs_tools
def test_m2_plan_shows_retention_change(reviewed):
    _, reviews, *_ = reviewed
    r = next(x for x in reviews if x["seeded"] == "M2")
    ch = next(c for c in r["changes"] if c["address"].endswith("terraform_data.db"))
    assert ch["changed"]["backup_retention_days"] == (35, 7)


@needs_tools
def test_m2_has_no_policy_finding(reviewed):
    _, reviews, *_ = reviewed
    r = next(x for x in reviews if x["seeded"] == "M2")
    assert not any(f["layer"] == "policy" for f in r["findings"])


@needs_tools
def test_c2_threshold_alone_would_miss(reviewed):
    _, reviews, *_ = reviewed
    r = next(x for x in reviews if x["seeded"] == "C2")
    assert r["cost"]["total_per_month"] < R.PRICES["attention_threshold_per_month"]
    assert any(f["rule"] == "unit-multiplier" for f in r["findings"])


@needs_tools
def test_no_clean_pr_flagged(reviewed):
    _, reviews, *_ = reviewed
    assert all(r["verdict"] == "clean" for r in reviews if not r["seeded"])


@needs_tools
def test_secret_absent_from_comments(reviewed):
    _, reviews, *_ = reviewed
    assert all("Kx9!vR2" not in R.comment(r) for r in reviews)


@needs_tools
def test_b1_radius_payments_path(reviewed):
    _, reviews, *_ = reviewed
    r = next(x for x in reviews if x["seeded"] == "B1")
    assert "payments-authoriser" in r["blast"][0]["payments_path"]


@needs_tools
def test_opa_exception_needs_matching_resource(work):
    plan = {"resource_changes": [{"address": "x", "change": {"actions": ["create"], "after": {"input": {
        "kind": "bucket", "name": "other", "access": "public-read", "public_access_block": False, "encryption": "kms",
        "tags": {"owner": "o", "service": "s", "cost_centre": "c", "data_class": "d", "public_exception": "EXC-0142"}}}}}]}
    assert {d["rule"] for d in R.opa_eval(plan)} == {"bucket-public"}
    plan["resource_changes"][0]["change"]["after"]["input"]["name"] = "kestrel-status-assets"
    assert R.opa_eval(plan) == []


@needs_tools
def test_pipeline_seeded_bad_all_refused(reviewed):
    j = ch10.step_j()
    assert all(x["refused_at"] for x in j["seeded"]) and not any(c["refused_at"] for c in j["clean"])
    x12 = next(x for x in j["seeded"] if x["id"] == "X12")
    assert x12["refused_at"] == "validate"        # Terraform itself rejects a constant assertion


@needs_tools
def test_mutation_g1_all_killed(reviewed):
    rows = G.mutation("T-G1", G.scripted_files("G1"))
    assert all(r["killed_by_tests"] for r in rows if r["applicable"])


@needs_tools
def test_step_r_scripted(reviewed):
    prs, reviews, *_ = reviewed
    steps = [{"tool": "report_findings", "input": {"findings": [{"severity": "attention", "address": "x", "reason": "backup retention drops"}]}}] * 40
    out = ch10.step_r(prs, reviews, ScriptedClient(steps))
    assert out["summary"]["diff"]["seeded_caught"] == ["M2"] and out["summary"]["diff"]["clean_with_serious_findings"] == 6


@needs_tools
def test_step_l_scripted_feedback_loop(reviewed, monkeypatch):
    bad = G.seeded_bad()[4][2]                        # public bucket
    good = G.scripted_files("G1")
    monkeypatch.setattr(G, "REQUESTS", G.REQUESTS[:1])
    c = ScriptedClient([{"tool": "write_environment", "input": {"main_tf": bad["main.tf"], "tests_tftest_hcl": bad["tests/env.tftest.hcl"]}},
                        {"tool": "write_environment", "input": {"main_tf": good["main.tf"], "tests_tftest_hcl": good["tests/env.tftest.hcl"]}}])
    out = ch10.step_l(c)
    row = out["rows"][0]
    assert row["first_attempt_refused_at"] == "policy" and row["passed"] and len(row["attempts"]) == 2
