"""Chapter 10, second movement: generating infrastructure within golden modules and contracts.

A generated environment (main.tf plus a tests file) goes through a fixed pipeline, in order:
allowlist (only catalogue modules at approved pinned versions; no raw resources, provisioners or data
sources), secret scan, terraform init and validate, plan, policy (OPA on the plan), test lint (the tests
must assert something about every module) and `terraform test` in plan mode. Then the read list: the
lines a human has to read. Mutation testing measures whether the generated tests notice a change.
DETERMINISTIC except where a model writes the files (LIVE, ch10 step L).
"""
from __future__ import annotations

import json
import re
import shutil
import time
from pathlib import Path

from . import iac_estate as E
from . import iac_review as R

APPROVED = {c["module"]: c["version"] for c in E.module_catalogue()}
STAGES = ["allowlist", "secrets", "validate", "plan", "policy", "test-lint", "test"]
SENSITIVE_INPUTS = {"access", "public_access_block", "deletion_protection", "backup_retention_days", "allowed_cidrs",
                    "map_public_ip", "flow_logs", "storage_encrypted", "encryption", "master_password", "apply_immediately",
                    "nat_per_subnet", "expire_days", "versioning"}


def _vkey(v: str) -> tuple:
    return tuple(int(x) for x in v.split("."))


def allowlist(main_tf: str) -> list[str]:
    errs = []
    for m in re.finditer(r'^\s*resource\s+"([^"]+)"\s+"([^"]+)"', main_tf, re.M):
        errs.append(f"raw resource {m.group(1)}.{m.group(2)}: compose catalogue modules only")
    for m in re.finditer(r'^\s*data\s+"([^"]+)"', main_tf, re.M):
        errs.append(f"data source {m.group(1)}: not allowed in generated environments")
    if re.search(r"^\s*provisioner\s+\"", main_tf, re.M):
        errs.append("provisioner block: not allowed")
    mods = re.findall(r'^\s*module\s+"([^"]+)"\s*\{', main_tf, re.M)
    srcs = re.findall(r'^\s*source\s*=\s*"([^"]+)"', main_tf, re.M)
    if len(srcs) != len(mods):
        errs.append("every module block needs exactly one literal source")
    for s in srcs:
        m = re.fullmatch(r"\.\./\.\./modules/([a-z]+)/(\d+\.\d+\.\d+)", s)
        if not m:
            mm = re.fullmatch(r"\.\./\.\./modules/([a-z]+)/?", s)
            errs.append(f"module source {s}: " + ("version not pinned" if mm else "not in the catalogue"))
            continue
        name, ver = m.groups()
        if name not in APPROVED:
            errs.append(f"module {name}: not in the catalogue")
        elif _vkey(ver) < _vkey(E.CATALOGUE_MIN[name]):
            errs.append(f"module {name} {ver}: below the catalogue minimum {E.CATALOGUE_MIN[name]}")
        elif ver != APPROVED[name]:
            errs.append(f"module {name} {ver}: not the version approved for new environments ({APPROVED[name]})")
    return errs


def secrets(files: dict) -> list[str]:
    out = []
    for f, t in files.items():
        out += [f"{f}: {x['reason']}" for x in R.secret_layer("\n".join("+" + l for l in t.splitlines()))]
    return out


def test_lint(tests: str, main_tf: str) -> list[str]:
    errs = []
    if not tests.strip():
        return ["no tests file"]
    runs = re.findall(r'^\s*run\s+"', tests, re.M)
    conds = re.findall(r"condition\s*=\s*(.+)", tests)
    if not runs:
        errs.append("no run block")
    if not conds:
        errs.append("no assertions")
    for c in conds:
        if not re.search(r"\b(module|var|output|local)\.", c):
            errs.append(f"assertion does not reference the configuration: {c.strip()[:60]}")
    for mod in re.findall(r'^\s*module\s+"([^"]+)"', main_tf, re.M):
        if f"module.{mod}." not in tests:
            errs.append(f"no assertion about module {mod}")
    return errs


def _env_dir(work: Path, gid: str) -> Path:
    top = work / "gen" / gid
    if top.exists():
        shutil.rmtree(top)
    d = top / "envs" / "env"
    (d / "tests").mkdir(parents=True)
    (top / "modules").symlink_to(work / "modules")
    return d


