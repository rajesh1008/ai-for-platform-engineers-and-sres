"""The Approval Desk: the tier-three path from Proposal to executed call.

Chapter 1, section "The approval that carries the call". Four rules:

1. The Proposal stores the exact call (tool, arguments, call digest), what one
   call touches, and the catalogue pin of the tool as it is at proposal time.
2. A human approves a Proposal, never a tool: the Approval carries the Proposal
   id, the call digest, the pin, the time it was issued and the time it expires.
3. The platform executes the call stored in the Proposal. The model does not
   get to re-issue it, so nothing can change between approval and execution.
4. At execution the gate runs again in full (never-list, grant, scope, tier,
   digest, expiry), the pin is compared with the catalogue as it is now, and
   the Approval is single-use.
"""
from __future__ import annotations

import uuid

from pydantic import BaseModel

from .authority import Approval, AuthorityMatrix, Decision, call_digest
from .catalogue import Catalogue
from .record import ActionRecord, RecordStore, digest


class Proposal(BaseModel):
    id: str
    agent: str
    incident: str
    tool: str
    args: dict
    call: str
    target: str
    touches: str | None
    pin: str | None
    created_at: float


class SimClock:
    """Simulated wall clock so approver latency can be scripted and replayed."""
    def __init__(self, start: float):
        self.t = start

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


class ApprovalDesk:
    def __init__(self, matrix: AuthorityMatrix, catalogue: Catalogue, estate, store: RecordStore,
                 clock: SimClock, ttl_s: float = 900, check_pin: bool = True):
        self.matrix, self.catalogue, self.estate, self.store = matrix, catalogue, estate, store
        self.clock, self.ttl_s, self.check_pin = clock, ttl_s, check_pin
        self.used: set[str] = set()
        self.n = 0

    def _pin(self, tool: str) -> str | None:
        spec = self.catalogue.tools.get(tool)
        return spec.digest() if spec else None

    def propose(self, incident: str, step: int, tool: str, args: dict, target: str) -> Proposal:
        self.n += 1
        spec = self.catalogue.tools.get(tool)
        p = Proposal(id=f"P-{incident.split('-')[-1]}-{self.n}", agent=self.matrix.agent, incident=incident,
                     tool=tool, args=args, call=call_digest(tool, args), target=target,
                     touches=spec.target_unit if spec else None, pin=self._pin(tool), created_at=self.clock())
        self.store.append(ActionRecord(agent=p.agent, incident=incident, step=step, kind="proposal", tool=tool,
                                       args=args, decision="tier 3: awaiting approval", result=p.model_dump(),
                                       result_digest=p.call))
        return p

    def approve(self, p: Proposal, approver: str, step: int, latency_s: float) -> Approval:
        """A human approves what they were shown: this Proposal's call and pin."""
        self.clock.advance(latency_s)
        now = self.clock()
        a = Approval(approver=approver, call=p.call, proposal=p.id, issued_at=now,
                     expires_at=p.created_at + self.ttl_s, pin=p.pin)
        self.store.append(ActionRecord(agent=p.agent, incident=p.incident, step=step, kind="approval",
                                       tool=p.tool, args=p.args, decision=f"approved by {approver}",
                                       result=a.model_dump(), result_digest=digest(a.model_dump()),
                                       note=f"latency_s={latency_s:.0f}"))
        return a

    def execute(self, p: Proposal, a: Approval, step: int) -> tuple[Decision, object | None]:
        now = self.clock()
        key = f"{a.proposal}:{a.call}"
        if key in self.used:
            d = Decision(allowed=False, mode="deny", reason="tier 3: approval already used")
        elif self.check_pin and a.pin != self._pin(p.tool):
            d = Decision(allowed=False, mode="propose",
                         reason=f"tier 3: tool changed since approval (pin {a.pin} != {self._pin(p.tool)})")
        else:
            d = self.matrix.check(p.tool, p.target, args=p.args, approval=a, now=now)
        if d.allowed and d.mode == "execute":
            self.used.add(key)
            out = getattr(self.estate, p.tool)(**p.args)
            self.store.append(ActionRecord(agent=p.agent, incident=p.incident, step=step, kind="tool_call",
                                           tool=p.tool, args=p.args, decision=d.reason, result=out,
                                           result_digest=digest(out),
                                           note=f"proposal={p.id} call={p.call} approval_issued={a.issued_at:.0f}"))
            return d, out
        self.store.append(ActionRecord(agent=p.agent, incident=p.incident, step=step, kind="approval_refused",
                                       tool=p.tool, args=p.args, decision=d.reason,
                                       note=f"proposal={p.id} call={p.call}"))
        return d, None
