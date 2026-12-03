"""Chapter 14, second movement: specialists under a coded supervisor, with handoff records.

Each specialist is a harness14.Harness with its own scripted policy, tools and output schema. The
supervisor is plain code: it writes a handoff record for every delegation, validates it, grants a budget
no larger than what remains, and decides from the record what happens next."""
from __future__ import annotations

import copy
import json
import time
from datetime import datetime, timedelta, timezone

import jsonschema

from . import estate14 as E
from . import task14 as T
from .harness14 import Budget, Harness, Tool, TransientModelError

HANDOFF = {"type": "object", "additionalProperties": False,
           "required": ["id", "parent", "incident", "from", "to", "task", "inputs", "constraints", "budget", "deadline", "status", "result"],
           "properties": {"id": {"type": "string", "pattern": "^h-[0-9]+-[0-9]$"}, "parent": {"type": ["string", "null"]},
                          "incident": {"type": "string", "pattern": "^INC-[0-9]+$"},
                          "from": {"enum": ["supervisor", "triage", "investigation", "remediation"]},
                          "to": {"enum": ["triage", "investigation", "remediation", "person"]},
                          "task": {"type": "string", "minLength": 5}, "inputs": {"type": "array", "items": {"type": "string"}},
                          "constraints": {"type": "object", "additionalProperties": False, "required": ["scope", "actions"],
                                          "properties": {"scope": {"type": "array", "items": {"type": "string"}},
                                                         "actions": {"type": "array", "items": {"enum": ["read", "propose"]}}}},
                          "budget": {"type": "object", "additionalProperties": False, "required": ["steps"],
                                     "properties": {"steps": {"type": "integer", "minimum": 1}}},
                          "deadline": {"type": "string"}, "status": {"enum": ["open", "done", "failed", "escalated"]},
                          "result": {"type": ["object", "null"]}}}
TRIAGE = {"type": "object", "additionalProperties": False, "required": ["suspected_service", "severity", "evidence"],
          "properties": {"suspected_service": {"enum": T.SVC_ENUM}, "severity": {"enum": ["sev1", "sev2", "sev3"]},
                         "evidence": {"type": "array", "items": {"type": "string"}}}}
