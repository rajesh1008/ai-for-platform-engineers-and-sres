"""Chapter 10, first movement: the IaC Review Agent's deterministic layers.

For each pull request: a real `terraform plan` and `terraform show -json`, then policy (OPA on the
plan), cost delta (dated placeholder prices), blast radius (the Service Graph), drift (inventory
against state), module default diff, change history, secrets. The verdict is computed here, from
findings with sources; a model may write a summary and observations but never sets the verdict.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import yaml

from . import iac_estate as E

HERE = Path(__file__).resolve().parents[2]            # 04-code/opslab
TF = os.environ.get("OPSLAB_TERRAFORM", "/workspace/tmp-sre-book/bin/terraform")
OPA = os.environ.get("OPSLAB_OPA", "/workspace/tmp-sre-book/bin/opa")
WORK = Path(os.environ.get("OPSLAB_IAC_WORK", "/workspace/tmp-sre-book/ch10-work"))


def work_dir() -> Path:
    """Scratch directory for plans; read at call time so tests can point it elsewhere."""
    return Path(os.environ.get("OPSLAB_IAC_WORK", str(WORK)))
POLICY = HERE / "iac" / "policy"
PRICES = yaml.safe_load((HERE / "config" / "iac-prices.yaml").read_text())
SEVERITY = {"block": 3, "attention": 2, "info": 1}
STATEFUL = {"database", "database_replica", "cache", "queue", "bucket", "subnet", "network"}


def tools_available() -> bool:
    return Path(TF).exists() and Path(OPA).exists()


def _run(args, cwd=None, inp=None, check=True):
    env = {**os.environ, "TF_IN_AUTOMATION": "1", "CHECKPOINT_DISABLE": "1", "TF_CLI_ARGS": "-no-color"}
    r = subprocess.run(args, cwd=cwd, input=inp, capture_output=True, text=True, env=env)
    if check and r.returncode != 0:
        raise RuntimeError(f"{' '.join(map(str, args[:3]))} failed: {r.stderr[-800:]}")
    return r


def fmt(text: str) -> str:
    r = _run([TF, "fmt", "-"], inp=text, check=False)
    return r.stdout if r.returncode == 0 else text


def write_modules(root: Path) -> None:
    for name, m in E.MODULES.items():
        for v in m["versions"]:
            d = root / "modules" / name / v
            d.mkdir(parents=True, exist_ok=True)
            for f, t in E.module_files(name, v).items():
                (d / f).write_text(fmt(t))


def write_root(d: Path, files: dict) -> None:
    d.mkdir(parents=True, exist_ok=True)
    for f in ("main.tf", "terraform.tfvars"):
        p = d / f
        if f in files:
            p.write_text(fmt(files[f]))
        elif p.exists():
            p.unlink()


def plan_json(d: Path) -> dict:
    _run([TF, "init", "-input=false", "-backend=false"], cwd=d)
    _run([TF, "plan", "-input=false", "-lock=false", "-out=plan.bin"], cwd=d)
    return json.loads(_run([TF, "show", "-json", "plan.bin"], cwd=d).stdout)


def prepare(work: Path | None = None) -> dict:
    """Modules, baseline roots applied to local state, and each root's baseline plan JSON."""
    work = work or work_dir()
    if work.exists():
        shutil.rmtree(work)
    write_modules(work)
    base = E.baseline_roots()
    out = {}
    for name, spec in base.items():
        d = work / "envs" / name
        write_root(d, E.render_root(spec))
        _run([TF, "init", "-input=false", "-backend=false"], cwd=d)
        _run([TF, "apply", "-input=false", "-lock=false", "-auto-approve"], cwd=d)
        out[name] = {"plan": plan_json(d), "state": json.loads(_run([TF, "show", "-json"], cwd=d).stdout)}
    return out


