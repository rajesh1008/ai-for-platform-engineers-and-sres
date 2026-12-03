"""Chapter 5 (first movement, started run 7): the Runbook Library's schema and its static validation.

A runbook is a set of allowed moves, never a source of new authority (Chapter 3, threat-model row 5). Validation
runs before a runbook can be merged and again whenever a tool, the flag registry or the Graph changes. It refuses:
  - a step whose tool the loading agent does not hold, or holds below the tier the step needs
  - a step whose tool (or call) is on the never-list
  - a parameter whose source is free text (annotation, log line, ticket, channel)
  - a declared flag that does not exist or is retired
  - a service the Graph does not know
  - a change step with no expected effect, or no rollback and below tier three
Run 8 adds: owner-mismatch and no-owner (owner must be the catalogue owner of every service the runbook applies
to), unknown-namespace (a constant namespace the estate does not have), unknown-rota (escalation to a rota that no
longer exists), never-list call equivalents (`scale_deployment` with `replicas: 0` is `scale_to_zero`) and human
steps (a step a person performs; never executed, never a tool). Execution is in `rb_runner.py`.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

from .authority import AuthorityMatrix

ALLOWED_SOURCES = {"alert.labels", "alert.onset", "step", "incident", "constant"}
FREE_TEXT_SOURCES = {"alert.annotations", "log", "ticket", "channel", "event.message"}


@dataclass
class Finding:
    rule: str
    where: str
    detail: str


@dataclass
class FlagRegistry:
    flags: dict[str, str] = field(default_factory=dict)     # name -> "live" | "retired"

    def state(self, name: str) -> str | None:
        return self.flags.get(name)


def digest(rb: dict) -> str:
    return hashlib.sha256(json.dumps(rb, sort_keys=True).encode()).hexdigest()[:16]


def validate(rb: dict, matrix: AuthorityMatrix, flags: FlagRegistry, services: set[str],
             never: set[str] | None = None, *, catalogue: dict | None = None, rotas: set[str] | None = None,
             namespaces: set[str] | None = None, neverlist=None) -> list[Finding]:
    out: list[Finding] = []
    never = set(matrix.never) | (never or set())
    for s in rb.get("applies_to", {}).get("services", []):
        if s not in services:
            out.append(Finding("unknown-service", "applies_to", f"{s} is not in the Graph"))
        elif catalogue is not None:
            owner = catalogue.get(s, {}).get("owner")
            if owner is None:
                out.append(Finding("no-owner", "owner", f"{s} has no owner in the catalogue; nobody can own this runbook"))
            elif owner != rb.get("owner"):
                out.append(Finding("owner-mismatch", "owner", f"runbook says {rb.get('owner')}; catalogue says {owner} owns {s}"))
    if rotas is not None:
        rota = (rb.get("escalation") or {}).get("rota")
        if rota and rota not in rotas:
            out.append(Finding("unknown-rota", "escalation", f"{rota} is not a rota in the paging system"))
    if namespaces is not None:
        for name, p in rb.get("parameters", {}).items():
            src = p.get("source", "")
            if p.get("type") == "namespace" and src.startswith("constant:") and src.split(":", 1)[1] not in namespaces:
                out.append(Finding("unknown-namespace", f"parameters.{name}", f"namespace {src.split(':', 1)[1]} does not exist"))
    for name, p in rb.get("parameters", {}).items():
        src = p.get("source", "")
        root = src.split(":")[0]
        if root in FREE_TEXT_SOURCES or root not in ALLOWED_SOURCES:
            out.append(Finding("free-text-parameter", f"parameters.{name}", f"source {src!r} is not allowed"))
    for f in rb.get("flags", []):
        st = flags.state(f)
        if st is None:
            out.append(Finding("unknown-flag", "flags", f"{f} is not in the flag registry"))
        elif st == "retired":
            out.append(Finding("retired-flag", "flags", f"{f} is retired"))
    for i, st in enumerate(rb.get("steps", []), 1):
        tool, where = st.get("tool"), f"steps[{i}]"
        if tool is None and st.get("human"):
            continue                       # a person does this step; the agent never executes it
        if neverlist is not None:
            hit = neverlist.call_matches(tool, {k: v for k, v in (st.get("args") or {}).items()
                                                if not (isinstance(v, str) and v.startswith("{"))})
            if hit and hit != tool:
                out.append(Finding("never-list", where, f"{tool} with these arguments amounts to {hit}"))
                continue
        if tool in never:
            out.append(Finding("never-list", where, f"{tool} is on the never-list"))
            continue
        g = matrix.tools.get(tool)
        if g is None:
            out.append(Finding("tool-not-held", where, f"{matrix.agent} holds no grant for {tool}"))
            continue
        need = int(st.get("tier", 1))
        if int(g.tier) < need:
            out.append(Finding("tier-below-step", where, f"{tool} is tier {int(g.tier)}; step needs {need}"))
        for flag in st.get("flags", []):
            if flag not in rb.get("flags", []):
                out.append(Finding("undeclared-flag", where, f"{flag} used but not declared"))
        if st.get("changes"):
            if not st.get("expect"):
                out.append(Finding("no-expected-effect", where, "a change step must state the read that must change"))
            if not st.get("rollback") and int(g.tier) < 3:
                out.append(Finding("no-rollback", where, "a change without rollback must be at tier three"))
    return out


def library_digest(runbooks: list[dict]) -> str:
    """One digest for the whole library as merged: the loader refuses a runbook whose own digest
    is not the one recorded when the library was merged."""
    return hashlib.sha256(json.dumps(sorted(digest(r) for r in runbooks)).encode()).hexdigest()[:16]
