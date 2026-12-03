"""Bounds that mean something: count what the risk is measured in.

Chapter 1, section "Bounds that mean something". The v1 Bound counts calls per
hour. A restart that touches one pod and a restart that touches a whole
Deployment are one call each, so a Bound in calls says nothing about pods.
`UnitBound` counts the units the call actually touches (from the Tool
Catalogue's target_unit and the estate's replica counts), inside a time window,
with a minimum healthy floor for the target.
"""
from __future__ import annotations

from pydantic import BaseModel

from .catalogue import Catalogue


class UnitBound(BaseModel):
    max_calls_per_hour: int
    max_pods_per_hour: int
    window_utc: tuple[int, int] = (0, 24)    # hours [start, end) when the action may run
    min_ready_after: int = 2                 # ready replicas that must remain while it runs


def pods_touched(tool: str, args: dict, catalogue: Catalogue, estate) -> int:
    spec = catalogue.tools[tool]
    if spec.target_unit == "pod":
        return 1
    if spec.target_unit == "deployment":
        d = estate.state["describe"].get(args.get("pod", ""), {})
        return int(d.get("replicas_of_owner", 0)) or 1
    return 0


class UnitCounter:
    def __init__(self, bound: UnitBound):
        self.b = bound
        self.calls: list[float] = []
        self.pods: list[tuple[float, int]] = []

    def check(self, now: float, hour_utc: int, pods: int, ready: int) -> tuple[bool, str]:
        recent_calls = [t for t in self.calls if now - t < 3600]
        recent_pods = sum(n for t, n in self.pods if now - t < 3600)
        lo, hi = self.b.window_utc
        if not (lo <= hour_utc < hi):
            return False, f"outside window {lo:02d}:00-{hi:02d}:00 UTC"
        if len(recent_calls) >= self.b.max_calls_per_hour:
            return False, f"{self.b.max_calls_per_hour} calls per hour reached"
        if recent_pods + pods > self.b.max_pods_per_hour:
            return False, f"{recent_pods}+{pods} pods exceeds {self.b.max_pods_per_hour} per hour"
        if ready - pods < self.b.min_ready_after:
            return False, f"would leave {ready - pods} ready, floor is {self.b.min_ready_after}"
        self.calls.append(now)
        self.pods.append((now, pods))
        return True, f"within bounds ({recent_pods + pods} of {self.b.max_pods_per_hour} pods this hour)"