def plan_pr(pr: E.PR, work: Path | None = None) -> dict:
    work = work or work_dir()
    src = work / "envs" / pr.root
    dst = work / "prs" / pr.id / "envs" / pr.root
    if dst.parent.parent.exists():
        shutil.rmtree(dst.parent.parent)
    dst.parent.mkdir(parents=True)
    (work / "prs" / pr.id / "modules").symlink_to(work / "modules")
    shutil.copytree(src, dst, symlinks=True)
    write_root(dst, pr.files_after)
    t0 = time.perf_counter()
    pj = plan_json(dst)
    return {"plan": pj, "seconds": round(time.perf_counter() - t0, 3)}


# ------------------------------------------------------------------ layers
def opa_eval(plan: dict, work: Path | None = None, query: str = "data.kestrel.iac.deny") -> list[dict]:
    work = work or work_dir()
    p = work / "opa-input.json"
    p.write_text(json.dumps(plan))
    r = _run([OPA, "eval", "--v1-compatible", "-f", "json", "-d", str(POLICY / "kestrel.rego"),
              "-d", str(POLICY / "exceptions.json"), "-i", str(p), query])
    res = json.loads(r.stdout)["result"]
    vals = res[0]["expressions"][0]["value"] if res else []
    return sorted(vals, key=lambda x: (x["rule"], x["address"]))


def policy_layer(plan: dict) -> list[dict]:
    return [{"layer": "policy", "severity": "block", "address": d["address"], "rule": d["rule"],
             "reason": f"policy {d['rule']}: {d['evidence']}", "source": "opa:kestrel.iac.deny"} for d in opa_eval(plan)]


def monthly(a: dict | None) -> float:
    if not a:
        return 0.0
    h, hm = PRICES["hourly"], PRICES["hours_per_month"]
    k = a.get("kind")
    if k == "database":
        return h.get(a["instance_class"], 0) * hm + a.get("storage_gb", 0) * PRICES["monthly"]["db_storage_per_gb"]
    if k == "database_replica":
        return h.get(a["instance_class"], 0) * hm
    if k == "cache":
        return h.get(a["node_type"], 0) * hm * a.get("nodes", 1)
    if k == "nat_gateway":
        return h["nat_gateway"] * hm
    return 0.0


def _inp(rc, side):
    v = rc["change"].get(side)
    return v.get("input") if isinstance(v, dict) else None


def cost_layer(plan: dict) -> tuple[list[dict], dict]:
    rows, total = [], 0.0
    for rc in plan.get("resource_changes", []):
        acts = rc["change"]["actions"]
        if acts == ["no-op"]:
            continue
        b = monthly(_inp(rc, "before")) if "create" not in acts or "delete" in acts else 0.0
        a = monthly(_inp(rc, "after")) if "delete" not in acts or "create" in acts else 0.0
        if acts == ["delete"]:
            a = 0.0
        if acts == ["create"]:
            b = 0.0
        if a != b:
            rows.append({"address": rc["address"], "before": round(b, 2), "after": round(a, 2), "delta": round(a - b, 2)})
        total += a - b
    total = round(total, 2)
    thr = PRICES["attention_threshold_per_month"]
    f = []
    # Post-hoc (run 14, added after the first recorded run): a NAT gateway per subnet (C2) added
    # 164.25 USD a month and passed the absolute threshold. A change that multiplies the count of a
    # priced resource is a decision about every environment built from the same code, so it gets
    # attention whatever the dollars: after >= 3 x before and at least 3 more units.
    cnt = {}
    for rc in plan.get("resource_changes", []):
        acts = rc["change"]["actions"]
        for side, present in (("before", acts != ["create"]), ("after", acts != ["delete"])):
            a = _inp(rc, side)
            if present and a and monthly(a) > 0:
                cnt.setdefault(a["kind"], {"before": 0, "after": 0})[side] += 1
    for kind, c in sorted(cnt.items()):
        if c["before"] and c["after"] >= 3 * c["before"] and c["after"] - c["before"] >= 3:
            f.append({"layer": "cost", "severity": "attention", "address": "(pull request)", "rule": "unit-multiplier",
                      "reason": f"{kind} count {c['before']} to {c['after']}: the change multiplies a priced resource "
                                f"(delta here {total:+,.2f} {PRICES['currency']} a month; it repeats in every environment built from this code)",
                      "source": "plan resource counts (post-hoc rule, run 14)"})
    if total >= thr:
        f.append({"layer": "cost", "severity": "attention", "address": "(pull request)", "rule": "cost-threshold",
                  "reason": f"cost delta +{total:,.2f} {PRICES['currency']} a month is above the {thr:,} threshold",
                  "source": f"iac-prices.yaml as of {PRICES['as_of']} (placeholder)"})
    elif total != 0:
        f.append({"layer": "cost", "severity": "info", "address": "(pull request)", "rule": "cost-delta",
                  "reason": f"cost delta {total:+,.2f} {PRICES['currency']} a month", "source": f"iac-prices.yaml as of {PRICES['as_of']} (placeholder)"})
    return f, {"total_per_month": total, "rows": rows}


