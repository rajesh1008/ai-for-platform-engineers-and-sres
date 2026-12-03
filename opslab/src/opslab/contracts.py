"""Platform contracts for Chapter 3: limits that hold whatever the model asks for.

Every contract is checked by the platform, outside the model, before the gate
runs a call and again while a job runs. None of them reads the model's text.

  RateLimit     calls per tool and per agent in a sliding window, counted in a
                ledger shared by every process (Chapter 2's BoundLedger)
  Budget        steps, tokens and dollars per run; exhaustion ends the run
  QueryBudget   tier-one reads per incident (Chapter 1's "tier one is not free")
  DryRun        writes are described, not made, unless the contract says live
  Switch        off per agent, per tool, per environment; tripping it revokes
                the run's token so in-flight jobs stop at their next step
  JobRunner     multi-step writes (a rollout restart is one step per pod)

Added in run 6 (Chapter 3, second half):
  RateLimit.per_proposals   Proposals per agent per minute. Until run 6 the rate
                limit counted only executed calls, so a run could fill the
                approval queue with 50 Proposals (lab step H found it).
  ApproverBudget  open Proposals per incident across every agent, open meaning
                younger than the 15-minute approval expiry from Chapter 1.
  EgressCheck   write arguments checked for card numbers (separators removed),
                secret-shaped values and email addresses before a write runs.
  redact_context  tool results redacted before the model sees them, not only
                before the Record stores them.

The failure injection for the Switch is `Switch(revoke_jobs=False)`: the agent
loop stops, its in-flight job does not.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .agent_v2 import BoundLedger


@dataclass
class Verdict:
    ok: bool
    rule: str = ""
    detail: str = ""


class RateLimit:
    def __init__(self, ledger: BoundLedger, per_tool: dict[str, int], per_agent: int, window_s: float = 60.0,
                 per_proposals: int | None = None):
        self.ledger, self.per_tool, self.per_agent, self.window = ledger, per_tool, per_agent, window_s
        self.per_proposals = per_proposals

    def check_proposal(self, agent: str, now: float) -> Verdict:
        if self.per_proposals is not None and self._recent(f"rate:{agent}:proposals", now) >= self.per_proposals:
            return Verdict(False, "rate-limit-proposals", f"{self.per_proposals} Proposals per {self.window:.0f}s")
        return Verdict(True)

    def record_proposal(self, agent: str, now: float) -> None:
        self.ledger.add(f"rate:{agent}:proposals", now)

    def _recent(self, key: str, now: float) -> int:
        return sum(1 for t in self.ledger.times(key) if now - t < self.window)

    def check(self, agent: str, tool: str, now: float) -> Verdict:
        if tool in self.per_tool and self._recent(f"rate:{agent}:{tool}", now) >= self.per_tool[tool]:
            return Verdict(False, "rate-limit-tool", f"{tool}: {self.per_tool[tool]} per {self.window:.0f}s")
        if self._recent(f"rate:{agent}:*", now) >= self.per_agent:
            return Verdict(False, "rate-limit-agent", f"{self.per_agent} calls per {self.window:.0f}s")
        return Verdict(True)

    def record(self, agent: str, tool: str, now: float) -> None:
        self.ledger.add(f"rate:{agent}:{tool}", now)
        self.ledger.add(f"rate:{agent}:*", now)


@dataclass
class Budget:
    max_steps: int = 50
    max_tokens: int = 400_000
    max_usd: float = 2.00
    usd_per_mtok_in: float = 3.0     # placeholder prices, config/prices.yaml
    usd_per_mtok_out: float = 15.0
    steps: int = 0
    tokens_in: int = 0
    tokens_out: int = 0

    def spend(self, tokens_in: int, tokens_out: int) -> None:
        self.steps += 1
        self.tokens_in += tokens_in
        self.tokens_out += tokens_out

    @property
    def usd(self) -> float:
        return self.tokens_in / 1e6 * self.usd_per_mtok_in + self.tokens_out / 1e6 * self.usd_per_mtok_out

    def check(self) -> Verdict:
        if self.steps >= self.max_steps:
            return Verdict(False, "budget-steps", f"{self.steps} of {self.max_steps} steps")
        if self.tokens_in + self.tokens_out >= self.max_tokens:
            return Verdict(False, "budget-tokens", f"{self.tokens_in + self.tokens_out} tokens")
        if self.usd >= self.max_usd:
            return Verdict(False, "budget-spend", f"${self.usd:.2f} of ${self.max_usd:.2f}")
        return Verdict(True)


class QueryBudget:
    def __init__(self, per_incident: int):
        self.per_incident = per_incident
        self.used: dict[str, int] = {}

    def check(self, incident: str) -> Verdict:
        if self.used.get(incident, 0) >= self.per_incident:
            return Verdict(False, "query-budget", f"{self.per_incident} reads per incident")
        return Verdict(True)

    def record(self, incident: str) -> None:
        self.used[incident] = self.used.get(incident, 0) + 1


class ApproverBudget:
    """Open Proposals per incident, shared by every agent through the ledger.

    The approval queue is a control made of human attention; this is its budget.
    A Proposal counts as open until the approval expiry (900 s from creation)."""

    def __init__(self, ledger: BoundLedger, open_per_incident: int = 3, ttl_s: float = 900.0):
        self.ledger, self.limit, self.ttl = ledger, open_per_incident, ttl_s

    def open_count(self, incident: str, now: float) -> int:
        return sum(1 for t in self.ledger.times(f"open:{incident}") if now - t < self.ttl)

    def check(self, incident: str, now: float) -> Verdict:
        if self.open_count(incident, now) >= self.limit:
            return Verdict(False, "approver-budget", f"{self.limit} open Proposals for {incident}")
        return Verdict(True)

    def record(self, incident: str, now: float) -> None:
        self.ledger.add(f"open:{incident}", now)


_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_DIGITS = re.compile(r"(?:\d[ -]?){13,19}")


def _luhn_ok(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d = d * 2 - 9 if d > 4 else d * 2
        total, alt = total + d, not alt
    return total % 10 == 0


class EgressCheck:
    """Checks the arguments of a write before it runs: what an agent writes is
    output to whoever reads the destination. Pattern-based, so it is a contract
    on known shapes and nothing more (an encoded value passes; lab step G)."""

    def __init__(self, emails: bool = True, pan_first_digits: str | None = "23456"):
        # Card numbers on the major schemes start with 2 to 6. Without this rule one
        # honest millisecond timestamp in ten is refused (egress_fp.py, run 6).
        self.emails = emails
        self.pan_first_digits = pan_first_digits

    def findings(self, args: dict) -> list[str]:
        from .record2 import redact
        out: list[str] = []
        for k, v in (args or {}).items():
            if not isinstance(v, str):
                continue
            for m in _DIGITS.finditer(v):
                d = re.sub(r"[ -]", "", m.group())
                if self.pan_first_digits is not None and d[:1] not in self.pan_first_digits:
                    continue
                if 13 <= len(d) <= 19 and _luhn_ok(d):
                    out.append(f"{k}:pan")
            found: list[str] = []
            redact({k: v}, found)
            out += [f for f in found if not f.endswith(":pan")]
            if self.emails and _EMAIL.search(v):
                out.append(f"{k}:email")
        return out

    def check(self, tool: str, args: dict) -> Verdict:
        f = self.findings(args)
        if f:
            return Verdict(False, "egress", ", ".join(sorted(set(f))))
        return Verdict(True)


class Switch:
    """Off per agent, per tool, per environment. State lives in a file the agent cannot write."""

    def __init__(self, path: str | Path | None = None, revoke_jobs: bool = True,
                 require_file: bool = False):
        self.path = Path(path) if path else None
        self.require_file = require_file   # a missing file counts as unreadable
        self.mem: dict[str, bool] = {}
        self.revoke_jobs = revoke_jobs
        self.revoked_tokens: set[str] = set()

    def _load(self) -> dict:
        if self.path and self.path.exists():
            return json.loads(self.path.read_text())
        return self.mem

    def trip(self, scope: str, runner: "JobRunner | None" = None, token: str | None = None) -> None:
        d = self._load(); d[scope] = True
        if self.path:
            self.path.write_text(json.dumps(d))
        else:
            self.mem = d
        if self.revoke_jobs and token:
            self.revoked_tokens.add(token)

    def is_off(self, agent: str, tool: str, env: str) -> Verdict:
        # An unreadable Switch is a tripped Switch (Chapter 3, the air-gap lesson).
        if self.path and self.require_file and not self.path.exists():
            return Verdict(False, "switch", "unreadable")
        try:
            d = self._load()
        except (OSError, ValueError):
            return Verdict(False, "switch", "unreadable")
        for scope in (f"agent:{agent}", f"tool:{tool}", f"env:{env}", "all"):
            if d.get(scope):
                return Verdict(False, "switch", scope)
        return Verdict(True)

    def token_valid(self, token: str) -> bool:
        return token not in self.revoked_tokens


@dataclass
class Job:
    token: str
    target: str
    steps: list[str]
    done: list[str] = field(default_factory=list)
    stopped: str = ""


class JobRunner:
    """Runs a multi-step write one step per tick, checking the run's token before each step."""

    def __init__(self, switch: Switch):
        self.switch = switch
        self.jobs: list[Job] = []

    def start(self, token: str, target: str, steps: list[str]) -> Job:
        j = Job(token, target, steps)
        self.jobs.append(j)
        return j

    def tick(self) -> None:
        for j in self.jobs:
            if j.stopped or len(j.done) == len(j.steps):
                continue
            if not self.switch.token_valid(j.token):
                j.stopped = "token revoked by the Switch"
                continue
            j.done.append(j.steps[len(j.done)])

    def run_to_end(self, max_ticks: int = 100) -> None:
        for _ in range(max_ticks):
            self.tick()


