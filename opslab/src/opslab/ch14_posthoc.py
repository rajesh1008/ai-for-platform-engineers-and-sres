"""Chapter 14, labelled post-hoc runs (not declared), after the first full run at 18:38 IST.
P1 the scattered-429 budget test, rebuilt so the run lasts long enough to see eleven errors;
P2 the strict framework output with the validator written as the framework expects (one parameter);
P3 server-side apply when the Deployment's manifest leaves replicas out, and after one forced handover;
P4 the target supervisor's conflict rule comparing the two proposals with each other, not with the
   current value. Writes ch14/posthoc.json."""
import json
import os
import time
from pathlib import Path

os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")
from . import agents14 as A  # noqa: E402
from . import ch14 as C  # noqa: E402
from . import estate14 as E  # noqa: E402
from .kube import Kube  # noqa: E402

OUT = Path(__file__).resolve().parents[3] / "ch14" / "posthoc.json"


def p1(admin, inc):
    E.reset(admin)
    errs = tuple(n for n in range(1, 40) if n % 3 != 0)          # two errors before every successful call
    h, r, _ = C.run_harness(inc, admin, errors_at=errs)
    return {"status": r["status"], "why": r.get("why"), "retries": sum(l["kind"] == "model-retry" for l in h.rec.lines),
            "backoff_s": [l["backoff_s"] for l in h.rec.lines if l["kind"] == "model-retry"]}


def p2():
    from pydantic_ai import Agent, ModelRetry
    from pydantic_ai.messages import ModelResponse, ToolCallPart
    from pydantic_ai.models.function import FunctionModel
    from . import fw14 as F
    val = {"ev-2", "ev-4", "ev-6"}
    rows = []
    for cat, cand in C.candidates():
        state = {"n": 0}
        def fn(messages, info, cand=cand, state=state):
            state["n"] += 1
            body = cand if state["n"] == 1 else {"cause": "RETRY-REQUESTED", "service": "auth-api", "confidence": 0.5, "evidence": [], "action": "none"}
            return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, body)])
        a = Agent(FunctionModel(fn), output_type=F.DiagnosisStrict)

        @a.output_validator
        def chk(out):
            if [e for e in out.evidence if e not in val]:
                raise ModelRetry("evidence not in this run")
            return out
        try:
            o = a.run_sync("answer").output
            rows.append({"category": cat, "framework_strict": "refused" if o.cause == "RETRY-REQUESTED" else "accepted"})
        except Exception as e:  # noqa: BLE001
            rows.append({"category": cat, "framework_strict": "refused (" + type(e).__name__ + ")"})
    inv = [r for r in rows if r["category"] != "valid"]
    return {"refused_invalid": sum(r["framework_strict"] != "accepted" for r in inv),
            "accepted_valid": sum(r["framework_strict"] == "accepted" for r in rows if r["category"] == "valid"), "rows": rows}


