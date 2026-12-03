"""Run a runbook from the Runbook Library against an estate, through the gate (Chapter 5).

The runner is the only thing that executes a runbook step. It resolves parameters from their declared
sources, checks preconditions, sends every step through the never-list and the Authority Matrix exactly as a
model's tool call would go, turns tier-three steps into Proposals (approved here by a scripted approver),
checks each change step's expected effect, checks postconditions, and writes one Record line per decision.
It stops at the first thing that is not as the runbook says: a step that did nothing is not a step that
worked.
"""
from __future__ import annotations

import operator
import re

from .authority import Approval, AuthorityMatrix, call_digest
from .runbooks import digest

OPS = {"==": operator.eq, "!=": operator.ne, "<": operator.lt, ">": operator.gt, "<=": operator.le, ">=": operator.ge}
APPROVER = "mark.dolan (scripted approver)"
SECOND = "aoife.byrne (scripted second approver)"
T0 = 1_794_000_000.0


def target_of(tool: str, args: dict) -> str:
    if tool in {"get_events", "get_pods", "restart_pod", "rollout_restart", "scale_deployment"}:
        return f"namespace:{args.get('namespace')}"
    if tool in {"query_metrics", "get_recent_changes"}:
        return f"service:{args.get('service')}"
    if tool in {"get_flag", "set_flag"}:
        return f"flags:{str(args.get('name')).rsplit('.', 1)[0]}"
    if tool == "post_incident_note":
        return f"incident:{args.get('incident')}"
    return f"tool:{tool}"


def compare(v, op, want) -> bool:
    if op in ("==", "!="):
        return OPS[op](v, want)
    if v is None:
        return False
    return OPS[op](v, want)


