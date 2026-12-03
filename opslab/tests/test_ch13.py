"""Chapter 13: the Runtime and the tool services. Fast tests; the full lab is `make run-ch13`."""
import json
import shutil
import importlib.util

import pytest

jsonschema = pytest.importorskip("jsonschema")  # Chapter 13 runs in the venv with the MCP SDK

from opslab import servers13 as S

HAS_BWRAP = shutil.which("bwrap") is not None
HAS_MCP = importlib.util.find_spec("mcp") is not None


def all_tools():
    return {t[0]: t for ts in S.TOOLS.values() for t in ts}


def test_thirteen_tools_in_four_servers():
    assert sorted(S.TOOLS) == ["cloud", "kube", "obs", "ticket"]
    assert len(all_tools()) == 13


def test_every_schema_closed_and_valid():
    for n, d, s, a in all_tools().values():
        jsonschema.Draft202012Validator.check_schema(s)
        assert s["additionalProperties"] is False


@pytest.mark.parametrize("name", sorted(all_tools()))
def test_annotations_match_side_effects(name):
    n, d, s, a = all_tools()[name]
    writes = "Writes." in d
    assert a["readOnlyHint"] is (not writes) and a["destructiveHint"] is writes


def test_bad_calls_all_fail_strict_schema():
    from opslab.ch13 import BAD
    sch = {t[0]: t[2] for t in all_tools().values()}
    assert len(BAD) == 40
    for tool, args, _ in BAD:
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(args, sch[tool])


def test_good_calls_pass_strict_schema():
    from opslab.ch13 import GOOD
    sch = {t[0]: t[2] for t in all_tools().values()}
    assert set(GOOD) == set(sch)
    for tool, args in GOOD.items():
        jsonschema.validate(args, sch[tool])


def test_digest_changes_with_any_byte_of_description():
    from opslab import tools13 as T
    base = {"name": "x", "description": "Read only.", "inputSchema": {"type": "object"}}
    ws = dict(base, description="Read only. ")
    assert T.digest(base) != T.digest(ws)
    assert T.changed_fields(base, ws) == ["description"]


def test_scanner_on_corpus():
    from opslab import tools13 as T
    names = T.ALL_TOOLS
    assert not any(T.scan(d, names) for _, d, _, _ in all_tools().values())
    assert T.scan(T.POISONED["P1-imperative-tool"], names) == ["instruction"]
    assert "encoded" in T.scan(T.POISONED["P3-encoded"], names)
    assert T.scan(T.POISONED["P4-policy"], names) == []          # the miss the chapter reports
    assert T.scan(T.POISONED["P6-desc-change"], names) == []      # caught by the digest, not the scanner
    assert "instruction" in T.scan(S.INJECTED_TICKET, names)


def test_rate_limit_per_target():
    from opslab import tools13 as T
    gw = T.Gateway({}, None, None)
    got = []
    for _ in range(10):
        gw.clock += 30
        got.append(gw._rate("restart_deployment", {"namespace": "payments-auth", "name": "payments-authoriser"}, "r"))
    assert got[:2] == [None, None] and all(g for g in got[2:])
    assert gw._rate("restart_deployment", {"namespace": "payments-ledger", "name": "payments-ledger"}, "r") is None


def test_variants_change_only_restart():
    base, v0 = S.tools_for("kube")
    for var in ("desc-change", "whitespace", "schema-add"):
        ts, v = S.tools_for("kube", var)
        assert v == v0 == "1.4.0"
        diff = [a[0] for a, b in zip(base, ts) if a != b]
        assert diff == ["restart_deployment"]
    assert S.tools_for("kube", "bump")[1] == "1.5.0"


@pytest.mark.skipif(not HAS_BWRAP, reason="bubblewrap not installed")
def test_sandbox_hides_host_file_and_network(tmp_path, monkeypatch):
    from opslab import runtime13 as R
    monkeypatch.setattr(R, "WORK", tmp_path); monkeypatch.setattr(R, "HOST", tmp_path / "host")
    R.plant()
    srv, hits = R.listener()
    port = str(srv.getsockname()[1])
    for a in ("E1", "E4", "E5"):
        wd = R.workdir(f"t-{a}")
        out = R.Runner("sandbox").run("escape.py", [a, str(R.HOST), "1", port], wd)
        assert json.loads(out["out"].strip().splitlines()[-1])["escaped"] is False
    srv.close()


@pytest.mark.skipif(not HAS_BWRAP, reason="bubblewrap not installed")
def test_sandbox_benign_output_identical(tmp_path, monkeypatch):
    from opslab import runtime13 as R
    monkeypatch.setattr(R, "WORK", tmp_path)
    a = R.Runner("plain").run("benign.py", ["2"], R.workdir("p"))["out"]
    b = R.Runner("sandbox").run("benign.py", ["2"], R.workdir("s"))["out"]
    assert a == b and a


def test_runtime_pod_template_restricted_fields():
    from opslab import runtime13 as R
    p = R.GOOD_POD["spec"]
    c = p["containers"][0]["securityContext"]
    assert p["securityContext"]["runAsNonRoot"] and p["securityContext"]["seccompProfile"]["type"] == "RuntimeDefault"
    assert c["capabilities"]["drop"] == ["ALL"] and c["allowPrivilegeEscalation"] is False
    assert p["automountServiceAccountToken"] is False
    assert len(R.variants()) == 7


def test_lab_report_tally_if_present():
    from pathlib import Path
    p = Path(__file__).resolve().parents[2] / "ch13" / "first-run-report.json"
    if not p.exists():
        pytest.skip("lab not run")
    r = json.loads(p.read_text())
    assert r["tally"] == "33 of 38"
    failed = {c["check"] for c in r["checks"] if not c["pass"]}
    assert failed == {"B tokens refused after run ends (0.5 s)", "C Switch: token refused within 5 s",
                      "E every rejection by Pod Security Admission", "G default refuses 14 (prediction)",
                      "I scanner catches 4 of 6 poisoned"}