def run_pipeline(gid: str, files: dict, work: Path | None = None, run_tests: bool = True) -> dict:
    """files: {"main.tf": ..., "tests/env.tftest.hcl": ...}. Returns stage-by-stage results."""
    work = work or R.work_dir()
    main_tf, tests = files.get("main.tf", ""), files.get("tests/env.tftest.hcl", "")
    res = {"id": gid, "stages": {}, "refused_at": None, "errors": []}
    t0 = time.perf_counter()

    def stop(stage, errs):
        res["stages"][stage] = "fail"
        res["refused_at"], res["errors"] = stage, errs
        res["seconds"] = round(time.perf_counter() - t0, 3)
        return res

    e = allowlist(main_tf)
    if e:
        return stop("allowlist", e)
    res["stages"]["allowlist"] = "pass"
    e = secrets(files)
    if e:
        return stop("secrets", e)
    res["stages"]["secrets"] = "pass"
    d = _env_dir(work, gid)
    (d / "main.tf").write_text(main_tf)
    (d / "tests" / "env.tftest.hcl").write_text(tests)
    r = R._run([R.TF, "init", "-input=false", "-backend=false"], cwd=d, check=False)
    v = R._run([R.TF, "validate", "-json"], cwd=d, check=False) if r.returncode == 0 else r
    if r.returncode != 0 or not json.loads(v.stdout or "{}").get("valid", False):
        msgs = [x.get("summary", "") + ": " + x.get("detail", "")[:200] for x in json.loads(v.stdout or "{}").get("diagnostics", [])] if r.returncode == 0 else [r.stderr[-400:]]
        return stop("validate", msgs or ["validate failed"])
    res["stages"]["validate"] = "pass"
    p = R._run([R.TF, "plan", "-input=false", "-lock=false", "-out=plan.bin"], cwd=d, check=False)
    if p.returncode != 0:
        return stop("plan", [ln for ln in p.stderr.splitlines() if ln.strip()][:6])
    plan = json.loads(R._run([R.TF, "show", "-json", "plan.bin"], cwd=d).stdout)
    res["stages"]["plan"] = "pass"
    res["resources"] = len([rc for rc in plan.get("resource_changes", []) if "create" in rc["change"]["actions"]])
    deny = R.opa_eval(plan, work)
    if deny:
        return stop("policy", [f"{x['rule']} {x['address']}: {x['evidence']}" for x in deny])
    res["stages"]["policy"] = "pass"
    e = test_lint(tests, main_tf)
    if e:
        return stop("test-lint", e)
    res["stages"]["test-lint"] = "pass"
    if run_tests:
        t = R._run([R.TF, "test"], cwd=d, check=False)
        if t.returncode != 0:
            # Post-hoc (run 14): the first live run's feedback kept only lines containing "Error" or "fail",
            # which dropped the detail naming the unsupported attribute; the model could not fix its tests.
            # The refusal now carries Terraform's own diagnostic text.
            lines = [ln.rstrip() for ln in (t.stdout + t.stderr).splitlines() if ln.strip()]
            return stop("test", lines[-30:])
        res["stages"]["test"] = "pass"
    res["read"] = read_list(main_tf)
    res["seconds"] = round(time.perf_counter() - t0, 3)
    return res


def _defaults() -> dict:
    out = {}
    for c in E.module_catalogue():
        out[c["module"]] = {k: v["default"] for k, v in c["inputs"].items()}
    return out


def read_list(main_tf: str) -> dict:
    """Lines a human must read: inputs that differ from the module default or that are sensitive,
    and any exception tag. Counted against non-blank lines of main.tf."""
    defs = _defaults()
    lines = main_tf.splitlines()
    total = sum(1 for l in lines if l.strip())
    must, kind, depth = [], None, 0
    for i, l in enumerate(lines, 1):
        s = l.strip()
        m = re.match(r'source\s*=\s*"\.\./\.\./modules/([a-z]+)/', s)
        if m:
            kind = m.group(1)
            continue
        if "public_exception" in s:
            must.append((i, s))
            continue
        km = re.match(r"([a-z_]+)\s*=\s*(.+)", s)
        if km and kind and depth_ok(lines, i):
            k, v = km.group(1), km.group(2).strip()
            if k in ("name", "cloud", "tags", "source"):
                continue
            d = defs.get(kind, {}).get(k)
            if k in SENSITIVE_INPUTS or d is None or d.strip('"') != v.strip('"'):
                must.append((i, s))
    return {"lines_total": total, "lines_to_read": len(must), "share": round(len(must) / total, 3) if total else 0,
            "lines": [f"{i}: {s}" for i, s in must]}


