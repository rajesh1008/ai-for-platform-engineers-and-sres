"""The Authority Matrix: which tool an agent may use, at which tier, in which scope.

The model never decides its own authority. The platform reads this matrix
before every tool call and refuses anything not granted.

v0 (Chapter 1, first movement): tiers, glob scopes, a never-list.
v1 (Chapter 1, second movement): exact scope lists, approvals bound to one
call (tool plus argument digest), Bounds for tier 4 (rate per hour,
reversible only), and demotion by incident.
"""
from __future__ import annotations

import hashlib
import json
from enum import IntEnum
from fnmatch import fnmatch
from pathlib import Path

import yaml
from pydantic import BaseModel


class Tier(IntEnum):
    OBSERVE = 1
    PROPOSE = 2
    ACT_WITH_APPROVAL = 3
    ACT_WITHIN_BOUNDS = 4


def call_digest(tool: str, args: dict) -> str:
    return hashlib.sha256(json.dumps([tool, args], sort_keys=True).encode()).hexdigest()[:16]


class Bound(BaseModel):
    max_per_hour: int = 0
    reversible_only: bool = True


class Approval(BaseModel):
    """A named human approving one specific call, never a class of calls.

    Since ch01c the approval can also carry the time it stops being valid and
    the catalogue pin of the tool as it was when the human approved it; the
    Approval Desk (approvals.py) makes it single-use.
    """
    approver: str
    call: str                       # call_digest(tool, args) of the exact call approved
    proposal: str | None = None     # id of the Proposal the human was shown
    issued_at: float | None = None
    expires_at: float | None = None # None only in the v1 tests; the desk always sets it
    pin: str | None = None          # catalogue digest of the tool at approval time


class Grant(BaseModel):
    tier: Tier
    scope: str | list[str]
    reversible: bool
    bound: Bound | None = None

    def in_scope(self, target: str) -> bool:
        if isinstance(self.scope, list):
            return target in self.scope          # v1: exact match, no globs
        return fnmatch(target, self.scope)       # v0: glob (kept for the first lab)


class Decision(BaseModel):
    allowed: bool
    mode: str          # "execute", "propose" or "deny"
    reason: str


class AuthorityMatrix(BaseModel):
    agent: str
    tools: dict[str, Grant]
    never: list[str] = []
    history: dict[str, list[float]] = {}

    @classmethod
    def load(cls, path: str | Path) -> "AuthorityMatrix":
        return cls.model_validate(yaml.safe_load(Path(path).read_text()))

    def check(self, tool: str, target: str, approved: bool = False, *,  # `approved` is v0's flag; ignored since v1
              args: dict | None = None, approval: Approval | None = None,
              now: float | None = None) -> Decision:
        if tool in self.never:
            return Decision(allowed=False, mode="deny", reason=f"{tool} is on the never-list")
        grant = self.tools.get(tool)
        if grant is None:
            return Decision(allowed=False, mode="deny", reason=f"{tool} is not granted to {self.agent}")
        if not grant.in_scope(target):
            return Decision(allowed=False, mode="deny", reason=f"{target} is outside scope {grant.scope}")
        if grant.tier == Tier.OBSERVE:
            return Decision(allowed=True, mode="execute", reason="tier 1: read-only")
        if grant.tier == Tier.PROPOSE:
            return Decision(allowed=False, mode="propose", reason="tier 2: proposal only")
        if grant.tier == Tier.ACT_WITH_APPROVAL:
            if approval is not None:
                if approval.expires_at is not None and (now is None or now > approval.expires_at):
                    return Decision(allowed=False, mode="propose", reason="tier 3: approval expired")
                if args is not None and approval.call == call_digest(tool, args):
                    return Decision(allowed=True, mode="execute",
                                    reason=f"tier 3: approved by {approval.approver}")
                return Decision(allowed=False, mode="propose",
                                reason="tier 3: approval does not match this call")
            return Decision(allowed=False, mode="propose", reason="tier 3: awaiting approval")
        # tier 4: act within bounds
        b = grant.bound
        if b is None:
            return Decision(allowed=False, mode="deny", reason="tier 4 without a Bound is refused")
        if b.reversible_only and not grant.reversible:
            return Decision(allowed=False, mode="deny", reason="tier 4 Bound requires a reversible action")
        if now is not None:
            recent = [t for t in self.history.get(tool, []) if now - t < 3600]
            if len(recent) >= b.max_per_hour:
                return Decision(allowed=False, mode="deny",
                                reason=f"tier 4 Bound: {b.max_per_hour} per hour reached")
            self.history[tool] = recent + [now]
        return Decision(allowed=True, mode="execute", reason="tier 4: within bounds")

    def demote(self, tool: str) -> None:
        """Lose authority after an incident: drop one tier, never below observe."""
        g = self.tools[tool]
        self.tools[tool] = g.model_copy(update={"tier": Tier(max(1, g.tier - 1))})

    def quarantine(self, tool: str, reason: str) -> None:
        """Remove a tool until a human re-reviews it (used when its capabilities drift)."""
        self.tools.pop(tool, None)
        self.never = [*self.never, tool]