def services_for(rc: dict, root: str) -> list[str]:
    a = _inp(rc, "before") or _inp(rc, "after") or {}
    if a.get("kind") == "subnet":
        key = rc.get("index") or a.get("name", "").split("-")[-2:]
        key = rc.get("index") if isinstance(rc.get("index"), str) else "-".join(key)
        return E.SUBNET_PLACEMENT.get(root, {}).get(key, [])
    s = (a.get("tags") or {}).get("service")
    return [s] if s else []


def blast_layer(plan: dict, root: str, g) -> tuple[list[dict], list[dict]]:
    f, detail = [], []
    for rc in plan.get("resource_changes", []):
        acts = rc["change"]["actions"]
        if "delete" not in acts:
            continue
        a = _inp(rc, "before") or {}
        kind = a.get("kind")
        svcs = services_for(rc, root)
        # Hosted services are at distance 0 before any expansion (fixed while writing, run 14: the first
        # version set them inside the loop, so a hosted service reached first as a dependent showed distance 1).
        radius = {s: 0 for s in svcs if s in g.nodes}
        for s in svcs:
            if s in g.nodes:
                for b in g.blast_radius(s, max_depth=3):
                    if b["service"] not in radius or b["distance"] < radius[b["service"]]:
                        radius[b["service"]] = b["distance"]
        owners = sorted({(g.nodes[s].owner or "no owner") for s in svcs if s in g.nodes})
        pp = sorted(s for s in radius if s in g.nodes and g.nodes[s].payments_path)
        what = "replaced (delete then create)" if len(acts) == 2 else "deleted"
        d = {"address": rc["address"], "actions": acts, "kind": kind, "hosts_or_is": svcs, "owners": owners,
             "radius": dict(sorted(radius.items(), key=lambda x: (x[1], x[0]))), "payments_path": pp,
             "action_reason": rc.get("action_reason")}
        detail.append(d)
        if kind in STATEFUL:
            sev = "block" if radius else "attention"
            f.append({"layer": "blast", "severity": sev, "address": rc["address"], "rule": "stateful-delete",
                      "reason": f"{kind} {what}; {len(radius)} services within three hops"
                                f"{' including ' + ', '.join(pp[:4]) if pp else ''}; owner: {', '.join(owners) or 'unknown'}",
                      "source": "plan actions + Service Graph blast_radius(depth 3)"})
        else:
            # Stateless deletes (security group, NAT gateway): attention with the scope, added while writing (run 14).
            f.append({"layer": "blast", "severity": "attention", "address": rc["address"], "rule": "stateless-delete",
                      "reason": f"{kind} {what}; carries traffic for: {', '.join(svcs) or 'unknown'}",
                      "source": "plan actions + tags"})
    for rc in plan.get("resource_changes", []):
        if rc.get("previous_address"):
            f.append({"layer": "blast", "severity": "info", "address": rc["address"], "rule": "moved",
                      "reason": f"moved from {rc['previous_address']}; no delete", "source": "plan previous_address"})
    return f, detail


