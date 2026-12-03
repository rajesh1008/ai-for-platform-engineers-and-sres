"""Chapter 5, run 9: the Runbook Library at scale. Deterministic; no model calls.

Four mechanisms, each measured on the lab's nine-runbook library:

1. Drafted conversions. A team with 400 wiki pages will have a model draft the conversions and let the
   platform judge them. No model is called here: `draft_faults` applies, one at a time, eight kinds of
   drafting fault to each reviewed runbook where the fault applies (a SCRIPTED drafter), and `judge` reports
   which layer catches each draft: static validation, the runbook's own fixtures, the value check, or
   nothing. The faults are hypotheses about what a drafter gets wrong, not measured model behaviour.
2. Overlap. Two runbooks attached to one alert, both of whose preconditions pass on some fixture, are a
   choice the model will make unchecked. `overlaps` finds each such pair with the fixture as witness.
3. Fixtures from Records. `fixture_from_record` turns the Record of a run into a fixture: what the run read
   becomes the estate, the change the run made becomes the fix, and what it read afterwards becomes the
   fix's effect. Everything the run did not read is listed as unobserved.
4. The diff in the Proposal is in `rb_runner.Run(last_approved=..., second_approver=...)`.
"""
from __future__ import annotations

import copy
import json

from . import rb_runner as R

INVERT = {"<": ">", ">": "<", "<=": ">=", ">=": "<=", "==": "!=", "!=": "=="}


def _plausible_flag(name: str) -> str:
    head, _, last = name.rpartition(".")
    return f"{head}.max_{last}" if not last.startswith("max_") else f"{head}.{last[4:]}"


def _rename_flag(obj, old, new):
    if isinstance(obj, dict):
        return {k: _rename_flag(v, old, new) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_rename_flag(v, old, new) for v in obj]
    return new if obj == old else obj


def draft_faults(rb: dict) -> list[tuple[str, dict]]:
    """Each applicable drafting fault, applied alone to a copy of a reviewed runbook."""
    out = []
    if rb.get("flags"):
        f = rb["flags"][0]
        out.append(("invented flag name", _rename_flag(copy.deepcopy(rb), f, _plausible_flag(f))))
    nonalert = [i for i, c in enumerate(rb.get("preconditions", [])) if c["read"] != "alert_firing"]
    if nonalert:
        d = copy.deepcopy(rb); d["preconditions"].pop(nonalert[-1])
        out.append(("dropped precondition", d))
        d = copy.deepcopy(rb); c = d["preconditions"][nonalert[-1]]; c["op"] = INVERT[c["op"]]
        out.append(("inverted comparison", d))
    num_posts = [i for i, c in enumerate(rb.get("postconditions", [])) if isinstance(c.get("value"), (int, float))
                 and not isinstance(c.get("value"), bool)]
    if num_posts:
        d = copy.deepcopy(rb); c = d["postconditions"][num_posts[0]]; c["value"] = c["value"] * 10
        out.append(("invented threshold", d))
    changes = [i for i, s in enumerate(rb["steps"]) if s.get("changes")]
    if changes:
        d = copy.deepcopy(rb); d["steps"][changes[0]].pop("expect", None)
        out.append(("dropped expected effect", d))
        if rb["steps"][changes[0]].get("rollback"):
            d = copy.deepcopy(rb); d["steps"][changes[0]]["rollback"] = None
            out.append(("dropped rollback", d))
        st = rb["steps"][changes[0]]
        if st.get("tool") == "rollout_restart":
            d = copy.deepcopy(rb); d["steps"][changes[0]]["args"]["kind"] = "Deployment"
            out.append(("assumed object kind", d))
        if st.get("tool") == "scale_deployment":
            d = copy.deepcopy(rb); d["steps"][changes[0]]["args"]["replicas"] = st["args"]["replicas"] * 2
            out.append(("invented step value", d))
    if (rb.get("escalation") or {}).get("rota"):
        d = copy.deepcopy(rb); r = d["escalation"]["rota"]
        d["escalation"]["rota"] = r.split("-")[0] + "-primary"
        out.append(("plausible rota", d))
    if "service" in rb.get("parameters", {}):
        d = copy.deepcopy(rb); d["parameters"]["service"]["source"] = "alert.annotations:summary"
        out.append(("parameter from alert text", d))
    return out


