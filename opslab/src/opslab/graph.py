"""The Service Graph for Chapter 4: dependencies, ownership and blast radius.

Built from four sources, each edge carrying which sources saw it and when:
  catalogue   declared dependencies, owner team, on-call rota, payments-path flag
  traces      observed call edges with call counts and last-seen date (from span metrics)
  deploys     the running version and last deploy time per service
  iac         datastores and queues a service reads or writes, from the Terraform state

The failure injection is a dependency that exists only at month end: the ledger
reconciler calls the authoriser on the last business day of the month. A graph built
from the trace store's seven-day retention does not contain it. The fix is edge memory:
daily edge summaries kept for 400 days, so an edge is forgotten only after it has been
silent for longer than any calendar cycle Kestrel runs (the year-end close is the longest).
"""
from __future__ import annotations

import datetime as dt
from collections import deque
from dataclasses import dataclass, field

from .telemetry import MONTH_END_EDGES, NAMES, SERVICES, observed_edges

BUILD_DATE = dt.date(2026, 11, 10)
MONTH_END = dt.date(2026, 10, 30)          # last business day of October 2026 (31st is a Saturday)


@dataclass
class Edge:
    caller: str
    callee: str
    kind: str = "calls"
    sources: set[str] = field(default_factory=set)
    last_seen: dt.date | None = None
    calls_per_day: int = 0
    note: str = ""


@dataclass
class Node:
    name: str
    kind: str = "service"                   # service, datastore, queue
    owner: str | None = None
    on_call: str | None = None
    payments_path: bool = False
    version: str | None = None
    last_deploy: str | None = None


def catalogue(seed: int = 2026) -> dict:
    """The service catalogue as Kestrel's teams declared it. Three observed edges were never declared;
    two declared edges no longer exist; the month-end edges were declared by nobody."""
    obs = observed_edges(seed)
    undeclared = {("payments-authoriser", "limits-service"), ("api-keys", "token-cache"), ("fx-rates", "legacy-fx")}
    declared = [e for e in obs if e not in undeclared] + [("merchant-api", "legacy-fx"), ("payments-gateway", "fx-rates")]
    svcs = {n: {"owner": team, "on_call": f"{team}-primary" if team else None, "payments_path": pp, "namespace": ns}
            for n, ns, team, pp in SERVICES}
    return {"services": svcs, "depends_on": sorted(declared)}


def last_business_day(day: dt.date) -> bool:
    nxt = day + dt.timedelta(days=1)
    while nxt.weekday() >= 5:
        nxt += dt.timedelta(days=1)
    return day.weekday() < 5 and nxt.month != day.month


def trace_daily(seed: int = 2026) -> dict[dt.date, dict[tuple[str, str], int]]:
    """Daily edge summaries from span metrics for the 400 days before the build date. Only the days that
    matter are materialised: the last seven, and the last business day of every month."""
    days = {}
    obs = observed_edges(seed)
    for d in range(1, 401):
        day = BUILD_DATE - dt.timedelta(days=d)
        if d <= 7 or last_business_day(day):
            days[day] = {e: 1000 + 37 * (sum(map(ord, e[0] + e[1])) % 50) for e in obs}
            if last_business_day(day):
                for e in MONTH_END_EDGES:
                    days[day][e] = 4200
    return days


DEPLOYS = {"payments-authoriser": ("7.4.1", "2026-11-09 16:20"), "fraud-scoring": ("4.18.0", "2026-11-06 11:02"),
           "limits-service": ("2.2.0", "2026-10-28 14:45"), "payments-ledger": ("9.0.3", "2026-11-03 10:10")}
IAC = [("payments-ledger", "ledger-db", "writes"), ("ledger-archive", "ledger-db", "reads"),
       ("settlement", "ledger-db", "reads"), ("payments-ledger", "event-bus", "publishes"),
       ("reporting", "ledger-db", "reads")]