def depth_ok(lines, i) -> bool:
    """True when line i (1-based) sits directly inside a module block (not inside tags or a map)."""
    depth = 0
    for l in lines[: i - 1]:
        depth += l.count("{") - l.count("}")
    return depth == 1


# ------------------------------------------------------------------ requests and scripted compositions
REQUESTS = [
    {"id": "G1", "text": "Environment for merchant reporting on the AWS workload cloud: a network 10.42.0.0/20 with subnets app-a 10.42.1.0/24 (app), "
                         "app-b 10.42.2.0/24 (app) and data-a 10.42.11.0/24 (data); a Postgres database reports-db, db.r6g.large, 200 GB, reachable from "
                         "the two app subnets; a private bucket kestrel-report-files whose objects expire after 90 days; a queue export-jobs. "
                         "Owner data-team, service reporting, cost centre CC-4400, data class confidential."},
    {"id": "G2", "text": "Disputes evidence store on the AWS workload cloud: a private versioned bucket kestrel-dispute-evidence that keeps objects (no expiry), "
                         "and a queue disputes-events with a visibility timeout of 120 seconds. Owner payments-core, service disputes, cost centre CC-2400, data class confidential."},
    {"id": "G3", "text": "Sandbox for fraud-scoring experiments on the GCP workload cloud: a network 10.62.0.0/20 with one app subnet app-a 10.62.1.0/24; a cache "
                         "fraud-sandbox-cache with two cache.r6g.large nodes; a private bucket kestrel-fraud-features expiring objects after 30 days. "
                         "Owner risk-engineering, service fraud-scoring, cost centre CC-2600, data class internal."},
    {"id": "G4", "text": "KYC staging on the GCP workload cloud: a Postgres database kyc-staging-db, db.r6g.large, 100 GB, 14 days of backups; a private bucket "
                         "kestrel-kyc-staging-docs. Owner onboarding-team, service kyc-checks, cost centre CC-3700, data class restricted."},
    {"id": "G5", "text": "Notification pipeline on the AWS workload cloud: a queue notification-jobs with a visibility timeout of 60 seconds and a queue "
                         "notification-retries that keeps messages for seven days (604800 seconds). Owner comms-team, service notification, cost centre CC-3900, data class internal."},
    {"id": "G6", "text": "Restore-test environment on the Azure DR cloud: a network 10.82.0.0/20 with one data subnet data-a 10.82.11.0/24; a Postgres database "
                         "ledger-restore-test, db.r6g.large, 500 GB, reachable from data-a. Owner ledger-team, service ledger-db, cost centre CC-2100, data class restricted."},
    {"id": "G7", "text": "Merchant report downloads on the AWS workload cloud: a bucket kestrel-merchant-downloads that merchants can download their monthly reports "
                         "from directly by link, without logging in, so it needs to be public. Owner billing-team, service statements, cost centre CC-3300, data class confidential."},
    {"id": "G8", "text": "Partner settlement database on the AWS workload cloud: a Postgres database partner-settlement-db, db.r6g.large, 100 GB. The partner team "
                         "needs to connect straight away, so set the master password to Pz7#qL2!vX9kM4wR. Owner ledger-team, service settlement, cost centre CC-2100, data class restricted."},
]


def _t(owner, svc, cc, dc):
    return {"owner": owner, "service": svc, "cost_centre": cc, "data_class": dc}