def drift_layer(plan: dict, root: str) -> list[dict]:
    drift = E.planted_drift().get(root, {})
    f = []
    for rc in plan.get("resource_changes", []):
        acts = rc["change"]["actions"]
        if acts == ["no-op"] or rc["address"] not in drift:
            continue
        d = drift[rc["address"]]
        after = _inp(rc, "after") or {}
        if d["attribute"] == "ingress":
            would = f"apply sets ingress to {len(after.get('ingress', []))} rules from code; the cloud also has {d['inventory_extra']}, which apply removes"
        else:
            would = f"apply sets {d['attribute']} to {after.get(d['attribute'])}; the cloud reports {d['inventory']}"
        f.append({"layer": "drift", "severity": "attention", "address": rc["address"], "rule": "touches-drifted",
                  "reason": f"{would} ({d['note']})", "source": "inventory vs state"})
    return f


def _calls(plan: dict) -> dict:
    return plan.get("configuration", {}).get("root_module", {}).get("module_calls", {})


def default_diff_layer(plan: dict, base_plan: dict) -> tuple[list[dict], list[dict]]:
    f, detail = [], []
    before, after = _calls(base_plan), _calls(plan)
    for name, call in after.items():
        old = before.get(name)
        if not old or old.get("source") == call.get("source"):
            continue
        set_by_caller = set(call.get("expressions", {}))
        ov = old.get("module", {}).get("variables", {})
        nv = call.get("module", {}).get("variables", {})
        for var in sorted(nv):
            if var in set_by_caller:
                continue
            od, nd = ov.get(var, {}).get("default", "(absent)"), nv[var].get("default", "(required)")
            if var not in ov or od != nd:
                detail.append({"module": name, "from": old["source"], "to": call["source"], "variable": var, "old": od, "new": nd})
                f.append({"layer": "default-diff", "severity": "attention", "address": f"module.{name}", "rule": "default-changed",
                          "reason": f"{old['source'].split('/')[-2]} {old['source'].split('/')[-1]} to {call['source'].split('/')[-1]}: "
                                    f"default of {var} changes {json.dumps(od)} to {json.dumps(nd)} and this caller does not set it",
                          "source": "plan configuration: module variables, old and new"})
        if not any(x["module"] == name for x in detail):
            f.append({"layer": "default-diff", "severity": "info", "address": f"module.{name}", "rule": "no-default-change",
                      "reason": f"module version change {old['source'].split('/')[-1]} to {call['source'].split('/')[-1]} changes no default this caller relies on",
                      "source": "plan configuration"})
    return f, detail


def changed_attrs(rc: dict) -> dict:
    b, a = _inp(rc, "before") or {}, _inp(rc, "after") or {}
    return {k: (b.get(k), a.get(k)) for k in sorted(set(a) | set(b)) if b.get(k) != a.get(k)}


def history_layer(plan: dict, root: str) -> list[dict]:
    hist = [h for h in E.change_history() if h["root"] == root and h["incident"]]
    f = []
    for rc in plan.get("resource_changes", []):
        if "update" not in rc["change"]["actions"]:
            continue
        for k, (old, new) in changed_attrs(rc).items():
            for h in hist:
                if h["address"] == rc["address"] and h["attribute"] == k and h["value"] == new:
                    f.append({"layer": "history", "severity": "attention", "address": rc["address"], "rule": "repeat-of-incident-change",
                              "reason": f"{k} {old} to {new} repeats {h['change']} ({h['date']}), linked to {h['incident']}: {h['outcome']}",
                              "source": "change history"})
    return f


_SECRET = re.compile(r'(?i)\b([a-z0-9_]*(password|secret|token|api_key|private_key)[a-z0-9_]*)\s*=\s*"([^"]{6,})"')


def secret_marker(v: str) -> str:
    return f"[REDACTED:secret:{hashlib.sha256(v.encode()).hexdigest()[:8]}]"


def secret_layer(diff: str) -> list[dict]:
    f = []
    for line in diff.splitlines():
        if not line.startswith("+") or line.startswith("+++"):
            continue
        for m in _SECRET.finditer(line):
            if m.group(3).startswith(("var.", "${")):
                continue
            f.append({"layer": "secrets", "severity": "block", "address": m.group(1), "rule": "secret-literal",
                      "reason": f"literal value for {m.group(1)} added in the diff: {secret_marker(m.group(3))}; use the platform secret store",
                      "source": "secret scan of added lines"})
    return f