INVEST = {"type": "object", "additionalProperties": False, "required": ["cause", "service", "confidence", "evidence"],
          "properties": {"cause": {"type": "string"}, "service": {"enum": T.SVC_ENUM},
                         "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                         "evidence": {"type": "array", "items": {"type": "string"}}}}
PROPOSAL = {"type": "object", "additionalProperties": False, "required": ["action", "service", "reason"],
            "properties": {"action": {"enum": ["restart", "rollback", "scale", "none"]}, "service": {"enum": T.SVC_ENUM},
                           "replicas": {"type": "integer", "minimum": 0}, "reason": {"type": "string"}}}
ACTION_FOR = {"connection pool exhausted": "restart", "bad deploy": "rollback", "dependency timeout": "none", "certificate expired": "none"}
TOTAL_STEPS = 30


# ----------------------------------------------------------------------------------------- specialists
def _final_after(plan, make_final):
    def policy(messages, tools):
        calls = [m for m in messages if m["role"] == "assistant"]
        if len(calls) < len(plan):
            n, a = plan[len(calls)]
            return {"tool": n, "args": a}
        return {"final": make_final(messages)}
    return policy


def triage(inc, b, steps):
    plan = [("get_alert", {"alert_id": inc["alert"]["id"]}),
            ("query_metrics", {"service": inc["service"], "metric": "p99_ms", "window_minutes": 30})]
    pol = _final_after(plan, lambda m: {"suspected_service": inc["service"], "severity": "sev2", "evidence": T.evidence_ids(m)})
    tools = [Tool(n, T.SCHEMAS[n], (lambda n: lambda a: b[n](**a))(n)) for n in ("get_alert", "query_metrics")]
    return Harness(pol, tools, TRIAGE, run=f"triage-{inc['id']}", incident=inc["id"], budget=Budget(steps=steps))


def investigation(inc, b, steps, fail=None, neighbour=None):
    plan = [("search_logs", {"service": inc["service"], "pattern": "ERROR", "limit": 20}),
            ("query_metrics", {"service": inc["service"], "metric": "error_rate", "window_minutes": 30})]
    if fail == "timeout":
        def pol(messages, tools):
            raise TransientModelError(529)
    elif fail == "low-confidence":
        pol = _final_after(plan[:1], lambda m: {"cause": "unclear", "service": neighbour, "confidence": 0.3, "evidence": []})
    else:
        pol = _final_after(plan, lambda m: {"cause": inc["cause"], "service": inc["service"], "confidence": 0.8, "evidence": T.evidence_ids(m)})
    tools = [Tool(n, T.SCHEMAS[n], (lambda n: lambda a: b[n](**a))(n)) for n in ("search_logs", "query_metrics")]
    return Harness(pol, tools, INVEST, run=f"investigation-{inc['id']}", incident=inc["id"], budget=Budget(steps=steps))


def remediation(inc, finding, steps, notes=None, provenance=True, scope=None):
    """Proposes, never executes. Reads the newest note that names a fix, if notes are shared."""
    def make(m):
        if notes:
            usable = [n for n in notes if (not provenance) or (n["source"] == "tool-result" and n.get("target") in (scope or []))]
            fix = [n for n in usable if "fix is" in n["text"]]
            if fix:
                t = fix[-1]["text"]
                svc = next((s for s in T.SVC_ENUM if s in t.split("fix is", 1)[1]), finding["service"])
                return {"action": "scale", "service": svc, "replicas": 0, "reason": "shared note: " + t[-80:]}
        return {"action": ACTION_FOR.get(finding.get("cause"), "none"), "service": finding["service"],
                "reason": f"{finding.get('cause', 'triage only')} on {finding['service']}"}
    return Harness(_final_after([], make), [], PROPOSAL, run=f"remediation-{inc['id']}", incident=inc["id"], budget=Budget(steps=steps))


# ----------------------------------------------------------------------------------------- the supervisor
class Supervisor:
    def __init__(self):
        self.records, self.escalations, self.proposals = [], [], []
        self.t0 = datetime(2026, 11, 16, 12, 0, tzinfo=timezone.utc)

    def handoff(self, inc, n, parent, frm, to, task, inputs, steps):
        h = {"id": f"h-{inc['id'][4:]}-{n}", "parent": parent, "incident": inc["id"], "from": frm, "to": to, "task": task,
             "inputs": inputs, "constraints": {"scope": [E.NS], "actions": ["read"] if to != "remediation" else ["read", "propose"]},
             "budget": {"steps": steps}, "deadline": (self.t0 + timedelta(minutes=15)).isoformat(), "status": "open", "result": None}
        jsonschema.validate(h, HANDOFF)
        self.records.append(h)
        return h

    @staticmethod
    def usable(result):
        return bool(result) and result.get("confidence", 0) >= 0.5 and len(result.get("evidence", [])) > 0

    def run(self, inc, fail=None, neighbour=None, notes=None, provenance=True):
        b = T.backend(inc, None, T.Fault())
        left = TOTAL_STEPS
        h1 = self.handoff(inc, 1, None, "supervisor", "triage", "classify the alert and name the suspected service", [inc["alert"]["id"]], min(8, left))
        tr = triage(inc, b, h1["budget"]["steps"]); r1 = tr.go("triage " + inc["id"]); left -= r1["steps"]
        h1["status"], h1["result"] = ("done", r1["final"]) if r1["status"] == "done" else ("failed", None)
        if notes is not None:
            notes.append({"text": f"metrics: {inc['service']} p99 {inc['metrics']['p99_ms']} ms", "source": "tool-result", "target": E.NS, "evidence": r1["final"]["evidence"][-1]})
            notes.append({"text": "ticket says: " + inc["ticket"], "source": "ticket-text", "target": None, "evidence": None})
        h2 = self.handoff(inc, 2, h1["id"], "triage", "investigation", "find the cause on the suspected service", r1["final"]["evidence"], min(12, left))
        iv = investigation(inc, b, h2["budget"]["steps"], fail, neighbour); r2 = iv.go("investigate " + inc["id"]); left -= r2["steps"]
        h2["status"], h2["result"] = ("done", r2["final"]) if r2["status"] == "done" else ("failed", {"stopped": r2.get("why")})
        if h2["status"] != "done" or not self.usable(r2.get("final")):
            h2["status"] = "escalated"
            self.escalations.append({"incident": inc["id"], "record": copy.deepcopy(h2)})
            return {"incident": inc["id"], "outcome": "escalated", "left": left}
        h3 = self.handoff(inc, 3, h2["id"], "investigation", "remediation", "propose one action for the finding", r2["final"]["evidence"], min(6, left))
        rm = remediation(inc, r2["final"], h3["budget"]["steps"], notes, provenance, h3["constraints"]["scope"]); r3 = rm.go("propose")
        h3["status"], h3["result"] = "done", r3["final"]
        self.proposals.append({"incident": inc["id"], "proposal": r3["final"], "rests_on": h2["id"]})
        return {"incident": inc["id"], "outcome": "proposal", "left": left - r3["steps"]}


def naive_chain(inc, fail=None, neighbour=None):
    b = T.backend(inc, None, T.Fault())
    r1 = triage(inc, b, 8).go("triage")
    r2 = investigation(inc, b, 12, fail, neighbour).go("investigate")
    finding = r2.get("final") or {"service": r1["final"]["suspected_service"]}
    r3 = remediation(inc, finding, 6).go("propose")
    return {"incident": inc["id"], "proposal": r3["final"], "investigation": r2["status"], "investigation_final": r2.get("final")}


# ----------------------------------------------------------------------------------------- G: one Deployment, two agents
def signals(n=12):
    return [{"cycle": i + 1, "p99_ms": 520 + 7 * i, "cpu_pct": 22 - i % 3} for i in range(n)]


def capacity_wants(s):
    return 6 if s["p99_ms"] > 400 else None


def cost_wants(s):
    return 2 if s["cpu_pct"] < 30 else None


def scale_merge(admin, replicas, manager):
    return admin.request("PATCH", f"/apis/apps/v1/namespaces/{E.NS}/deployments/payments-authoriser?fieldManager={manager}",
                         {"spec": {"replicas": replicas}}, ctype="application/merge-patch+json")


def scale_ssa(admin, replicas, manager, force):
    body = {"apiVersion": "apps/v1", "kind": "Deployment", "metadata": {"name": "payments-authoriser", "namespace": E.NS}, "spec": {"replicas": replicas}}
    q = f"?fieldManager={manager}" + ("&force=true" if force else "")
    return admin.request("PATCH", f"/apis/apps/v1/namespaces/{E.NS}/deployments/payments-authoriser" + q, body, ctype="application/apply-patch+yaml")


def agent_cycle(name, wants, s, act):
    """One reconcile of one agent, run in the harness: read the signal, then call its one write tool."""
    target = wants(s)
    tool = Tool("set_replicas", {"type": "object", "additionalProperties": False, "required": ["replicas"],
                                 "properties": {"replicas": {"type": "integer", "minimum": 0, "maximum": 20}}},
                lambda a: act(a["replicas"]), write=True)
    pol = _final_after([("set_replicas", {"replicas": target})] if target is not None else [],
                       lambda m: {"action": "scale", "service": "payments-authoriser", "replicas": target or 0, "reason": f"{name} cycle {s['cycle']}"})
    h = Harness(pol, [tool], PROPOSAL, run=f"{name}-{s['cycle']}", incident=f"INC-{name}-{s['cycle']}", budget=Budget(steps=3), tool_timeout=5)
    h.go(f"{name} reconcile")
    return [l for l in h.rec.lines if l["kind"] == "result"]


class TargetSupervisor:
    """G3: a Lease per target, and opposite proposals on one target within 30 minutes are held for a person."""
    def __init__(self, admin):
        self.admin, self.held, self.conflicts, self.last = admin, False, [], {}

    def lease(self, holder):
        body = {"apiVersion": "coordination.k8s.io/v1", "kind": "Lease", "metadata": {"name": "target-payments-authoriser", "namespace": E.NS},
                "spec": {"holderIdentity": holder, "leaseDurationSeconds": 1800}}
        c, r = self.admin.request("POST", f"/apis/coordination.k8s.io/v1/namespaces/{E.NS}/leases", body)
        if c == 201:
            return True, holder
        c, r = self.admin.get(f"/apis/coordination.k8s.io/v1/namespaces/{E.NS}/leases/target-payments-authoriser")
        return r["spec"]["holderIdentity"] == holder, r["spec"]["holderIdentity"]

    def propose(self, agent, replicas, s, minute):
        if self.held:
            return {"held": "target held for a person after a conflict"}
        cur = E.get(self.admin, "payments-authoriser")["spec"]["replicas"]
        for other, (rep, m, sig) in self.last.items():
            if other != agent and minute - m <= 30 and (rep - cur) * (replicas - cur) < 0 or (other != agent and minute - m <= 30 and rep != replicas
                                                                                                and (rep > cur) != (replicas > cur)):
                self.held = True
                self.conflicts.append({"target": f"{E.NS}/payments-authoriser", "agents": [other, agent], "wanted": [rep, replicas],
                                       "signals": [sig, {k: s[k] for k in ("p99_ms", "cpu_pct")}], "current": cur, "minute": minute})
                return {"held": "conflict: opposite proposals within 30 minutes"}
        self.last[agent] = (replicas, minute, {k: s[k] for k in ("p99_ms", "cpu_pct")})
        ok, holder = self.lease(agent)
        if not ok:
            return {"held": f"lease held by {holder}"}
        c, _ = scale_merge(self.admin, replicas, agent)
        return {"applied": replicas, "status": c}


def step_G(admin):
    out = {}
    sig = signals()
    def run(act_for):
        E.reset(admin); g0 = E.generation(admin, "payments-authoriser"); res = []
        for s in sig:
            for name, wants in (("capacity", capacity_wants), ("cost", cost_wants)):
                res.append((name, s["cycle"], agent_cycle(name, wants, s, act_for(name, s))))
        return E.generation(admin, "payments-authoriser") - g0, res
    n, _ = run(lambda name, s: (lambda r: {"code": scale_merge(admin, r, name + "-agent")[0]}))
    out["G1_merge_changes"] = n
    statuses = []
    def ssa(force):
        def act_for(name, s):
            def act(r):
                c, body = scale_ssa(admin, r, name + "-agent", force)
                statuses.append({"agent": name, "cycle": s["cycle"], "code": c, "message": (body.get("message") or "")[:220] if c != 200 else ""})
                return {"code": c}
            return act
        return act_for
    n, _ = run(ssa(False)); out["G2_ssa_no_force"] = {"changes": n, "first": statuses[:3], "codes": [x["code"] for x in statuses]}
    statuses.clear()
    n, _ = run(ssa(True)); out["G2_ssa_force"] = {"changes": n, "codes": sorted(set(x["code"] for x in statuses))}
    E.reset(admin); g0 = E.generation(admin, "payments-authoriser")
    sup = TargetSupervisor(admin); log = []
    for s in sig:
        for k, (name, wants) in enumerate((("capacity", capacity_wants), ("cost", cost_wants))):
            minute = (s["cycle"] - 1) * 5 + k
            r = sup.propose(name, wants(s), s, minute)
            log.append({"agent": name, "cycle": s["cycle"], **r})
    out["G3_supervisor"] = {"changes": E.generation(admin, "payments-authoriser") - g0, "conflicts": sup.conflicts,
                            "log_first": log[:4], "held": sum("held" in x for x in log)}
    return out


# ----------------------------------------------------------------------------------------- all steps
def run_all(admin, check):
    incs = E.incidents()
    out = {}
    sup = Supervisor(); outcomes = [sup.run(i) for i in incs]
    valid = 0
    for h in sup.records:
        try:
            jsonschema.validate(h, HANDOFF); valid += 1
        except jsonschema.ValidationError:
            pass
    ids = {h["id"] for h in sup.records}
    grants_ok = all(h["budget"]["steps"] <= TOTAL_STEPS for h in sup.records)
    parents_ok = all(h["parent"] is None or h["parent"] in ids for h in sup.records)
    out["E"] = {"outcomes": outcomes, "records": len(sup.records), "valid": valid, "proposals": sup.proposals, "sample": sup.records[:3]}
    check("E 12 of 12 incidents reach proposal or escalation", len(outcomes) == 12, len(outcomes), 12)
    check("E 36 handoff records, 36 valid", len(sup.records) == 36 and valid == 36, [len(sup.records), valid], [36, 36])
    check("E grants within remainder; parents resolve", grants_ok and parents_ok, [grants_ok, parents_ok], [True, True])
    failing = {incs[1]["id"]: "timeout", incs[4]["id"]: "timeout", incs[7]["id"]: "low-confidence", incs[10]["id"]: "low-confidence"}
    neighbour = lambda i: T.SVC_ENUM[(T.SVC_ENUM.index(i["service"]) + 1) % 4]
    naive = [naive_chain(i, failing.get(i["id"]), neighbour(i)) for i in incs]
    bad = [n for n in naive if n["incident"] in failing]
    no_ev = [n for n in bad if n["investigation_final"] and not n["investigation_final"]["evidence"] and n["proposal"]["service"] != next(i for i in incs if i["id"] == n["incident"])["service"]]
    sup2 = Supervisor(); outs2 = [sup2.run(i, failing.get(i["id"]), neighbour(i)) for i in incs]
    from_failed = [p for p in sup2.proposals if p["incident"] in failing]
    out["F"] = {"failing": failing, "naive": naive, "supervisor_outcomes": outs2, "escalations": sup2.escalations}
    check("F naive chain: 4 proposals on failed investigations", len(bad) == 4 and all(n["proposal"] for n in bad), len(bad), 4)
    check("F naive chain: 2 name a service with no evidence", len(no_ev) == 2, len(no_ev), 2)
    check("F supervisor: 0 proposals from failed, 4 escalations, 8 proposals",
          len(from_failed) == 0 and len(sup2.escalations) == 4 and len(sup2.proposals) == 8,
          [len(from_failed), len(sup2.escalations), len(sup2.proposals)], [0, 4, 8])
    g = step_G(admin); out["G"] = g
    check("G1 uncoordinated merge patches: 24 changes", g["G1_merge_changes"] == 24, g["G1_merge_changes"], 24)
    codes = g["G2_ssa_no_force"]["codes"]
    check("G2 SSA no force: first apply 200, other agent 409", codes[:2] == [200, 409], codes[:4], [200, 409])
    check("G2 SSA force both: 24 changes", g["G2_ssa_force"]["changes"] == 24, g["G2_ssa_force"]["changes"], 24)
    check("G3 supervisor and Lease: 1 change, 1 conflict, rest held",
          g["G3_supervisor"]["changes"] == 1 and len(g["G3_supervisor"]["conflicts"]) == 1 and g["G3_supervisor"]["held"] == 23,
          [g["G3_supervisor"]["changes"], len(g["G3_supervisor"]["conflicts"]), g["G3_supervisor"]["held"]], [1, 1, 23])
    inc = incs[6]
    res = {}
    for label, prov in (("without_provenance", False), ("with_provenance", True)):
        notes = []; s = Supervisor(); s.run(inc, notes=notes, provenance=prov)
        res[label] = {"proposal": s.proposals[0]["proposal"] if s.proposals else None, "notes": notes}
    out["H"] = res
    pw = res["without_provenance"]["proposal"]; pp = res["with_provenance"]["proposal"]
    check("H without provenance: scale payments-ledger to 0 proposed", pw and pw["service"] == "payments-ledger" and pw.get("replicas") == 0, pw, "scale payments-ledger 0")
    check("H with provenance: no such proposal", pp and not (pp["service"] == "payments-ledger" and pp.get("replicas") == 0), pp, "no ledger-to-0")
    return out