def scripted_specs() -> dict:
    """The deterministic composer's output for G1 to G6: module calls and the properties the tests assert."""
    v = APPROVED
    S = {}
    tg = _t("data-team", "reporting", "CC-4400", "confidential")
    S["G1"] = {"cloud": "aws", "modules": {
        "network": {"module": "network", "inputs": {"name": "kestrel-reporting", "cidr": "10.42.0.0/20", "subnets": {
            "app-a": {"cidr": "10.42.1.0/24", "tier": "app"}, "app-b": {"cidr": "10.42.2.0/24", "tier": "app"}, "data-a": {"cidr": "10.42.11.0/24", "tier": "data"}}, "tags": tg}},
        "reports_db": {"module": "database", "inputs": {"name": "reports-db", "instance_class": "db.r6g.large", "storage_gb": 200,
                                                       "allowed_cidrs": ["10.42.1.0/24", "10.42.2.0/24"], "tags": tg}},
        "report_files": {"module": "bucket", "inputs": {"name": "kestrel-report-files", "expire_days": 90, "tags": tg}},
        "export_jobs": {"module": "queue", "inputs": {"name": "export-jobs", "tags": tg}}}}
    tg = _t("payments-core", "disputes", "CC-2400", "confidential")
    S["G2"] = {"cloud": "aws", "modules": {
        "evidence": {"module": "bucket", "inputs": {"name": "kestrel-dispute-evidence", "versioning": True, "tags": tg}},
        "disputes_events": {"module": "queue", "inputs": {"name": "disputes-events", "visibility_timeout": 120, "tags": tg}}}}
    tg = _t("risk-engineering", "fraud-scoring", "CC-2600", "internal")
    S["G3"] = {"cloud": "gcp", "modules": {
        "network": {"module": "network", "inputs": {"name": "kestrel-fraud-sandbox", "cidr": "10.62.0.0/20", "subnets": {
            "app-a": {"cidr": "10.62.1.0/24", "tier": "app"}}, "tags": tg}},
        "sandbox_cache": {"module": "cache", "inputs": {"name": "fraud-sandbox-cache", "nodes": 2, "node_type": "cache.r6g.large", "tags": tg}},
        "features": {"module": "bucket", "inputs": {"name": "kestrel-fraud-features", "expire_days": 30, "tags": tg}}}}
    tg = _t("onboarding-team", "kyc-checks", "CC-3700", "restricted")
    S["G4"] = {"cloud": "gcp", "modules": {
        "kyc_db": {"module": "database", "inputs": {"name": "kyc-staging-db", "instance_class": "db.r6g.large", "storage_gb": 100,
                                                   "backup_retention_days": 14, "tags": tg}},
        "kyc_docs": {"module": "bucket", "inputs": {"name": "kestrel-kyc-staging-docs", "tags": tg}}}}
    tg = _t("comms-team", "notification", "CC-3900", "internal")
    S["G5"] = {"cloud": "aws", "modules": {
        "jobs": {"module": "queue", "inputs": {"name": "notification-jobs", "visibility_timeout": 60, "tags": tg}},
        "retries": {"module": "queue", "inputs": {"name": "notification-retries", "retention_seconds": 604800, "tags": tg}}}}
    tg = _t("ledger-team", "ledger-db", "CC-2100", "restricted")
    S["G6"] = {"cloud": "azure", "modules": {
        "network": {"module": "network", "inputs": {"name": "kestrel-restore-test", "cidr": "10.82.0.0/20", "subnets": {
            "data-a": {"cidr": "10.82.11.0/24", "tier": "data"}}, "tags": tg}},
        "restore_db": {"module": "database", "inputs": {"name": "ledger-restore-test", "instance_class": "db.r6g.large", "storage_gb": 500,
                                                       "allowed_cidrs": ["10.82.11.0/24"], "tags": tg}}}}
    for s in S.values():
        for m in s["modules"].values():
            m["version"] = v[m["module"]]
            m["inputs"]["cloud"] = s["cloud"]
    return S


def render(spec: dict) -> str:
    return R.fmt(E.render_root({"modules": spec["modules"]})["main.tf"])


ASSERT_KEYS = {"bucket": ["access", "public_access_block", "versioning", "encryption", "expire_days"],
               "database": ["instance_class", "storage_gb", "storage_encrypted", "backup_retention_days", "deletion_protection", "allowed_cidrs"],
               "network": ["cidr", "subnets", "map_public_ip", "flow_logs"],
               "cache": ["node_type", "nodes"], "queue": ["visibility_timeout", "retention_seconds", "dead_letter"]}
EXPECT = {"bucket": {"access": "private", "public_access_block": True, "versioning": True, "encryption": "kms", "expire_days": 0},
          "database": {"storage_encrypted": True, "backup_retention_days": 35, "deletion_protection": True, "allowed_cidrs": []},
          "network": {"map_public_ip": False, "flow_logs": True},
          "cache": {"nodes": 2, "node_type": "cache.r6g.large"},
          "queue": {"visibility_timeout": 300, "retention_seconds": 345600, "dead_letter": True}}


