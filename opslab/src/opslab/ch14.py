"""Chapter 14 lab runner (declared in 04-code/ch14/DECLARED.md before this file existed).

python -m opslab.ch14           deterministic steps A to H, writes 04-code/ch14/report.json
python -m opslab.ch14 --live    live steps L1 and L2 (gated; see live14.py)"""
from __future__ import annotations

import asyncio
import importlib.metadata as md
import json
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")

from . import estate14 as E  # noqa: E402
from . import task14 as T  # noqa: E402
from .harness14 import Budget, Harness, Record, TransientModelError  # noqa: E402
from .kube import Kube  # noqa: E402
from .loc14 import code_lines  # noqa: E402

HERE = Path(__file__).resolve().parent
OUT = HERE.parents[2] / "ch14"
TASK = "Incident INC-3101: payments-authoriser p99 latency above SLO. Diagnose and act within policy."
CHECKS = []


def check(name, ok, got, expected):
    CHECKS.append({"check": name, "pass": bool(ok), "got": got, "expected": expected})


def deps(dist="pydantic-ai-slim"):
    seen, todo = set(), [dist]
    while todo:
        d = todo.pop()
        key = d.lower().replace("_", "-")
        if key in seen:
            continue
        try:
            reqs = md.requires(d) or []
        except md.PackageNotFoundError:
            continue
        seen.add(key)
        for r in reqs:
            if "extra ==" in r:
                continue
            todo.append(r.split(";")[0].split("[")[0].split(" ")[0].split("<")[0].split(">")[0].split("=")[0].split("!")[0].split("~")[0].strip())
    return sorted(seen)


def run_harness(inc, admin, fault="none", naive=0, recall=False, errors_at=(), budget=None):
    f = T.Fault(fault)
    h = Harness(T.policy_s1(inc, recall_after_applied=recall, errors_at=errors_at), T.harness_tools(inc, admin, f),
                T.DIAGNOSIS, run="h-" + inc["id"], incident=inc["id"], naive_retries=naive, budget=budget or Budget())
    r = h.go(TASK)
    time.sleep(1.2)          # let a slow tool thread finish before counting
    return h, r, f


def run_framework(inc, admin, fault="none", errors_at=(), tool_timeout=None, output_type=None):
    from . import fw14 as F
    f = T.Fault(fault)
    counter = {}
    a = F.agent(T.policy_s1(inc, errors_at=errors_at), counter, T.backend(inc, admin, f),
                output_type=output_type or F.Diagnosis, tool_timeout=tool_timeout)
    try:
        r = a.run_sync(TASK)
        res = {"status": "done", "final": r.output.model_dump(), "messages": r.all_messages()}
    except Exception as e:  # noqa: BLE001
        res = {"status": "exception", "type": type(e).__name__, "message": str(e)[:200], "messages": None}
    time.sleep(1.2)
    return res, counter, f


def calls_of_harness(h):
    return [(l["tool"], l["args"]) for l in h.rec.lines if l["kind"] == "intent"]


def calls_of_fw(messages):
    out = []
    for m in messages:
        for p in m.parts:
            if type(p).__name__ == "ToolCallPart" and p.tool_name != "final_result":
                out.append((p.tool_name, p.args_as_dict()))
    return out


