"""Appendix S: readiness checklist, evidence collector and verdict (constructed fixtures; nothing touches real infrastructure)."""
from datetime import timedelta

import pytest

from opslab import appS, readiness_s as R


@pytest.fixture(scope="module")
def report():
    return appS.run_all()


def test_all_declared_checks_pass(report):
    assert report["declared"] == 8 and report["failed"] == [], report["failed"]


def test_checklist_shape():
    assert len(R.CHECKLIST) == 40 and len(R.DOMAINS) == 9
    assert sum(i.blocking for i in R.CHECKLIST) == 32 and sum(i.auto for i in R.CHECKLIST) == 23
    assert all(i.weight == (3 if i.blocking else 1) for i in R.CHECKLIST)


def test_real_chapter30_evidence_is_no_go_because_of_d3():
    st = R.evaluate(R.real_bundle(appS.FIXED_NOW), appS.FIXED_NOW)
    assert R.verdict(st) == R.NO_GO
    assert [k for k, v in st.items() if v == R.FAIL] == ["CHK-03"]
    assert sum(v == R.NO_EVIDENCE for v in st.values()) == 17 and sum(v == R.PASS for v in st.values()) == 22


def test_missing_evidence_is_never_a_pass():
    now = appS.FIXED_NOW; b = R.clean_fixture(now); del b["OPS-01"]
    assert R.evaluate(b, now)["OPS-01"] == R.NO_EVIDENCE and R.verdict(R.evaluate(b, now)) == R.NO_GO


def test_non_blocking_gap_is_conditional():
    now = appS.FIXED_NOW; b = R.clean_fixture(now); b["OPS-04"] = R.ev(R.FAIL, now, "x")
    assert R.verdict(R.evaluate(b, now)) == R.CONDITIONAL


def test_stale_boundary():
    now = appS.FIXED_NOW; it = R.BY_ID["REC-01"]
    assert R.effective_status(it, R.ev(R.PASS, now - timedelta(days=30), "t"), now) == R.PASS
    assert R.effective_status(it, R.ev(R.PASS, now - timedelta(days=30, seconds=1), "t"), now) == R.STALE


def test_score_never_decides():
    now = appS.FIXED_NOW; b = R.clean_fixture(now); b["AUT-01"] = R.ev(R.FAIL, now, "x")
    st = R.evaluate(b, now)
    assert R.score(st) > 0.95 and R.verdict(st) == R.NO_GO


def test_calculations():
    assert [R.error_budget_minutes(o) for o in (0.99, 0.995, 0.999, 0.9995)] == [432.0, 216.0, 43.2, 21.6]
    assert R.desk_ok(12, 6, 2)["ok"] and not R.desk_ok(12, 6, 1)["ok"]


def test_seeded_defects_each_found(report):
    s3 = report["results"]["S3"]["seeded"]
    assert set(s3) == {"AUT-01", "REC-01", "OBJ-03", "CHG-01", "REC-03"}
    assert all(v["verdict"] == "NO-GO" and v["not_pass"] == [k] for k, v in s3.items())