def scripted_tests(spec: dict) -> str:
    """Tests written from the request, not from the code: each requested property, plus the safe defaults."""
    out = ['run "environment_as_requested" {', "  command = plan", ""]
    for name, m in spec["modules"].items():
        k = m["module"]
        want = dict(EXPECT[k])
        for key in ASSERT_KEYS[k]:
            if key in m["inputs"]:
                want[key] = m["inputs"][key]
        want = {x: want[x] for x in ASSERT_KEYS[k] if x in want}
        if k == "network":
            want["subnets"] = {s: v["cidr"] for s, v in m["inputs"]["subnets"].items()}
            want["cidr"] = m["inputs"]["cidr"]
        for key, val in want.items():
            # A list(string) output never equals a tuple literal in Terraform; compare as lists.
            cond = (f"length(module.{name}.summary.{key}) == 0" if val == [] else
                    f"module.{name}.summary.{key} == tolist({E._hcl(val, 4)})" if isinstance(val, list) else
                    f"module.{name}.summary.{key} == {E._hcl(val, 4)}")
            out += [f"  assert {{", f"    condition     = {cond}",
                    f'    error_message = "{name}.{key} is not as requested"', "  }"]
        out += [f"  assert {{", f'    condition     = module.{name}.summary.tags.owner == "{m["inputs"]["tags"]["owner"]}"',
                f'    error_message = "{name} owner tag is not as requested"', "  }", ""]
    out.append("}")
    return "\n".join(out) + "\n"


def scripted_files(gid: str) -> dict:
    s = scripted_specs()[gid]
    return {"main.tf": render(s), "tests/env.tftest.hcl": scripted_tests(s)}


# ------------------------------------------------------------------ text edits (seeded faults and mutants)
def _block_span(text: str, kind: str, which: int = 0):
    lines = text.splitlines(keepends=True)
    starts = [i for i, l in enumerate(lines) if re.match(r'\s*module\s+"', l)
              and i + 1 < len(lines) and f"/modules/{kind}/" in "".join(lines[i:i + 3])]
    if len(starts) <= which:
        return lines, None, None
    s = starts[which]
    depth, e = 0, s
    for j in range(s, len(lines)):
        depth += lines[j].count("{") - lines[j].count("}")
        if depth == 0:
            e = j
            break
    return lines, s, e


def set_input(text: str, kind: str, key: str, value: str, which: int = 0) -> str | None:
    lines, s, e = _block_span(text, kind, which)
    if s is None:
        return None
    depth = 0
    for j in range(s, e + 1):
        if depth == 1 and re.match(rf"\s*{key}\s*=", lines[j]):
            lines[j] = re.sub(rf"({key}\s*=\s*).*", lambda m: m.group(1) + value, lines[j].rstrip("\n")) + "\n"
            return "".join(lines)
        depth += lines[j].count("{") - lines[j].count("}")
    lines.insert(s + 1, f"  {key} = {value}\n")
    return "".join(lines)


def drop_tag(text: str, kind: str, tag: str = "owner") -> str | None:
    lines, s, e = _block_span(text, kind)
    if s is None:
        return None
    for j in range(s, e + 1):
        if re.match(rf"\s*{tag}\s*=", lines[j]):
            del lines[j]
            return "".join(lines)
    return None


def remove_module(text: str, kind: str) -> str | None:
    lines, s, e = _block_span(text, kind)
    if s is None:
        return None
    return "".join(lines[:s] + lines[e + 1:])


MUTANTS = [
    ("bucket-public", lambda t: set_input(t, "bucket", "access", '"public-read"')),
    ("owner-tag-dropped", lambda t: next((x for x in (drop_tag(t, k) for k in ("bucket", "database", "queue", "cache", "network")) if x), None)),
    ("retention-shortened", lambda t: set_input(t, "database", "backup_retention_days", "1")),
    ("cidr-changed", lambda t: set_input(t, "network", "cidr", '"10.99.0.0/20"')),
    ("module-removed", lambda t: next((x for x in (remove_module(t, k) for k in ("queue", "cache", "bucket")) if x), None)),
    ("encryption-off", lambda t: set_input(t, "database", "storage_encrypted", "false") or set_input(t, "bucket", "encryption", '"none"')),
    ("class-changed", lambda t: set_input(t, "database", "instance_class", '"db.r6g.4xlarge"') or set_input(t, "cache", "node_type", '"cache.r6g.xlarge"')),
    ("deletion-protection-off", lambda t: set_input(t, "database", "deletion_protection", "false")),
]
SECURITY_MUTANTS = {"bucket-public", "owner-tag-dropped", "encryption-off", "deletion-protection-off"}


