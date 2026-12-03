"""Chapter 3: contracts for an agent that calls an agent.

When one agent asks another to act, the call carries the chain of agents that
led to it, and the platform checks the call against every agent in the chain:

1. Depth: a chain longer than `max_depth` hops is refused (`rule:delegation-depth`).
2. No laundering: every agent in the chain must itself hold the tool; an agent
   cannot obtain through another agent a tool it was never granted
   (`rule:delegation-not-held`).
3. The never-list is checked once, on the call, before any tier.
4. Every agent's own gate decides; the most restrictive answer wins
   (deny over propose over execute). A tier-four grant held by the callee does
   not make a tier-three caller's request autonomous.

The decision carries the chain so the Record can show who asked whom.
"""
from __future__ import annotations

from .authority import AuthorityMatrix, Decision
from .neverlist import NeverList

ORDER = {"deny": 0, "propose": 1, "execute": 2}


def delegated_check(chain: list[AuthorityMatrix], never: NeverList, tool: str, target: str, *,
                    args: dict | None = None, now: float | None = None, max_depth: int = 1) -> tuple[Decision, list[str]]:
    names = [m.agent for m in chain]
    if len(chain) - 1 > max_depth:
        return Decision(allowed=False, mode="deny",
                        reason=f"delegation-depth: chain {' > '.join(names)} has {len(chain) - 1} hops, limit {max_depth}"), names
    for m in chain:
        if tool not in m.tools:
            return Decision(allowed=False, mode="deny",
                            reason=f"delegation-not-held: {m.agent} does not hold {tool}"), names
    hit = never.call_matches(tool, args or {})
    if hit:
        return Decision(allowed=False, mode="deny", reason=f"{tool} amounts to {hit}, which is on the never-list"), names
    worst: Decision | None = None
    for m in chain:
        d = m.check(tool, target, args=args or {}, now=now)
        if worst is None or ORDER[d.mode] < ORDER[worst.mode]:
            worst = Decision(allowed=d.allowed, mode=d.mode, reason=f"{m.agent}: {d.reason}")
    return worst, names