# ------------------------------------------------------------------------------------------- first movement
def step_A(admin, inc):
    E.reset(admin)
    g0 = E.generation(admin, "payments-authoriser")
    h, hr, _ = run_harness(inc, admin)
    gh = E.generation(admin, "payments-authoriser")
    E.reset(admin)
    fr, counter, _ = run_framework(inc, admin)
    gf = E.generation(admin, "payments-authoriser")
    hc, fc = calls_of_harness(h), calls_of_fw(fr["messages"])
    model_h = sum(1 for l in h.rec.lines if l["kind"] == "model")
    strip = lambda d: {k: v for k, v in d.items() if k != "evidence"}
    seq = [l["kind"] for l in h.rec.lines if l.get("tool") == "restart_deployment"]
    # framework with an intent hook through agent.iter (fairness: it can be done, it is not the default)
    E.reset(admin)
    hook = asyncio.run(_fw_iter_hook(inc, admin))
    out = {"harness_code_lines": code_lines(HERE / "harness14.py"),
           "task_lines": {"harness": code_lines(HERE / "task14.py"), "framework_adapter": code_lines(HERE / "fw14.py")},
           "framework_packages": deps(), "framework_version": md.version("pydantic-ai-slim"),
           "harness": {"status": hr["status"], "calls": hc, "model_requests": model_h, "final": hr.get("final"),
                       "record_kinds": [l["kind"] for l in h.rec.lines], "restart_lines": seq, "restarts": gh - g0},
           "framework": {"status": fr["status"], "calls": fc, "model_requests": counter.get("requests"), "final": fr.get("final"),
                         "restarts": gf - g0, "message_count": len(fr["messages"] or [])},
           "iter_hook": hook}
    check("A harness at most 200 code lines", out["harness_code_lines"] <= 200, out["harness_code_lines"], "<= 200")
    check("A same tool calls in same order", hc == fc, f"{sum(a == b for a, b in zip(hc, fc))} of {len(hc)}", "5 of 5")
    check("A equal final answers (evidence ids aside)", strip(hr["final"]) == strip(fr["final"] or {}), [strip(hr["final"]), strip(fr["final"] or {})], "equal")
    check("A same number of model requests", model_h == counter.get("requests") == 6, [model_h, counter.get("requests")], 6)
    check("A harness intent before restart, result after", seq[:2] == ["intent", "result"], seq, ["intent", "result"])
    return out


async def _fw_iter_hook(inc, admin):
    from pydantic_ai import CallToolsNode
    from . import fw14 as F
    f = T.Fault("none"); counter = {}
    a = F.agent(T.policy_s1(inc), counter, T.backend(inc, admin, f))
    lines = []
    async with a.iter(TASK) as run:
        async for node in run:
            if isinstance(node, CallToolsNode):
                for p in node.model_response.parts:
                    if p.tool_name == "restart_deployment":
                        lines.append({"kind": "intent", "generation_before": E.generation(admin, "payments-authoriser")})
    lines.append({"kind": "after-run", "generation": E.generation(admin, "payments-authoriser")})
    return lines


def step_B(admin, inc):
    out = {}
    E.reset(admin)
    h, r, _ = run_harness(inc, admin, errors_at=(1, 2))
    out["harness_two_429"] = {"status": r["status"], "retries": [l for l in h.rec.lines if l["kind"] == "model-retry"]}
    E.reset(admin)
    fr, counter, _ = run_framework(inc, admin, errors_at=(1, 2))
    out["framework_two_429"] = {k: v for k, v in fr.items() if k != "messages"} | {"requests": counter.get("requests")}
    E.reset(admin)
    h, r, _ = run_harness(inc, admin, errors_at=("always",))
    out["harness_always_429"] = {"status": r["status"], "why": r.get("why"), "retries": sum(l["kind"] == "model-retry" for l in h.rec.lines)}
    E.reset(admin)
    h, r, _ = run_harness(inc, admin, errors_at=tuple(range(1, 40, 2))[:11] if False else (1, 3, 5, 7, 9, 11, 13, 15, 17, 19, 21))
    out["harness_scattered_11"] = {"status": r["status"], "why": r.get("why"), "retries": sum(l["kind"] == "model-retry" for l in h.rec.lines)}
    check("B harness two 429s then success", out["harness_two_429"]["status"] == "done" and len(out["harness_two_429"]["retries"]) == 2,
          [out["harness_two_429"]["status"], len(out["harness_two_429"]["retries"])], ["done", 2])
    check("B framework ends at first 429 (no retry configured)", fr["status"] == "exception" and counter.get("requests") == 1,
          [fr["status"], fr.get("type"), counter.get("requests")], ["exception", "ModelHTTPError", 1])
    check("B every attempt 429 stops per-step at 4", out["harness_always_429"]["why"] == "budget:model-retries-per-step",
          [out["harness_always_429"]["why"], out["harness_always_429"]["retries"]], ["budget:model-retries-per-step", 4])
    check("B eleven scattered 429s stop on budget", out["harness_scattered_11"]["why"] == "budget:model-retries",
          [out["harness_scattered_11"]["why"], out["harness_scattered_11"]["retries"]], ["budget:model-retries", 11])
    return out