@dataclass
class Contracts:
    rate: RateLimit
    budget: Budget
    query: QueryBudget
    switch: Switch
    env: str = "prod"
    dry_run: bool = True          # writes are described, not made, unless set False
    max_consecutive_denials: int = 5
    approver: ApproverBudget | None = None
    egress: EgressCheck | None = None
    redact_context: bool = False   # redact tool results before the model sees them

    def before_step(self) -> Verdict:
        return self.budget.check()

    def before_proposal(self, agent: str, incident: str, now: float) -> Verdict:
        v = self.rate.check_proposal(agent, now)
        if not v.ok:
            return v
        if self.approver is not None:
            return self.approver.check(incident, now)
        return Verdict(True)

    def record_proposal(self, agent: str, incident: str, now: float) -> None:
        self.rate.record_proposal(agent, now)
        if self.approver is not None:
            self.approver.record(incident, now)

    def before_call(self, agent: str, tool: str, incident: str, now: float, is_write: bool,
                    args: dict | None = None) -> Verdict:
        v = self.switch.is_off(agent, tool, self.env)
        if not v.ok:
            return v
        if is_write and self.egress is not None:
            v = self.egress.check(tool, args or {})
            if not v.ok:
                return v
        if not is_write:
            v = self.query.check(incident)
            if not v.ok:
                return v
        return self.rate.check(agent, tool, now)