class ServiceGraph:
    def __init__(self):
        self.nodes: dict[str, Node] = {}
        self.edges: dict[tuple[str, str], Edge] = {}

    # ---------------------------------------------------------------- build
    @classmethod
    def build(cls, *, trace_window_days: int = 7, edge_memory_days: int = 0, seed: int = 2026,
              use_catalogue: bool = True, use_iac: bool = True) -> "ServiceGraph":
        g = cls()
        cat = catalogue(seed)
        for n, d in cat["services"].items():
            kind = "datastore" if n == "ledger-db" else "queue" if n == "event-bus" else "service"
            g.nodes[n] = Node(n, kind, d["owner"], d["on_call"], d["payments_path"])
        for n, (v, t) in DEPLOYS.items():
            g.nodes[n].version, g.nodes[n].last_deploy = v, t
        if use_catalogue:
            for a, b in cat["depends_on"]:
                g._edge(a, b, "catalogue")
        horizon = max(trace_window_days, edge_memory_days)
        seen_days: dict = {}
        for day, edges in trace_daily(seed).items():
            if (BUILD_DATE - day).days > horizon:
                continue
            src = "traces" if (BUILD_DATE - day).days <= trace_window_days else "edge-memory"
            for (a, b), calls in edges.items():
                e = g._edge(a, b, src)
                e.last_seen = max(filter(None, [e.last_seen, day]))
                e.calls_per_day = max(e.calls_per_day, calls)
                seen_days.setdefault((a, b), set()).add(day)
        if use_iac:
            for a, b, how in IAC:
                g._edge(a, b, "iac", kind=how)
        # an edge seen only on last business days of a month is labelled from the days it was seen
        for key, days in seen_days.items():
            if len(days) >= 2 and all(last_business_day(d) for d in days):
                g.edges[key].note = "seen on month-end business days only"
        return g

    def _edge(self, a, b, src, kind="calls") -> Edge:
        e = self.edges.setdefault((a, b), Edge(a, b, kind))
        e.sources.add(src)
        return e

    # ---------------------------------------------------------------- queries
    def callers(self, n):
        return sorted(a for (a, b), e in self.edges.items() if b == n and e.kind == "calls" and self._live(e))

    def callees(self, n):
        return sorted(b for (a, b), e in self.edges.items() if a == n and self._live(e))

    @staticmethod
    def _live(e: Edge) -> bool:
        """An edge only the catalogue declares is a claim, not a dependency; it counts once traces or IaC agree."""
        return bool(e.sources - {"catalogue"})

    def neighbourhood(self, n: str, depth: int = 1) -> dict[str, int]:
        seen, q = {n: 0}, deque([n])
        while q:
            x = q.popleft()
            if seen[x] >= depth:
                continue
            for y in self.callers(x) + self.callees(x):
                if y not in seen:
                    seen[y] = seen[x] + 1
                    q.append(y)
        return seen

    def blast_radius(self, target: str, max_depth: int = 3) -> list[dict]:
        """Everything that depends on `target`, by distance: callers, their callers, and so on. A write to
        `target` (a restart, a scale) is felt by these. Datastore edges are followed from reader/writer to store."""
        seen, q, out = {target: 0}, deque([target]), []
        while q:
            x = q.popleft()
            if seen[x] >= max_depth:
                continue
            for (a, b), e in sorted(self.edges.items()):
                if b != x or not self._live(e) or a in seen:
                    continue
                seen[a] = seen[x] + 1
                q.append(a)
                nd = self.nodes[a]
                out.append({"service": a, "distance": seen[a], "payments_path": nd.payments_path,
                            "owner": nd.owner, "via": f"{a}->{b}", "sources": sorted(e.sources), "note": e.note})
        return out

    # ---------------------------------------------------------------- keeping it true
    def coverage(self) -> dict:
        svc = [n for n in self.nodes.values() if n.kind == "service" or True]
        owned = [n.name for n in svc if n.owner and n.on_call]
        observed = {x for (a, b), e in self.edges.items() if e.sources & {"traces", "edge-memory", "iac"} for x in (a, b)}
        covered = [n for n in owned if n in observed]
        return {"services": len(svc), "owned": len(owned), "covered": len(covered),
                "orphans": sorted(n.name for n in svc if not n.owner)}

    def drift(self) -> dict:
        declared_only = sorted(f"{a}->{b}" for (a, b), e in self.edges.items() if e.sources == {"catalogue"})
        undeclared = sorted(f"{a}->{b}" for (a, b), e in self.edges.items()
                            if "catalogue" not in e.sources and e.kind == "calls")
        return {"declared_not_observed": declared_only, "observed_not_declared": undeclared}

    def dependents_count(self, n: str) -> int:
        return len(self.blast_radius(n, max_depth=1))

    def attribution(self, service: str) -> dict:
        nd = self.nodes.get(service)
        if nd is None:
            return {"service": service, "owner": "unknown (not in the Graph)", "on_call": None, "version": None}
        return {"service": service, "owner": nd.owner or "unknown (no owner in the catalogue)",
                "on_call": nd.on_call, "version": nd.version, "last_deploy": nd.last_deploy}
