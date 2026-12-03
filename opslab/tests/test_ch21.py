"""Chapter 21 unit tests: the register, the classification, the reporting clock, C1, and the trust tools."""
import json
import os

os.environ.setdefault("OPSLAB_SCRATCH21", "/workspace/tmp-sre-book/ch21/test")

from opslab import reg21 as R
from opslab import trust21 as T


def test_register_covers_every_dependency_and_validates(tmp_path):
    d = R.D1(tmp_path)
    assert d["coverage"] == 1.0 and not d["schema_errors"] and d["identical"]
    assert d["old_missing_providers"] == ["P2", "P6"]


def test_classification_recurring_and_thresholds():
    c = R.classify(R.INCIDENTS)
    assert not c["I3"]["major"] and c["I4"]["major"] and c["I4"]["recurring_with"] == ["I3"]
    assert c["I5"]["why"] == "malicious unauthorised access"
    assert not c["I6"]["major"]           # long, but not a critical service
    assert not c["I12"]["major"]          # one threshold only


def test_deadlines_use_elapsed_time_across_the_clock_change():
    x = next(i for i in R.INCIDENTS if i["id"] == "I11")
    d = R.deadlines(x)
    assert d["initial"] == "2026-10-25 09:00 GMT" and d["naive_late_min"] == 60
    assert d["initial_with_relief"] == "2026-10-27 12:00 GMT"   # 26 October 2026 is a bank holiday


def test_regcheck_blocks_unregistered_provider(tmp_path):
    repo = tmp_path / "repo"
    base = R.setup_repo(repo)
    p = repo / "agents" / "triage.json"
    cfg = json.loads(p.read_text()); cfg["rungs"].append({"provider": "P9", "model": "x-1"})
    p.write_text(json.dumps(cfg))
    R.git(repo, "commit", "-q", "-am", "add P9")
    rc, msg = R.run_check(repo, base, R.git(repo, "rev-parse", "HEAD"))
    assert rc == 1 and "P9" in msg


def test_stats_helpers():
    assert abs(T.pois_cdf(2, 3.0) - 0.42319008) < 1e-6
    assert abs(T.binom_cdf(3, 10, 0.5) - 0.171875) < 1e-9
    assert abs(T.spearman([1, 2, 3, 4], [10, 20, 30, 40]) - 1.0) < 1e-12
    assert abs(T.cronbach([[1, 1], [2, 2], [3, 3]]) - 1.0) < 1e-12


def test_war_room_rule():
    w = T.W1()
    assert w["duplicates_after"] == 0 and w["max_urgent_delay_min"] <= 1 and w["max_delay_min"] <= 15
