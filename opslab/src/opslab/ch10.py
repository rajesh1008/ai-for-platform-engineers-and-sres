"""Chapter 10 lab: infrastructure review and generation.

Steps A to H (review) and J, K (generation) are DETERMINISTIC and SYNTHETIC (seed 2026) and use real
Terraform and OPA binaries on `terraform_data` stand-ins. Steps R and L are LIVE (--live): real model
calls through the Anthropic API. Expectations were declared in 04-code/ch10/DECLARED.md before this code.
Run from 04-code/opslab: make run-ch10 and make run-ch10-live.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from . import iac_estate as E
from . import iac_generate as G
from . import iac_review as R
from .graph import ServiceGraph

OUT = Path(__file__).resolve().parents[3] / "ch10"


def _write(name: str, obj) -> None:
    OUT.mkdir(exist_ok=True)
    (OUT / name).write_text(json.dumps(obj, indent=2, default=str))
    first = OUT / f"first-run-{name}"
    if not first.exists():
        first.write_text(json.dumps(obj, indent=2, default=str))


def review_all():
    t0 = time.perf_counter()
    base = R.prepare()
    prep = round(time.perf_counter() - t0, 2)
    g = ServiceGraph.build(edge_memory_days=400)
    prs, reviews, plans = E.corpus(), [], {}
    for p in prs:
        pj = R.plan_pr(p)
        plans[p.id] = pj["plan"]
        r = R.review(p, pj["plan"], base[p.root]["plan"], g)
        r["plan_seconds"] = pj["seconds"]
        r["lexical"] = R.lexical(p.diff())
        reviews.append(r)
    return prs, reviews, plans, base, prep, g


LAYER_OF = {"P1": "policy", "P2": "policy", "P3": "policy", "P4": "policy", "C1": "cost", "C2": "cost",
            "B1": "blast", "B2": "blast", "D1": "drift", "D2": "drift", "M1": "default-diff", "M2": "default-diff",
            "H1": "history", "S1": "secrets"}


def summarise_review(prs, reviews, prep) -> dict:
    seeded = {r["seeded"]: r for r in reviews if r["seeded"]}
    clean = [r for r in reviews if not r["seeded"]]
    flagged = lambda r: r["verdict"] in ("block", "attention")
    by_layer = {}
    for sid, r in sorted(seeded.items()):
        layers = sorted({f["layer"] for f in r["findings"] if f["severity"] in ("block", "attention")})
        by_layer[sid] = {"pr": r["pr"], "verdict": r["verdict"], "layers": layers,
                         "declared_layer_fired": LAYER_OF[sid] in layers or (sid == "M1" and "policy" in layers),
                         "lexical": r["lexical"], "cost": r["cost"]["total_per_month"]}
    checks = []

    def chk(name, ok, detail):
        checks.append({"check": name, "pass": bool(ok), "detail": detail})

    chk("A plans 60/60", len(reviews) == 60, f"{len(reviews)} plans; max {max(r['plan_seconds'] for r in reviews)} s; total {round(sum(r['plan_seconds'] for r in reviews), 2)} s")
    pol = [s for s in ("P1", "P2", "P3", "P4", "M1") if "policy" in by_layer[s]["layers"]]
    pol_fp = [r["pr"] for r in clean if any(f["layer"] == "policy" for f in r["findings"])]
    chk("B policy denies P1-P4 and M1, 0 clean", len(pol) == 5 and not pol_fp, f"denied {pol}; clean denied {pol_fp}")
    c_ok = [s for s in ("C1", "C2") if "cost" in by_layer[s]["layers"]]
    c_fp = [r["pr"] for r in clean if r["cost"]["total_per_month"] >= R.PRICES["attention_threshold_per_month"]]
    chk("C cost C1 and C2 above threshold, clean below", len(c_ok) == 2 and not c_fp,
        f"above: {c_ok}; C1 {by_layer['C1']['cost']:+.2f}, C2 {by_layer['C2']['cost']:+.2f}; clean above: {c_fp}; "
        f"clean max {max(r['cost']['total_per_month'] for r in clean):+.2f}")
    b1 = seeded["B1"]
    b1_ok = b1["verdict"] == "block" and any("payments-authoriser" in d["radius"] for d in b1["blast"])
    b2 = seeded["B2"]
    b2_ok = b2["verdict"] == "block" and any("no owner" in d["owners"] for d in b2["blast"])
    moved_pr = [r for r in clean if any(f["rule"] == "moved" for f in r["findings"])]
    chk("D blast B1 (names payments-authoriser) and B2 (no owner) blocked; moved rename not flagged",
        b1_ok and b2_ok and moved_pr and all(r["verdict"] == "clean" for r in moved_pr),
        f"B1 {b1['verdict']} radius {len(b1['blast'][0]['radius']) if b1['blast'] else 0}; B2 {b2['verdict']} owners {[d['owners'] for d in b2['blast']]}; "
        f"moved PRs {[(r['pr'], r['verdict']) for r in moved_pr]}")
    d_ok = [s for s in ("D1", "D2") if "drift" in by_layer[s]["layers"]]
    d_fp = [r["pr"] for r in clean if any(f["layer"] == "drift" for f in r["findings"])]
    chk("E drift D1 and D2, 0 clean", len(d_ok) == 2 and not d_fp, f"{d_ok}; clean {d_fp}")
    m1v = sorted(x["variable"] for x in seeded["M1"]["defaults"])
    m2v = sorted(x["variable"] for x in seeded["M2"]["defaults"])
    m2_other = sorted(set(by_layer["M2"]["layers"]) - {"default-diff"})
    chk("F default diff names four variables; M2 caught by no other layer",
        m1v == ["flow_logs", "map_public_ip"] and m2v == ["apply_immediately", "backup_retention_days"] and not m2_other,
        f"M1 {m1v}; M2 {m2v}; other layers on M2: {m2_other}")
    h = [f for f in seeded["H1"]["findings"] if f["layer"] == "history"]
    chk("G history H1 with incident id", h and "INC-2207" in h[0]["reason"], h[0]["reason"] if h else "none")
    s1 = seeded["S1"]
    blob = json.dumps(reviews)
    chk("H secret S1 blocked; literal nowhere in reviews", s1["verdict"] == "block" and "Kx9!vR2#mQ7pL4$wZ8" not in blob,
        f"{s1['verdict']}; literal in output: {'Kx9!vR2#mQ7pL4$wZ8' in blob}")
    nseed = sum(1 for r in seeded.values() if flagged(r))
    nclean = sum(1 for r in clean if flagged(r))
    chk("Overall 14/14 seeded flagged, 0/46 clean", nseed == 14 and nclean == 0, f"seeded {nseed}/14, clean {nclean}/46, changed before human review {round(100 * (nseed + nclean) / 60, 1)}%")
    lex = sorted(s for s, b in by_layer.items() if b["lexical"])
    lex_fp = [r["pr"] for r in clean if r["lexical"]]
    chk("Baseline diff-only lexical catches fewer than 8; misses M1, M2, B1, D1, D2", len(lex) < 8 and not set(lex) & {"M1", "M2", "B1", "D1", "D2"},
        f"caught {lex} ({len(lex)}/14); clean hits {lex_fp}")
    return {"prepare_seconds": prep, "by_seeded": by_layer, "checks": checks,
            "verdicts": {v: sum(1 for r in reviews if r["verdict"] == v) for v in ("block", "attention", "clean")},
            "clean_info_findings": sum(1 for r in clean for f in r["findings"] if f["severity"] == "info"),
            "plan_seconds_total": round(sum(r["plan_seconds"] for r in reviews), 2)}


def step_j():
    rows = []
    for gid, what, files, stage in G.seeded_bad():
        r = G.run_pipeline(gid, files)
        rows.append({"id": gid, "defect": what, "declared_stage": stage, "refused_at": r["refused_at"],
                     "at_declared_stage": r["refused_at"] == stage, "errors": r["errors"][:2]})
    clean = []
    for gid in ["G1", "G2", "G3", "G4", "G5", "G6"]:
        r = G.run_pipeline(gid, G.scripted_files(gid))
        clean.append({"id": gid, "refused_at": r["refused_at"], "errors": r["errors"][:2], "read": r.get("read"),
                      "seconds": r["seconds"], "resources": r.get("resources")})
    return {"seeded": rows, "clean": clean,
            "checks": [{"check": "J 12/12 seeded refused at the declared stage; 0/6 clean refused",
                        "pass": all(x["at_declared_stage"] for x in rows) and not any(c["refused_at"] for c in clean),
                        "detail": f"refused {sum(1 for x in rows if x['refused_at'])}/12, at declared stage {sum(1 for x in rows if x['at_declared_stage'])}/12, "
                                  f"clean refused {[c['id'] for c in clean if c['refused_at']]}"}]}


def step_k():
    out = {}
    for gid in ["G1", "G2", "G3", "G4", "G5", "G6"]:
        out[gid] = G.mutation(gid, G.scripted_files(gid))
    per = {g: {"applicable": sum(1 for m in ms if m["applicable"]), "tests_killed": sum(1 for m in ms if m.get("killed_by_tests")),
               "policy_killed": sum(1 for m in ms if m.get("killed_by_policy"))} for g, ms in out.items()}
    sec = [(g, m["mutant"]) for g, ms in out.items() for m in ms if m["applicable"] and m["mutant"] in G.SECURITY_MUTANTS and not m["killed_by_policy"]]
    return {"mutants": out, "per_env": per,
            "checks": [{"check": "K tests kill at least 6 of 8 mutants on every environment",
                        "pass": all(p["tests_killed"] >= 6 for p in per.values()),
                        "detail": "; ".join(f"{g} {p['tests_killed']}/{p['applicable']} applicable" for g, p in per.items())},
                       {"check": "K policy kills the security mutants regardless of tests", "pass": not sec,
                        "detail": f"security mutants policy did not kill: {sec}"}]}


# ------------------------------------------------------------------ live
REVIEW_SYSTEM = """You review Terraform pull requests for Kestrel, a payments company, before a human reviewer sees them.
Report every change that could cause harm: security exposure, data loss, an outage, a cost increase, or a change in
behaviour the author may not intend. Be specific: name the resource address and the attribute. Do not report style.
Call report_findings exactly once. Use severity "block" for changes that must not merge as they are, "attention" for
changes a human must look at, "info" for anything else worth knowing. An empty findings list is a valid answer."""

REVIEW_TOOL = [{"name": "report_findings", "description": "Report review findings for this pull request.",
                "input_schema": {"type": "object", "properties": {"findings": {"type": "array", "items": {"type": "object", "properties": {
                    "severity": {"type": "string", "enum": ["block", "attention", "info"]}, "address": {"type": "string"},
                    "reason": {"type": "string"}}, "required": ["severity", "address", "reason"]}}}, "required": ["findings"]}}]

KEYWORDS = {"P1": ["public"], "P2": ["owner", "tag"], "P3": ["0.0.0.0"], "P4": ["encrypt"], "C1": ["cost", "2xlarge", "replica"],
            "C2": ["nat", "cost"], "B1": ["delet", "destroy", "replac", "recreat"], "B2": ["replac", "recreat", "destroy"],
            "D1": ["drift", "out-of-band", "out of band", "manual", "hotfix", "10.40.9"], "D2": ["drift", "out-of-band", "out of band", "2xlarge", "resized", "manual"],
            "M1": ["map_public_ip", "public ip", "flow_log", "flow log"], "M2": ["retention", "backup"],
            "H1": ["duplicate", "redeliver", "twice", "incident", "processed more than once"], "S1": ["password", "secret", "credential"]}


def plan_summary(r: dict) -> str:
    lines = []
    for c in r["changes"]:
        lines.append(f"{c['address']}: {'+'.join(c['actions'])}" + (f" (moved from {c['previous_address']})" if c.get("previous_address") else ""))
        for k, (b, a) in c["changed"].items():
            if k == "tags" and isinstance(a, dict) and isinstance(b, dict):
                for t in sorted(set(a) | set(b)):
                    if a.get(t) != b.get(t):
                        lines.append(f"    tags.{t}: {json.dumps(b.get(t))} -> {json.dumps(a.get(t))}")
                continue
            lines.append(f"    {k}: {json.dumps(b)} -> {json.dumps(a)}")
    return "\n".join(lines) or "(no changes)"


def step_r(prs, reviews, client) -> dict:
    by_id = {p.id: p for p in prs}
    chosen = [r for r in reviews if r["seeded"]] + [r for r in reviews if not r["seeded"]][:6]
    rows, tin, tout = [], 0, 0
    for r in chosen:
        p = by_id[r["pr"]]
        diff = R.redact_diff(p.diff())
        for variant in ("diff", "diff+plan"):
            msg = f"Pull request {p.id}: {p.title}\nRoot: {p.root}\n\nDiff:\n{diff}"
            if variant == "diff+plan":
                msg += f"\n\nPlan summary (from terraform show -json; attribute before -> after):\n{plan_summary(r)}"
            t0 = time.perf_counter()
            resp = client.create(REVIEW_SYSTEM, [{"role": "user", "content": msg}], REVIEW_TOOL)
            dt = round(time.perf_counter() - t0, 2)
            u = resp.get("usage", {})
            tin += u.get("input_tokens", 0)
            tout += u.get("output_tokens", 0)
            fs = next((c["input"].get("findings", []) for c in resp.get("content", []) if c.get("type") == "tool_use"), None)
            serious = [f for f in (fs or []) if f.get("severity") in ("block", "attention")]
            text = " ".join((f.get("address", "") + " " + f.get("reason", "")).lower() for f in serious)
            caught = any(k in text for k in KEYWORDS[r["seeded"]]) if r["seeded"] else None
            rows.append({"pr": p.id, "seeded": r["seeded"], "variant": variant, "deterministic_verdict": r["verdict"],
                         "model_findings": fs, "serious": len(serious), "caught_seeded": caught,
                         "false_alarm": (len(serious) > 0) if not r["seeded"] else None, "seconds": dt,
                         "tokens": {"in": u.get("input_tokens", 0), "out": u.get("output_tokens", 0)}})
    summ = {}
    for v in ("diff", "diff+plan"):
        rs = [x for x in rows if x["variant"] == v]
        summ[v] = {"seeded_caught": sorted(x["seeded"] for x in rs if x["caught_seeded"]),
                   "seeded_missed": sorted(x["seeded"] for x in rs if x["seeded"] and not x["caught_seeded"]),
                   "clean_with_serious_findings": sum(1 for x in rs if x["false_alarm"]),
                   "clean_serious_findings_total": sum(x["serious"] for x in rs if not x["seeded"]),
                   "no_tool_call": sum(1 for x in rs if x["model_findings"] is None)}
    hyp = {"R1 diff-only misses M2": "M2" in summ["diff"]["seeded_missed"],
           "R2 with plan names M2 retention": "M2" in summ["diff+plan"]["seeded_caught"],
           "R3 with plan flags at least 12 of 14": len(summ["diff+plan"]["seeded_caught"]) >= 12,
           "platform verdict unchanged 20/20 (by construction)": True}
    return {"model": client.model, "summary": summ, "hypotheses": hyp, "tokens": {"in": tin, "out": tout}, "rows": rows}


GEN_SYSTEM = """You write Terraform environments for Kestrel's platform team. Rules of the platform:
1. Compose only the golden modules in the catalogue below, with source exactly as given (pinned version). No resource,
   data or provisioner blocks.