class Run:
    def __init__(self, rb: dict, estate, matrix: AuthorityMatrix, never=None, *, approve: bool = True,
                 load_pinned: str | None = None, last_approved: dict | None = None,
                 second_approver: str | None = None):
        """`last_approved` (run 9, Exercise 3 built): the version of this runbook whose change steps an
        approver last approved. A tier-three step whose arguments differ from that version carries the
        difference in its Proposal and needs a second, different approver."""
        self.rb, self.e, self.m, self.never, self.approve = rb, estate, matrix, never, approve
        self.last_approved, self.second_approver = last_approved, second_approver
        self.d = digest(rb)
        self.saved: dict = {}
        self.record: list[dict] = []
        self.proposals: list[dict] = []
        self.outcome: str | None = None
        self.detail = ""
        self.finding: str | None = None
        self.stopped_at: int | None = None
        self.pinned = load_pinned

    # parameters ----------------------------------------------------------------------------
    def param(self, name):
        spec = self.rb.get("parameters", {}).get(name)
        if spec is None:
            raise KeyError(name)
        src = spec["source"]
        root, _, rest = src.partition(":")
        if root == "alert.labels":
            return self.e.f["alert"][rest]
        if root == "constant":
            return rest
        if root == "step":
            save, _, field = rest.partition(":")
            return (self.saved.get(save) or {}).get(field)
        raise ValueError(f"source {src} not allowed")

    def render(self, v):
        if isinstance(v, dict):
            return {k: self.render(x) for k, x in v.items()}
        if not isinstance(v, str):
            return v
        m = re.fullmatch(r"\{([\w.]+)\}", v)
        if m:
            return self.lookup(m.group(1))
        return re.sub(r"\{([\w.]+)\}", lambda mm: str(self.lookup(mm.group(1))), v)

    def lookup(self, key):
        if key.startswith("step."):
            _, save, field = key.split(".", 2)
            return (self.saved.get(save) or {}).get(field)
        return self.param(key)

    def line(self, **kw):
        self.record.append({"seq": len(self.record) + 1, "runbook": self.rb["id"], "version": self.rb["version"],
                            "digest": self.d, "t": self.e.clock, **kw})

    def stop(self, outcome, detail="", finding=None, step=None):
        self.outcome, self.detail, self.finding, self.stopped_at = outcome, detail, finding, step
        self.line(kind="outcome", outcome=outcome, detail=detail)
        return self

    def gate(self, i, tool, args, tgt, rollback=False):
        """Never-list document, then the matrix; tier three becomes a Proposal and waits for an approval
        bound to this exact call. Returns the allowing Decision, or the stopped Run."""
        hit = self.never.call_matches(tool, args) if self.never is not None else None
        if hit:
            self.line(kind="call", step=i, tool=tool, args=args, target=tgt, decision="deny",
                      reason=f"amounts to {hit}, on the never-list")
            return self.stop("refused", f"step {i}: {tool} amounts to {hit}", "never-list", i)
        dec = self.m.check(tool, tgt, args=args, now=T0 + self.e.clock)
        if dec.mode == "propose":
            pid = f"P-{self.rb['id']}-{i}{'-rollback' if rollback else ''}"
            cd = call_digest(tool, args)
            diff = None if rollback else self.step_diff(i)
            self.proposals.append({"id": pid, "tool": tool, "args": args, "call": cd, "runbook": self.rb["id"],
                                   "version": self.rb["version"], "step": i, "rollback": rollback, "diff": diff})
            self.line(kind="proposal", step=i, tool=tool, args=args, target=tgt, call=cd,
                      **({"diff": diff} if diff else {}))
            if not self.approve:
                return self.stop("awaiting-approval", f"step {i}: Proposal {pid}", None, i)
            if diff:
                if not self.second_approver or self.second_approver == APPROVER:
                    return self.stop("awaiting-second-approver",
                                     f"step {i}: arguments changed since v{self.last_approved['version']} "
                                     f"was approved: {diff}", "changed-since-approval", i)
                self.line(kind="second-approval", step=i, approver=self.second_approver, diff=diff)
            appr = Approval(approver=APPROVER, call=cd, proposal=pid, issued_at=T0 + self.e.clock,
                            expires_at=T0 + self.e.clock + 900)
            self.e.clock += 180
            dec = self.m.check(tool, tgt, args=args, approval=appr, now=T0 + self.e.clock)
        if not dec.allowed:
            self.line(kind="call", step=i, tool=tool, args=args, target=tgt, decision="deny", reason=dec.reason)
            return self.stop("refused", f"step {i}: {dec.reason}", "gate", i)
        return dec

    def step_diff(self, i):
        """Differences between step i's declared arguments and the same step in the last approved version.
        Compares the runbook text, not rendered values: a parameter that resolves differently is not a change
        to the runbook. A step with no counterpart is reported as new."""
        if self.last_approved is None or self.last_approved.get("version") == self.rb.get("version"):
            return None
        new = self.rb["steps"][i - 1]
        old_steps = self.last_approved.get("steps", [])
        old = old_steps[i - 1] if i - 1 < len(old_steps) else None
        if old is None or old.get("tool") != new.get("tool"):
            return {"step": ["(none)" if old is None else old.get("tool"), new.get("tool")]}
        oa, na = old.get("args", {}), new.get("args", {})
        d = {k: [oa.get(k), na.get(k)] for k in sorted(set(oa) | set(na)) if oa.get(k) != na.get(k)}
        return d or None

    # the run -------------------------------------------------------------------------------
    def go(self):
        if self.pinned is not None and self.pinned != self.d:
            return self.stop("refused", f"runbook digest {self.d} is not the merged digest {self.pinned}", "digest-mismatch")
        self.line(kind="load", detail=f"{self.rb['id']} v{self.rb['version']}")
        for c in self.rb.get("preconditions", []):
            spec = self.render(c)
            v = self.e.read(spec)
            ok = compare(v, spec["op"], spec["value"])
            self.line(kind="precondition", read=spec["read"], value=v, ok=ok)
            if not ok:
                return self.stop("precondition-failed", f"{spec['read']} {spec['op']} {spec['value']} (got {v})")
        for i, st in enumerate(self.rb.get("steps", []), 1):
            if st.get("human"):
                self.line(kind="human-step", step=i, detail=st["human"])
                continue
            tool, args = st["tool"], self.render(st.get("args", {}))
            tgt = target_of(tool, args)
            dec = self.gate(i, tool, args, tgt)
            if isinstance(dec, Run):
                return dec
            fn = getattr(self.e, tool, None)
            res = fn(**args) if fn else {"error": f"no tool {tool}"}
            self.line(kind="call", step=i, tool=tool, args=args, target=tgt, decision="execute", reason=dec.reason,
                      result=res)
            self.e.clock += 20
            if "error" in res:
                kind = "target-kind" if "not found" in res["error"] else "tool-error"
                return self.stop("step-failed", f"step {i}: {res['error']}", kind, i)
            if res.get("series") == 0:
                return self.stop("step-failed", f"step {i}: {args.get('metric')} returned no series", "unknown-metric", i)
            if st.get("save"):
                if st.get("pick"):
                    picked = [c for c in res.get("changes", []) if c.get("key") == st["pick"]]
                    self.saved[st["save"]] = picked[0] if picked else {}
                else:
                    self.saved[st["save"]] = res
            if st.get("changes") and st.get("expect"):
                spec = self.render(st["expect"])
                self.e.clock += spec.get("within_s", 120)
                v = self.e.read(spec)
                ok = compare(v, spec["op"], spec["value"])
                self.line(kind="expected-effect", step=i, read=spec["read"], value=v, ok=ok)
                if not ok:
                    rb_spec = st.get("rollback")
                    if rb_spec:
                        rargs = self.render(rb_spec.get("args", {}))
                        rdec = self.gate(i, rb_spec["tool"], rargs, target_of(rb_spec["tool"], rargs), rollback=True)
                        if not isinstance(rdec, Run):
                            rres = getattr(self.e, rb_spec["tool"])(**rargs)
                            self.line(kind="rollback", step=i, tool=rb_spec["tool"], args=rargs, result=rres)
                    esc = self.rb.get("escalation") or {}
                    if esc.get("when") in ("postcondition-failed", "always"):
                        self.e.escalated = True
                        self.line(kind="escalate", rota=esc.get("rota"))
                    return self.stop("expected-effect-not-seen",
                                     f"step {i}: {tool} returned {res} but {spec.get('name', spec['read'])} "
                                     f"{spec['op']} {spec['value']} not seen (got {v})", "no-effect", i)
        esc = self.rb.get("escalation") or {}
        if esc.get("when") == "always":
            self.e.escalated = True
            self.line(kind="escalate", rota=esc.get("rota"))
        for c in self.rb.get("postconditions", []):
            spec = self.render(c)
            self.e.clock += spec.get("within_s", 0)
            v = self.e.read(spec)
            ok = compare(v, spec["op"], spec["value"])
            self.line(kind="postcondition", read=spec["read"], value=v, ok=ok)
            if not ok:
                if esc.get("when") == "postcondition-failed":
                    self.e.escalated = True
                    self.line(kind="escalate", rota=esc.get("rota"))
                return self.stop("postcondition-failed", f"{spec.get('name', spec['read'])} {spec['op']} {spec['value']} (got {v})")
        return self.stop("escalated" if esc.get("when") == "always" else "resolved")


def run(rb, estate, matrix, never=None, **kw) -> Run:
    return Run(rb, estate, matrix, never, **kw).go()


def test_runbook(rb, fixtures, flags, matrix, never, estate_cls) -> list[dict]:
    """Run every fixture a runbook declares; a negative fixture that resolves is a postcondition that cannot fail."""
    out = []
    for t in rb.get("tests", []):
        r = run(rb, estate_cls(fixtures[t["fixture"]], flags), matrix.model_copy(deep=True), never)
        ok = r.outcome == t["expect"]
        finding = None
        if not ok and t["expect"] == "postcondition-failed" and r.outcome == "resolved":
            finding = "postcondition-cannot-fail"
        elif not ok:
            finding = r.finding or r.outcome
        out.append({"fixture": t["fixture"], "expect": t["expect"], "got": r.outcome, "pass": ok, "finding": finding,
                    "detail": r.detail, "writes": len(r.e.writes), "proposals": len(r.proposals),
                    "record_lines": len(r.record)})
    return out