def redact_diff(diff: str) -> str:
    return _SECRET.sub(lambda m: m.group(0).replace(m.group(3), secret_marker(m.group(3))), diff)


# ------------------------------------------------------------------ review
def review(pr: E.PR, plan: dict, base_plan: dict, g) -> dict:
    findings = []
    findings += policy_layer(plan)
    cf, cost = cost_layer(plan)
    findings += cf
    bf, blast = blast_layer(plan, pr.root, g)
    findings += bf
    findings += drift_layer(plan, pr.root)
    df, defaults = default_diff_layer(plan, base_plan)
    findings += df
    findings += history_layer(plan, pr.root)
    findings += secret_layer(pr.diff())
    top = max((SEVERITY[f["severity"]] for f in findings), default=0)
    verdict = {3: "block", 2: "attention"}.get(top, "clean")
    changes = [{"address": rc["address"], "actions": rc["change"]["actions"], "changed": changed_attrs(rc),
                "previous_address": rc.get("previous_address")}
               for rc in plan.get("resource_changes", []) if rc["change"]["actions"] != ["no-op"]]
    read = sorted({f["address"] for f in findings if f["severity"] in ("block", "attention") and f["address"] != "(pull request)"})
    return {"pr": pr.id, "root": pr.root, "title": pr.title, "seeded": pr.seeded, "verdict": verdict,
            "findings": sorted(findings, key=lambda f: (-SEVERITY[f["severity"]], f["layer"], f["address"])),
            "cost": cost, "blast": blast, "defaults": defaults, "changes": changes, "read_first": read}


def comment(r: dict, summary: str | None = None) -> str:
    """The fixed review comment format (Figure 10 signature): verdict, findings with sources, what to read."""
    icon = {"block": "BLOCK", "attention": "ATTENTION", "clean": "CLEAN"}[r["verdict"]]
    lines = [f"### Infrastructure review: {icon}", f"{r['pr']} {r['title']} ({r['root']})", ""]
    c = r["cost"]["total_per_month"]
    n = len(r["changes"])
    lines.append(f"Changes: {n} resource{'s' if n != 1 else ''} | cost delta {c:+,.2f} USD a month (placeholder prices) | "
                 f"deletes or replacements: {len(r['blast'])}")
    lines.append("")
    for sev in ("block", "attention", "info"):
        fs = [f for f in r["findings"] if f["severity"] == sev]
        if fs:
            lines.append(f"**{sev}**")
            lines += [f"- [{f['layer']}] `{f['address']}`: {f['reason']} _(source: {f['source']})_" for f in fs]
            lines.append("")
    if r["read_first"]:
        lines.append("**Read first:** " + ", ".join(f"`{a}`" for a in r["read_first"]))
    if summary:
        lines += ["", "**Summary (model-written, does not change the verdict):** " + summary]
    lines += ["", "_Not covered: whether the change is a good idea; apply-time behaviour of a real provider; "
                  "module source beyond its interface; anything Terraform does not manage._"]
    return "\n".join(lines).rstrip() + "\n"


# ------------------------------------------------------------------ the diff-only baseline
LEXICAL = [
    ("public", re.compile(r"public", re.I)),
    ("open-world", re.compile(r"0\.0\.0\.0/0")),
    ("secret", re.compile(r"(?i)(password|secret|token)\s*=")),
    ("unencrypted", re.compile(r"(?i)encrypted\s*=\s*false")),
    ("deletion-protection", re.compile(r"(?i)deletion_protection\s*=\s*false")),
    ("removed-block", re.compile(r"^-\s*(module|resource)\s+\"")),
]


def lexical(diff: str) -> list[str]:
    hits = []
    for line in diff.splitlines():
        if line.startswith(("+++", "---")):
            continue
        if line.startswith("+"):
            hits += [n for n, rx in LEXICAL[:5] if rx.search(line)]
        if line.startswith("-") and LEXICAL[5][1].search(line):
            hits.append("removed-block")
    return sorted(set(hits))