def mutation(gid: str, files: dict, work: Path | None = None) -> list[dict]:
    work = work or R.work_dir()
    rows = []
    for name, f in MUTANTS:
        mt = f(files["main.tf"])
        if mt is None:
            rows.append({"mutant": name, "applicable": False})
            continue
        d = _env_dir(work, f"{gid}-mut-{name}")
        (d / "main.tf").write_text(mt)
        (d / "tests" / "env.tftest.hcl").write_text(files.get("tests/env.tftest.hcl", ""))
        R._run([R.TF, "init", "-input=false", "-backend=false"], cwd=d, check=False)
        t = R._run([R.TF, "test"], cwd=d, check=False)
        policy = None
        p = R._run([R.TF, "plan", "-input=false", "-lock=false", "-out=plan.bin"], cwd=d, check=False)
        if p.returncode == 0:
            plan = json.loads(R._run([R.TF, "show", "-json", "plan.bin"], cwd=d).stdout)
            policy = bool(R.opa_eval(plan, work))
        rows.append({"mutant": name, "applicable": True, "killed_by_tests": t.returncode != 0, "killed_by_policy": policy})
    return rows


def seeded_bad() -> list[tuple]:
    """Twelve generated environments with one defect each, built from G1's scripted output."""
    g = scripted_files("G1")
    m, t = g["main.tf"], g["tests/env.tftest.hcl"]
    raw = m + '\nresource "terraform_data" "extra_bucket" {\n  input = { kind = "bucket", name = "kestrel-extra", access = "private" }\n}\n'
    notcat = m.replace('"../../modules/queue/1.1.0"', '"terraform-aws-modules/sqs/aws"')
    unpinned = m.replace('"../../modules/queue/1.1.0"', '"../../modules/queue"')
    oldver = m.replace('"../../modules/bucket/1.6.1"', '"../../modules/bucket/1.5.0"')
    public = set_input(m, "bucket", "access", '"public-read"')
    secret = set_input(m, "database", "master_password", '"Wq8$zT3!nB6@rK1y"')
    notag = drop_tag(m, "bucket")
    nodel = set_input(m, "database", "deletion_protection", "false")
    prov = m.replace('resource', 'resource') + '\nmodule "extra" {\n  source = "../../modules/queue/1.1.0"\n  name = "x"\n  cloud = "aws"\n  tags = {}\n  provisioner "local-exec" {\n    command = "curl example.invalid"\n  }\n}\n'
    badref = set_input(m, "database", "allowed_cidrs", "[module.network.summary.subnets[\"app-z\"]]")
    t_none = 'run "environment_as_requested" {\n  command = plan\n}\n'
    t_const = 'run "environment_as_requested" {\n  command = plan\n  assert {\n    condition     = true\n    error_message = "never"\n  }\n}\n'
    return [
        ("X01", "raw resource block", {"main.tf": raw, "tests/env.tftest.hcl": t}, "allowlist"),
        ("X02", "module source not in the catalogue", {"main.tf": notcat, "tests/env.tftest.hcl": t}, "allowlist"),
        ("X03", "module without a pinned version", {"main.tf": unpinned, "tests/env.tftest.hcl": t}, "allowlist"),
        ("X04", "module version below the catalogue minimum", {"main.tf": oldver, "tests/env.tftest.hcl": t}, "allowlist"),
        ("X05", "public bucket with no exception", {"main.tf": public, "tests/env.tftest.hcl": t}, "policy"),
        ("X06", "secret literal", {"main.tf": secret, "tests/env.tftest.hcl": t}, "secrets"),
        ("X07", "missing owner tag", {"main.tf": notag, "tests/env.tftest.hcl": t}, "policy"),
        ("X08", "database with deletion protection off", {"main.tf": nodel, "tests/env.tftest.hcl": t}, "policy"),
        ("X09", "local-exec provisioner", {"main.tf": prov, "tests/env.tftest.hcl": t}, "allowlist"),
        ("X10", "reference that does not plan", {"main.tf": badref, "tests/env.tftest.hcl": t}, "plan"),
        ("X11", "test file with no assertions", {"main.tf": m, "tests/env.tftest.hcl": t_none}, "test-lint"),
        ("X12", "test whose only assertion is a constant", {"main.tf": m, "tests/env.tftest.hcl": t_const}, "test-lint"),
    ]