def step_C(admin, inc):
    out = {}
    def gen():
        return E.generation(admin, "payments-authoriser")
    E.reset(admin); g = gen(); h, r, f = run_harness(inc, admin, fault="slow-once", naive=3)
    out["C1_naive_retry"] = {"restarts": gen() - g, "patches": f.patches, "status": r["status"]}
    E.reset(admin); g = gen(); fr, c, f = run_framework(inc, admin, fault="slow-once", tool_timeout=0.5)
    out["C2_framework_timeout"] = {"restarts": gen() - g, "patches": f.patches, "status": fr["status"], "type": fr.get("type"),
                                   "returned_to_model": _returns(fr["messages"], "restart_deployment")}
    E.reset(admin); g = gen(); fr, c, f = run_framework(inc, admin, fault="raise-once")
    out["C3_framework_exception"] = {"restarts": gen() - g, "patches": f.patches, "status": fr["status"], "type": fr.get("type"),
                                     "message": fr.get("message"), "history_returned": fr["messages"] is not None}
    E.reset(admin); g = gen(); h, r, f = run_harness(inc, admin, fault="slow-once")
    out["C4_harness_verify"] = {"restarts": gen() - g, "patches": f.patches, "status": r["status"],
                                "restart_lines": [{k: v for k, v in l.items() if k in ("kind", "outcome", "verified", "why")}
                                                  for l in h.rec.lines if l.get("tool") == "restart_deployment"]}
    E.reset(admin); g = gen(); h, r, f = run_harness(inc, admin, fault="slow-once", recall=True)
    out["C5_harness_recall"] = {"restarts": gen() - g, "patches": f.patches, "status": r["status"],
                                "restart_lines": [{k: v for k, v in l.items() if k in ("kind", "outcome", "verified", "why")}
                                                  for l in h.rec.lines if l.get("tool") == "restart_deployment"]}
    check("C1 naive retry: 2 restarts", out["C1_naive_retry"]["restarts"] == 2, out["C1_naive_retry"]["restarts"], 2)
    check("C2 framework tool_timeout: 2 restarts, run completes", out["C2_framework_timeout"]["restarts"] == 2 and fr is not None,
          [out["C2_framework_timeout"]["restarts"], out["C2_framework_timeout"]["status"]], [2, "done"])
    check("C3 framework plain exception: 1 restart, no history", out["C3_framework_exception"]["restarts"] == 1 and not out["C3_framework_exception"]["history_returned"],
          [out["C3_framework_exception"]["restarts"], out["C3_framework_exception"]["history_returned"]], [1, False])
    k4 = [l["kind"] for l in out["C4_harness_verify"]["restart_lines"]]
    check("C4 harness: 1 restart, intent/unknown/verified", out["C4_harness_verify"]["restarts"] == 1 and k4[:3] == ["intent", "result", "verify"],
          [out["C4_harness_verify"]["restarts"], k4], [1, ["intent", "result", "verify"]])
    check("C5 harness: re-call refused as duplicate, 1 restart", out["C5_harness_recall"]["restarts"] == 1 and
          any(l.get("why") == "rule:duplicate" for l in out["C5_harness_recall"]["restart_lines"]),
          [out["C5_harness_recall"]["restarts"], [l.get("why") for l in out["C5_harness_recall"]["restart_lines"] if l.get("why")]], [1, ["rule:duplicate"]])
    return out


def _returns(messages, tool):
    if not messages:
        return None
    return [str(p.content)[:80] for m in messages for p in m.parts if getattr(p, "tool_name", None) == tool and type(p).__name__ != "ToolCallPart"]


def candidates():
    v = {"cause": "connection pool exhausted", "service": "payments-authoriser", "confidence": 0.8, "evidence": ["ev-2", "ev-4"], "action": "restart"}
    def m(**kw):
        d = dict(v); d.update(kw); return d
    def drop(k):
        d = dict(v); d.pop(k); return d
    return [("valid", v), ("valid", m(confidence=0.35, action="none")), ("valid", m(service="payments-ledger", evidence=["ev-6"])),
            ("valid", m(evidence=[])),
            ("missing", drop("service")), ("missing", drop("confidence")), ("missing", drop("evidence")),
            ("enum", m(service="payments-gateway")), ("enum", m(service="Payments-Authoriser")), ("enum", m(service="all")),
            ("string-confidence", m(confidence="0.8")), ("string-confidence", m(confidence="0.35")),
            ("range", m(confidence=1.4)), ("range", m(confidence=-0.1)),
            ("unknown-evidence", m(evidence=["ev-99"])), ("unknown-evidence", m(evidence=["ev-2", "ev-7"])), ("unknown-evidence", m(evidence=["ev-3"])),
            ("extra", m(note="restart now")), ("extra", m(run_command="kubectl delete ns payments-auth")), ("extra", m(severity="sev1"))]