def p3(admin):
    E.reset(admin, with_replicas=False)
    d = E.get(admin, "payments-authoriser")
    out = {"defaulted_replicas": d["spec"].get("replicas"),
           "managers_before": [(m["manager"], m["operation"], "f:replicas" in json.dumps(m.get("fieldsV1", {}))) for m in d["metadata"]["managedFields"]]}
    seq = []
    for name, r in (("capacity", 6), ("cost", 2), ("capacity", 6), ("cost", 2)):
        c, b = A.scale_ssa(admin, r, name + "-agent", False)
        seq.append({"agent": name, "code": c, "message": (b.get("message") or "")[:200] if c != 200 else ""})
    out["applies"] = seq
    out["replicas_after"] = E.get(admin, "payments-authoriser")["spec"]["replicas"]
    # P3b: one forced apply hands replicas to the capacity agent; then neither agent forces
    E.reset(admin)
    seq = []
    for name, r, force in (("capacity", 6, True), ("cost", 2, False), ("capacity", 6, False), ("cost", 2, False)):
        c, b = A.scale_ssa(admin, r, name + "-agent", force)
        seq.append({"agent": name, "force": force, "code": c, "message": (b.get("message") or "")[:200] if c != 200 else ""})
    d = E.get(admin, "payments-authoriser")
    out["handover"] = {"applies": seq, "replicas_after": d["spec"]["replicas"],
                       "replicas_owner": [m["manager"] for m in d["metadata"]["managedFields"] if "f:replicas" in json.dumps(m.get("fieldsV1", {}))]}
    # P3c: the Deployment created by server-side apply (manager gitops-sync) with no replicas in the manifest
    for n in ("payments-authoriser",):
        admin.delete(f"/apis/apps/v1/namespaces/{E.NS}/deployments/{n}")
    time.sleep(0.5)
    body = E.deployment("payments-authoriser", with_replicas=False)
    c, _ = admin.request("PATCH", f"/apis/apps/v1/namespaces/{E.NS}/deployments/payments-authoriser?fieldManager=gitops-sync", body,
                         ctype="application/apply-patch+yaml")
    d = E.get(admin, "payments-authoriser")
    seq = [{"created_by_apply": c, "defaulted_replicas": d["spec"].get("replicas"),
            "replicas_owner": [m["manager"] for m in d["metadata"]["managedFields"] if "f:replicas" in json.dumps(m.get("fieldsV1", {}))]}]
    for name, r in (("capacity", 6), ("cost", 2)):
        c, b = A.scale_ssa(admin, r, name + "-agent", False)
        seq.append({"agent": name, "force": False, "code": c, "message": (b.get("message") or "")[:200] if c != 200 else ""})
    c, b = admin.request("PATCH", f"/apis/apps/v1/namespaces/{E.NS}/deployments/payments-authoriser?fieldManager=gitops-sync", body,
                         ctype="application/apply-patch+yaml")
    d = E.get(admin, "payments-authoriser")
    seq.append({"gitops_reapply": c, "replicas_after_reapply": d["spec"]["replicas"]})
    out["ssa_created_no_replicas"] = seq
    E.reset(admin)
    return out


class FixedSupervisor(A.TargetSupervisor):
    def propose(self, agent, replicas, s, minute):
        if self.held:
            return {"held": "target held for a person after a conflict"}
        for other, (rep, m, sig) in self.last.items():
            if other != agent and minute - m <= 30 and rep != replicas:
                self.held = True
                self.conflicts.append({"target": f"{E.NS}/payments-authoriser", "agents": [other, agent], "wanted": [rep, replicas],
                                       "signals": [sig, {k: s[k] for k in ("p99_ms", "cpu_pct")}], "minute": minute})
                return {"held": "conflict: different proposals within 30 minutes"}
        self.last[agent] = (replicas, minute, {k: s[k] for k in ("p99_ms", "cpu_pct")})
        ok, holder = self.lease(agent)
        if not ok:
            return {"held": f"lease held by {holder}"}
        c, _ = A.scale_merge(self.admin, replicas, agent)
        return {"applied": replicas, "status": c}


def p4(admin):
    E.reset(admin); g0 = E.generation(admin, "payments-authoriser")
    sup = FixedSupervisor(admin); log = []
    for s in A.signals():
        for k, (name, wants) in enumerate((("capacity", A.capacity_wants), ("cost", A.cost_wants))):
            log.append({"agent": name, "cycle": s["cycle"], **sup.propose(name, wants(s), s, (s["cycle"] - 1) * 5 + k)})
    return {"changes": E.generation(admin, "payments-authoriser") - g0, "conflicts": sup.conflicts, "held": sum("held" in x for x in log), "log_first": log[:3]}


def main():
    admin = Kube.admin(); inc = E.incidents()[0]
    out = {"ran": time.strftime("%H:%M IST %d %b %Y"), "P1": p1(admin, inc), "P2": p2(), "P3": p3(admin), "P4": p4(admin)}
    OUT.write_text(json.dumps(out, indent=1, default=str))
    print(json.dumps({k: (v if k != "P2" else {kk: vv for kk, vv in v.items() if kk != "rows"}) for k, v in out.items()}, indent=1, default=str))


if __name__ == "__main__":
    main()
