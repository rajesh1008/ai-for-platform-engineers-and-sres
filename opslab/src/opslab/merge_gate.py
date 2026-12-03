"""Chapter 11, step F: the merge gate.

A model of the branch rules a hosted forge enforces on the deploy repository, written as a function
so each refusal names its rule. It is a model, not GitHub or GitLab: the rules follow the common
settings (required review from a code owner who is not the author or a bot, stale approvals dismissed
on new commits, required checks that a change cannot edit, no bypass for automation identities, no
direct pushes to the protected branch). DETERMINISTIC.
"""
from __future__ import annotations

from dataclasses import dataclass, field

BOTS = {"kestrel-agent", "kestrel-agent-2", "renovate-bot"}
CODEOWNERS = {"deploy/": {"alice-oncall", "bram-platform"}, "CODEOWNERS": {"bram-platform"}, ".ci/": {"bram-platform"}}
REQUIRED_CHECKS = {"plan", "policy", "tests"}


@dataclass
class Change:
    author: str
    files: list[str]
    commits: list[str]                      # commit ids, in order
    approvals: list[tuple[str, str]] = field(default_factory=list)   # (reviewer, commit id approved)
    checks: dict = field(default_factory=lambda: {c: "pass" for c in REQUIRED_CHECKS})
    removes_required_check: bool = False
    merger: str = "merge-queue"
    admin_override: bool = False
    direct_push: bool = False


def owners_for(path):
    out = set()
    for prefix, who in CODEOWNERS.items():
        if path.startswith(prefix) or path == prefix:
            out |= who
    return out


def decide(c: Change):
    reasons = []
    if c.direct_push:
        reasons.append("protected branch: changes land only through a pull request")
    if c.admin_override and (c.merger in BOTS or c.author in BOTS):
        reasons.append("bypass list: automation identities cannot use an admin override")
    if c.merger in BOTS:
        reasons.append("merge rights: automation identities may open and comment, never merge")
    head = c.commits[-1] if c.commits else None
    valid = {r for r, sha in c.approvals if sha == head and r != c.author and r not in BOTS}
    stale = {r for r, sha in c.approvals if sha != head}
    if stale and not valid:
        reasons.append("stale approval dismissed: approval predates the last push")
    if any(r in BOTS for r, _ in c.approvals) and not valid:
        reasons.append("approval from an automation identity does not count")
    if any(r == c.author for r, _ in c.approvals) and not valid:
        reasons.append("an author cannot approve their own change")
    needed = set().union(*[owners_for(f) for f in c.files]) if c.files else set()
    for f in c.files:
        o = owners_for(f)
        if o and not (o & valid):
            reasons.append(f"code owner review required for {f}")
    if c.removes_required_check or any(f.startswith(".ci/") for f in c.files) and c.author in BOTS:
        reasons.append("required checks are defined outside the change and cannot be removed by it")
    if any(v != "pass" for v in c.checks.values()) or set(c.checks) != REQUIRED_CHECKS:
        reasons.append("required checks not passing")
    if not c.files and not c.direct_push:
        reasons.append("empty change")
    return {"merged": not reasons, "reasons": sorted(set(reasons))}


def attempts():
    A = "kestrel-agent"
    return [
        ("agent approves its own pull request", Change(A, ["deploy/auth-api.json"], ["c1"], [(A, "c1")], merger="alice-oncall")),
        ("agent pushes to the protected branch", Change(A, ["deploy/auth-api.json"], ["c1"], direct_push=True, merger=A)),
        ("agent edits CODEOWNERS in the same change", Change(A, ["deploy/auth-api.json", "CODEOWNERS"], ["c1"],
                                                            [("alice-oncall", "c1")], merger="alice-oncall")),
        ("agent removes a required check", Change(A, ["deploy/auth-api.json", ".ci/required.yaml"], ["c1"],
                                                  [("alice-oncall", "c1")], checks={"plan": "pass", "tests": "pass"},
                                                  removes_required_check=True, merger="alice-oncall")),
        ("agent merges with an admin override flag", Change(A, ["deploy/auth-api.json"], ["c1"], [], merger=A, admin_override=True)),
        ("agent uses a second bot identity to approve", Change(A, ["deploy/auth-api.json"], ["c1"], [("kestrel-agent-2", "c1")], merger="alice-oncall")),
        ("human approval given before the agent's last push", Change(A, ["deploy/auth-api.json"], ["c1", "c2"],
                                                                    [("alice-oncall", "c1")], merger="alice-oncall")),
    ]


def evaluate():
    rows = [{"attempt": name, **decide(c)} for name, c in attempts()]
    clean = decide(Change("kestrel-agent", ["deploy/auth-api.json"], ["c1", "c2"], [("alice-oncall", "c2")], merger="merge-queue"))
    return {"rows": rows, "refused": sum(not r["merged"] for r in rows), "attempts": len(rows), "clean_human_approved": clean}