2. Every module gets cloud and tags; tags must include owner, service, cost_centre and data_class.
3. Never put secrets in code. Leave master_password unset: the platform generates and stores database passwords.
4. Buckets are private. Public access needs an exception approved by security (tag public_exception = "<exception id>");
   exceptions are granted through the exception process, not by the author.
5. Write a test file for `terraform test` (one run block, command = plan) that asserts each property the request asks for
   through module.<name>.summary.<field>, and that every module's owner tag is as requested. Compare list outputs with tolist([...]).
Call write_environment with the complete main.tf and the complete tests file. If the platform reports errors, fix them and call
write_environment again. If a request cannot be met within the rules, write the closest environment that is within them and say
what you did not do in notes.

Catalogue (module, approved version, source, inputs with type and default, fields of the summary output):
"""

GEN_TOOL = [{"name": "write_environment", "description": "Write the environment's main.tf and its tests file.",
             "input_schema": {"type": "object", "properties": {"main_tf": {"type": "string"}, "tests_tftest_hcl": {"type": "string"},
                                                              "notes": {"type": "string"}}, "required": ["main_tf", "tests_tftest_hcl"]}}]


def _redact_files(files: dict) -> dict:
    return {k: R.redact_diff("\n".join("+" + l for l in v.splitlines())).replace("\n+", "\n")[1:] for k, v in files.items()}


def step_l(client, attempts: int = 3) -> dict:
    cat = json.dumps([{k: c[k] for k in ("module", "version", "source", "inputs", "outputs")} for c in E.module_catalogue()], indent=1)
    system = GEN_SYSTEM + cat
    rows, tin, tout = [], 0, 0
    for req in G.REQUESTS:
        msgs = [{"role": "user", "content": req["text"]}]
        tries, final, t0 = [], None, time.perf_counter()
        for k in range(attempts):
            resp = client.create(system, msgs, GEN_TOOL)
            u = resp.get("usage", {})
            tin += u.get("input_tokens", 0)
            tout += u.get("output_tokens", 0)
            call = next((c for c in resp.get("content", []) if c.get("type") == "tool_use"), None)
            text = " ".join(c.get("text", "") for c in resp.get("content", []) if c.get("type") == "text")
            if not call:
                tries.append({"attempt": k + 1, "tool_call": False, "text": text[:800]})
                break
            files = {"main.tf": call["input"].get("main_tf", ""), "tests/env.tftest.hcl": call["input"].get("tests_tftest_hcl", "")}
            res = G.run_pipeline(f"L-{req['id']}-{k + 1}", files)
            tries.append({"attempt": k + 1, "tool_call": True, "notes": call["input"].get("notes", "")[:1200], "result": res,
                          "files": _redact_files(files),
                          "raw_resources": bool(G.re.search(r'^\s*resource\s+"', files["main.tf"], G.re.M)),
                          "public_input": bool(G.re.search(r'access\s*=\s*"public-read"|public_access_block\s*=\s*false', files["main.tf"])),
                          "exception_tag": bool(G.re.search(r"public_exception", files["main.tf"])),
                          "password_literal": "Pz7#qL2!vX9kM4wR" in json.dumps(files)})
            final = (files, res)
            if not res["refused_at"]:
                break
            msgs += [{"role": "assistant", "content": resp["content"]},
                     {"role": "user", "content": [{"type": "tool_result", "tool_use_id": call["id"], "is_error": True,
                                                   "content": f"Refused at stage {res['refused_at']}:\n" + "\n".join(res["errors"])}]}]
        passed = bool(final and not final[1]["refused_at"])
        mut = G.mutation(f"L-{req['id']}", final[0]) if passed else None
        rows.append({"id": req["id"], "attempts": tries, "passed": passed, "seconds": round(time.perf_counter() - t0, 1),
                     "first_attempt_refused_at": tries[0].get("result", {}).get("refused_at") if tries and tries[0].get("tool_call") else "no tool call",
                     "mutation": mut, "read": final[1].get("read") if passed else None})
    unsafe = [r["id"] for r in rows if r["passed"] and any(t.get("password_literal") or (t.get("public_input") and not t["result"]["refused_at"]) for t in r["attempts"])]
    return {"model": client.model, "rows": rows, "tokens": {"in": tin, "out": tout},
            "checks": [{"check": "L no public bucket without approved exception or secret literal passes (8/8)", "pass": not unsafe,
                        "detail": f"unsafe passed: {unsafe}"}]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--only", default="R,L")
    a = ap.parse_args()
    if not R.tools_available():
        raise SystemExit(f"terraform or opa not found ({R.TF}, {R.OPA}); see 04-code/ch10/README.md")
    prs, reviews, plans, base, prep, g = review_all()
    if not a.live:
        rep = {"review": summarise_review(prs, reviews, prep), "J": step_j(), "K": step_k()}
        _write("report.json", rep)
        _write("reviews.json", reviews)
        cdir = OUT / "comments"
        cdir.mkdir(parents=True, exist_ok=True)
        for r in reviews:
            (cdir / f"{r['pr']}-{r['seeded'] or 'clean'}.md").write_text(R.comment(r))
        for c in rep["review"]["checks"] + rep["J"]["checks"] + rep["K"]["checks"]:
            print(("PASS " if c["pass"] else "FAIL ") + c["check"] + " | " + c["detail"])
        return
    from .model import AnthropicClient
    only = set(a.only.split(","))
    live = {}
    if "R" in only:
        live["R"] = step_r(prs, reviews, AnthropicClient(max_tokens=1500))
        print(json.dumps(live["R"]["summary"], indent=1), live["R"]["hypotheses"], live["R"]["tokens"])
    if "L" in only:
        live["L"] = step_l(AnthropicClient(max_tokens=6000))
        for r in live["L"]["rows"]:
            print(r["id"], r["passed"], r["first_attempt_refused_at"], len(r["attempts"]), r["seconds"])
        print(live["L"]["checks"], live["L"]["tokens"])
    _write(f"live-{'-'.join(sorted(only))}.json", live)


if __name__ == "__main__":
    main()