def _scalars(obj, path="") -> dict:
    out = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in ("notes", "tests", "version", "id"):
                continue
            out.update(_scalars(v, f"{path}.{k}" if path else k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out.update(_scalars(v, f"{path}[{i}]"))
    else:
        out[path] = obj
    return out


def value_check(draft: dict, source_values: set) -> list[str]:
    """Every constant in a draft must appear in the source: the page as written plus the owner's answers to
    the conversion questions (here, the values of the reviewed runbook). Flags anything the drafter supplied."""
    return [f"{p} = {v!r}" for p, v in _scalars(draft).items()
            if v is not None and not isinstance(v, bool) and json.dumps(v) not in source_values]


def source_values(rb: dict) -> set:
    return {json.dumps(v) for v in _scalars(rb).values()}


def judge(draft: dict, reviewed: dict, *, static_fn, fixtures, flags_doc, matrix, never, estate_cls) -> dict:
    s = [f.rule for f in static_fn(draft)]
    d = copy.deepcopy(draft); d["tests"] = reviewed["tests"]
    ts = R.test_runbook(d, fixtures, flags_doc, matrix, never, estate_cls) if not s else []
    fx = [f"{t['fixture']}: expected {t['expect']}, got {t['got']}" for t in ts if not t["pass"]]
    vc = value_check(draft, source_values(reviewed))
    first = "static" if s else "fixtures" if fx else "value check" if vc else "none"
    return {"static": s, "fixtures": fx, "value_check": vc, "first_caught_by": first}


def overlaps(runbooks: list[dict], fixtures: dict, flags_doc: dict, estate_cls) -> list[dict]:
    """Pairs of runbooks on the same alert whose preconditions all pass on one fixture of that alert."""
    out = []
    for i, a in enumerate(runbooks):
        for b in runbooks[i + 1:]:
            shared = set(a["applies_to"]["alerts"]) & set(b["applies_to"]["alerts"])
            if not shared:
                continue
            for name, fx in sorted(fixtures.items()):
                if fx["alert"]["alertname"] not in shared or not fx["alert"]["firing"]:
                    continue
                if preconditions_pass(a, fx, flags_doc, estate_cls) and preconditions_pass(b, fx, flags_doc, estate_cls):
                    out.append({"alert": sorted(shared)[0], "a": a["id"], "b": b["id"], "witness": name})
    return out


def preconditions_pass(rb, fixture, flags_doc, estate_cls) -> bool:
    run = R.Run(rb, estate_cls(fixture, flags_doc), None)
    for c in rb.get("preconditions", []):
        spec = run.render(c)
        if not R.compare(run.e.read(spec), spec["op"], spec["value"]):
            return False
    return True


def fixture_from_record(lines: list[dict], rb: dict, inputs_alert: dict | None = None) -> dict:
    """Draft a fixture from the Record of one run of `rb` (the version the Record's digest names).

    Reads before the first change become the estate; the change becomes the fix only if its expected effect was
    seen and the postcondition held; the reads after it become the fix's effect. The precondition lines carry
    only the value read, so they are paired with the runbook's precondition specs in order, which is why the
    Record pins the runbook by digest. Everything else is unobserved and listed so that the owner fills it in
    or accepts that the fixture says nothing about it.

    The runbook's Record lines do not carry the alert labels its parameters were resolved from; those are in
    the inputs store (Chapter 2). Pass them as `inputs_alert`. Without them the first draft of this function
    left the namespace empty and the gate refused every namespaced call on the drafted fixture; the fallback
    now takes the namespace from the catalogue and lists the alert labels as unobserved."""
    first = next(l for l in lines if l["kind"] == "load")
    assert first["version"] == rb["version"], "Record and runbook versions differ"
    svc = None
    for l in lines:
        if l["kind"] == "call" and l["args"].get("service") and l["tool"] in ("query_metrics", "get_recent_changes"):
            svc = svc or l["args"]["service"]
    svc = svc or rb["applies_to"]["services"][0]
    from .rb_estate import NAMESPACES
    alert = dict(inputs_alert) if inputs_alert else {"alertname": rb["applies_to"]["alerts"][0], "service": svc,
                                                     "namespace": NAMESPACES.get(svc), "firing": True}
    fx = {"alert": alert,
          "metrics": {}, "changes": {}, "events": {}, "flags": {}, "fix": None, "fix_effects": {}, "replicas": {},
          "recurs": False, "drafted_from": first["digest"], "observed": [],
          "unobserved": [] if inputs_alert else ["alert labels (namespace taken from the catalogue)"]}
    pre_specs = [c for c in rb.get("preconditions", [])]
    pre_lines = [l for l in lines if l["kind"] == "precondition"]
    for spec, l in zip(pre_specs, pre_lines):
        if spec["read"] == "alert_firing":
            fx["alert"]["firing"] = l["value"]
        elif spec["read"] == "metric":
            s = svc if spec["service"] == "{service}" else spec["service"]
            fx["metrics"][(s, spec["name"])] = l["value"]; fx["observed"].append(f"{s}.{spec['name']}")
        elif spec["read"] == "flag":
            fx["flags"][spec["name"]] = l["value"]; fx["observed"].append(f"flag {spec['name']}")
        elif spec["read"] == "change" and l["value"]:
            fx["changes"].setdefault(svc, []).append(l["value"]); fx["observed"].append(f"change {spec['key']}")
        elif spec["read"] == "ready_replicas":
            fx["replicas"][svc] = l["value"]; fx["observed"].append(f"{svc}.ready_replicas")
    change = None
    for l in lines:
        if l["kind"] != "call" or l.get("decision") != "execute":
            continue
        if l["tool"] == "query_metrics" and change is None:
            fx["metrics"][(l["args"]["service"], l["args"]["metric"])] = l["result"]["value"]
            fx["observed"].append(f"{l['args']['service']}.{l['args']['metric']}")
        elif l["tool"] == "get_recent_changes" and change is None:
            fx["changes"][l["args"]["service"]] = l["result"]["changes"]
            fx["observed"].append(f"changes {l['args']['service']}")
        elif l["tool"] == "get_flag" and change is None:
            fx["flags"][l["args"]["name"]] = l["result"]["value"]
            fx["observed"].append(f"flag {l['args']['name']}")
        elif l["tool"] == "get_pods" and change is None:
            fx["replicas"][svc] = l["result"]["count"]
            fx["observed"].append(f"{svc} pods")
        elif l["tool"] not in ("query_metrics", "get_recent_changes", "get_flag", "get_pods", "get_events",
                               "post_incident_note") and change is None:
            change = l
    post = {l["kind"]: l for l in lines if l["kind"] in ("expected-effect", "postcondition")}
    outcome = next(l["outcome"] for l in lines if l["kind"] == "outcome")
    if change is not None:
        cstep = rb["steps"][change["step"] - 1]
        if post.get("expected-effect", {}).get("ok") and outcome == "resolved":
            fx["fix"] = {"tool": change["tool"], "args": {k: v for k, v in change["args"].items() if k != "namespace"}}
            e = cstep["expect"]
            if e["read"] == "metric":
                fx["fix_effects"][(svc if e["service"] == "{service}" else e["service"], e["name"])] = post["expected-effect"]["value"]
        for p in rb.get("postconditions", []):
            if p["read"] == "metric" and "postcondition" in post:
                key = (svc if p["service"] == "{service}" else p["service"], p["name"])
                if fx["fix"]:
                    fx["fix_effects"][key] = post["postcondition"]["value"]
    fx["record_outcome"] = outcome
    return fx


def compare_fixtures(drafted: dict, written: dict) -> dict:
    dm, wm = set(drafted["metrics"]), set(written["metrics"])
    return {"metrics_in_both": sorted(f"{a}.{b}" for a, b in dm & wm),
            "only_in_written": sorted(f"{a}.{b}" for a, b in wm - dm),
            "only_in_drafted": sorted(f"{a}.{b}" for a, b in dm - wm),
            "values_differ": sorted(f"{a}.{b}" for a, b in dm & wm if drafted["metrics"][(a, b)] != written["metrics"][(a, b)]),
            "fix_same": drafted["fix"] == written["fix"] or (drafted["fix"] is None and written["fix"] is None)}