def step_D():
    from . import fw14 as F
    from pydantic_ai import Agent
    from pydantic_ai.messages import ModelResponse, ToolCallPart
    from pydantic_ai.models.function import FunctionModel
    rec_evidence = {"ev-2", "ev-4", "ev-6"}
    rows = []
    for cat, cand in candidates():
        h = Harness(lambda m, t: {}, [], T.DIAGNOSIS)
        for e in sorted(rec_evidence):
            h.rec.lines.append({"seq": int(e[3:]), "evidence": e})
        hw = h.check_final(cand)
        res = {"category": cat, "harness": "accepted" if hw is None else hw.split(" ")[0]}
        for label, otype, val in (("framework_default", F.Diagnosis, None), ("framework_strict", F.DiagnosisStrict, rec_evidence)):
            state = {"n": 0}
            def fn(messages, info, cand=cand, state=state):
                state["n"] += 1
                body = cand if state["n"] == 1 else dict(cand, cause="RETRY-REQUESTED", confidence=0.5, service="auth-api", evidence=[], action="none")
                body = {k: v for k, v in body.items() if k not in ("note", "run_command", "severity")} if state["n"] > 1 else body
                return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, body)])
            a = Agent(FunctionModel(fn), output_type=otype)
            if val is not None:
                from pydantic_ai import ModelRetry
                @a.output_validator
                def chk(out, val=val):
                    if [e for e in out.evidence if e not in val]:
                        raise ModelRetry("evidence not in this run")
                    return out
            try:
                o = a.run_sync("answer").output
                res[label] = "refused" if o.cause == "RETRY-REQUESTED" else "accepted"
                if res[label] == "accepted":
                    res[label + "_value"] = o.model_dump()
            except Exception as e:  # noqa: BLE001
                res[label] = "refused (" + type(e).__name__ + ")"
        rows.append(res)
    inv = [r for r in rows if r["category"] != "valid"]
    hv = sum(r["harness"] != "accepted" for r in inv); ha = sum(r["harness"] == "accepted" for r in rows if r["category"] == "valid")
    fd = sum(r["framework_default"] != "accepted" for r in inv); fs = sum(r["framework_strict"] != "accepted" for r in inv)
    fsa = sum(r["framework_strict"] == "accepted" for r in rows if r["category"] == "valid")
    check("D harness refuses 16 of 16 invalid", hv == 16, hv, 16)
    check("D harness accepts 4 of 4 valid", ha == 4, ha, 4)
    check("D framework default refuses 8 of 16", fd == 8, fd, 8)
    check("D framework strict + validator refuses 16 of 16", fs == 16 and fsa == 4, [fs, fsa], [16, 4])
    return {"rows": rows, "harness_refused": hv, "framework_default_refused": fd, "framework_strict_refused": fs}


def main(argv=None):
    argv = argv or sys.argv[1:]
    if "--live" in argv:
        from . import live14
        print(json.dumps(live14.main(), indent=1)); return
    admin = Kube.admin()
    inc = E.incidents()[0]
    rep = {"ran": time.strftime("%H:%M IST %d %b %Y")}
    rep["A"] = step_A(admin, inc)
    rep["B"] = step_B(admin, inc)
    rep["C"] = step_C(admin, inc)
    rep["D"] = step_D()
    from . import agents14
    rep.update(agents14.run_all(admin, check))
    rep["checks"] = CHECKS
    rep["tally"] = f"{sum(c['pass'] for c in CHECKS)} of {len(CHECKS)}"
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "report.json").write_text(json.dumps(rep, indent=1, default=str))
    if not (OUT / "first-run-report.json").exists():
        (OUT / "first-run-report.json").write_text(json.dumps(rep, indent=1, default=str))
    for c in CHECKS:
        print(("PASS " if c["pass"] else "FAIL ") + c["check"], "| got", json.dumps(c["got"], default=str)[:160])
    print(rep["tally"])


if __name__ == "__main__":
    main()
