"""Chapter 9, second movement: post-mortems drafted from the Record, and a year of them mined.

DETERMINISTIC and SYNTHETIC (seed 2026). A year at Kestrel: 285 incidents, November 2025 to October 2026.
Forty have token-cache (an orphan: no owner, no on-call) at the root of the Record's cause chain; each of
those shows up at one of eight callers, and the post-mortem the caller's team wrote names their own
proximate cause. Those post-mortems are not wrong; they stop one hop early. That is by construction, and
the lab measures what three ways of counting do with it, not whether the world is realistic.
"""
from __future__ import annotations

import datetime as dt
import random
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from .graph import ServiceGraph

START = dt.date(2025, 11, 1)
TC_CALLERS = ["api-keys", "auth-sessions", "checkout-web", "tokeniser", "payments-authoriser",
              "scheme-connector", "hsm-proxy", "kyc-checks"]
LOCAL_KIND = {"api-keys": "connection pool exhaustion", "auth-sessions": "session lookup timeouts",
              "checkout-web": "retry storm", "tokeniser": "thread pool saturation",
              "payments-authoriser": "timeouts to a dependency", "scheme-connector": "request queue backlog",
              "hsm-proxy": "connection pool exhaustion", "kyc-checks": "slow upstream reads"}
KINDS = ["bad deploy", "config error", "certificate expiry", "capacity", "database failover", "flag misconfiguration",
         "node failure", "queue backlog", "dependency latency"]
# Run 13 first run: the phrase list was case-sensitive, so "Human error during the deploy." passed the lint.
# The phrases are now case-insensitive; the name rule (a capitalised word before broke/caused/missed) is not.
BLAME = re.compile(r"\b((?i:failed to|forgot|should have|careless|human error|did not bother|neglected)|"
                   r"[A-Z][a-z]+ (?:broke|caused|missed))\b")
FRONT = ["payments-gateway", "merchant-api"]


@dataclass
class PMIncident:
    id: str
    date: dt.date
    symptom: str
    chain: list[str]               # Record cause chain, root first ([] when the Record abstained)
    kind: str                      # Record's confirmed fault kind at the root
    confirmed: bool
    payments: bool
    pm_cause: str = ""             # service the post-mortem names
    pm_kind: str = ""
    pm_text: str = ""
    actions: list[dict] = field(default_factory=list)
    contradiction_seeded: bool = False


def year(seed: int = 2026, g: ServiceGraph | None = None) -> list[PMIncident]:
    g = g or ServiceGraph.build(edge_memory_days=400)
    rnd = random.Random(seed)
    others = [s for s in sorted(g.nodes) if s not in ("token-cache", "status-page")]
    out: list[PMIncident] = []
    days = sorted(rnd.randrange(365) for _ in range(285))
    tc_idx = set(rnd.sample(range(285), 40))
    rest = [i for i in range(285) if i not in tc_idx]
    abstain = set(rnd.sample(rest, 30))
    contra = set(rnd.sample([i for i in rest if i not in abstain], 25))
    for i, d in enumerate(days):
        date = START + dt.timedelta(days=d)
        if i in tc_idx:
            caller = TC_CALLERS[len([x for x in out if x.chain[:1] == ["token-cache"]]) % 8]
            inc = PMIncident(f"PM-{i + 1:03d}", date, caller, ["token-cache", caller], "eviction storm", True,
                             g.nodes[caller].payments_path)
            inc.pm_cause, inc.pm_kind = caller, LOCAL_KIND[caller]
        else:
            svc = rnd.choice(others)
            kind = rnd.choice(KINDS)
            conf = i not in abstain
            inc = PMIncident(f"PM-{i + 1:03d}", date, svc, [svc] if conf else [], kind if conf else "", conf,
                             g.nodes[svc].payments_path)
            inc.pm_cause, inc.pm_kind = svc, kind
            if i in abstain:
                inc.pm_kind = rnd.choice(KINDS)
            if i in contra:
                inc.contradiction_seeded = True
                if rnd.random() < 0.5:
                    inc.pm_cause = rnd.choice([s for s in others if s != svc])
                else:
                    inc.pm_cause, inc.pm_kind = "network", "transient network issue"
        out.append(inc)
    for inc in out:
        inc.pm_text = pm_text(inc, rnd)
        inc.actions = pm_actions(inc, rnd, g)
    return out


def pm_text(inc: PMIncident, rnd: random.Random) -> str:
    front = rnd.choice(FRONT) if inc.payments else None
    s = []
    if front:
        s.append(f"Merchants saw card payments fail through {front} for {rnd.randint(8, 70)} minutes.")
    else:
        s.append(f"Merchants saw degraded service from {inc.symptom} for {rnd.randint(8, 70)} minutes.")
    s.append(f"The cause was {inc.pm_kind} in {inc.pm_cause}.")
    if inc.chain[:1] == ["token-cache"] and rnd.random() < 0.4:
        s.append("Latency from token-cache was elevated at the time and is being watched.")
    if front and rnd.random() < 0.5:
        s.append(f"Error rates at {front} returned to normal after the fix.")
    return " ".join(s)


def pm_actions(inc: PMIncident, rnd: random.Random, g: ServiceGraph) -> list[dict]:
    """Actions written by the team that wrote the post-mortem, against the service they named."""
    out = []
    target = inc.pm_cause if inc.pm_cause in g.nodes else inc.symptom
    owner = g.nodes[target].owner or "no owner"
    texts = {"connection pool exhaustion": "raise pool size", "retry storm": "add retry backoff",
             "session lookup timeouts": "raise lookup timeout", "thread pool saturation": "raise thread pool",
             "timeouts to a dependency": "raise client timeout", "request queue backlog": "add queue alert",
             "slow upstream reads": "add read cache"}
    for k in range(rnd.choice([1, 2, 2, 3])):
        t = texts.get(inc.pm_kind, f"prevent {inc.pm_kind}") if k == 0 else rnd.choice(["add alert", "update runbook", "add test"])
        closed = rnd.random() < 0.8
        out.append({"text": t, "service": target, "owner": owner, "closed": closed,
                    "closed_on": inc.date + dt.timedelta(days=rnd.randint(3, 40)) if closed else None})
    return out


# ---- the draft from the Record --------------------------------------------------------------------------
def draft_from_record(inc: PMIncident, g: ServiceGraph) -> dict:
    lines = [f"Summary: {inc.symptom} degraded on {inc.date.isoformat()} [record:{inc.id}:L01]"]
    if inc.confirmed:
        lines.append(f"Confirmed cause chain: {' -> '.join(inc.chain)}; fault at the root: {inc.kind} [record:{inc.id}:L07]")
    else:
        lines.append(f"Cause: not confirmed in the Record; the investigation abstained [record:{inc.id}:L07]")
    owners = []
    for s in inc.chain or [inc.symptom]:
        o = g.nodes[s].owner if s in g.nodes else None
        owners.append(f"{s}: {o or 'no owner'}")
    lines.append("Owners on the chain: " + "; ".join(owners))
    lines.append(f"Impact: from the Record's impact readings for {inc.symptom} [record:{inc.id}:L03]")
    lines.append(f"Timeline: generated from the Record status changes and approved actions [record:{inc.id}:timeline]")
    for s in inc.chain[:-1]:
        lines.append(f"Contributing factor: {s} upstream of {inc.symptom} [record:{inc.id}:L07]")
    for s in inc.chain or [inc.symptom]:
        o = g.nodes[s].owner if s in g.nodes else None
        lines.append(f"Action owner for {s}: {o}" if o else f"Action for {s}: no owner; {s} has no owning team in the catalogue")
    if not inc.confirmed:
        lines.append("Open question: the cause was never confirmed; the post-mortem meeting decides what to record")
    return {"incident": inc.id, "lines": lines, "blame_hits": [l for l in lines if BLAME.search(l)]}


def blame_lint(text: str) -> list[str]:
    return [m.group(0) for m in BLAME.finditer(text)]


def contradiction(inc: PMIncident) -> str:
    """'consistent' | 'contradicts' | 'cannot check'."""
    if not inc.confirmed:
        return "cannot check"
    if inc.pm_cause not in inc.chain:
        return "contradicts"
    return "consistent"


# ---- mining ---------------------------------------------------------------------------------------------
def mine(year_: list[PMIncident], g: ServiceGraph) -> dict:
    stated = Counter(i.pm_cause for i in year_)
    root = Counter(i.chain[0] for i in year_ if i.chain)
    mentions = Counter()
    names = sorted(g.nodes, key=len, reverse=True)
    for i in year_:
        seen = set()
        for n in names:
            if re.search(rf"\b{re.escape(n)}\b", i.pm_text):
                seen.add(n)
        mentions.update(seen)
    causal_front = {f: sum(1 for i in year_ if f in i.pm_text and f in i.chain) for f in FRONT}
    tc = [i for i in year_ if i.chain[:1] == ["token-cache"]]
    tc_actions = [a for i in tc for a in i.actions]
    # Added while writing the chapter (not declared): the share of each root's actions that were
    # filed against the root service itself.
    on, tot = Counter(), Counter()
    for i in year_:
        if i.chain:
            for a in i.actions:
                tot[i.chain[0]] += 1
                on[i.chain[0]] += a["service"] == i.chain[0]
    actions_on_root = {"token-cache": [on["token-cache"], tot["token-cache"]],
                       "all_other_roots": [sum(on.values()) - on["token-cache"], sum(tot.values()) - tot["token-cache"]],
                       "lowest_share_min5": sorted(([r, on[r], tot[r]] for r in tot if tot[r] >= 5), key=lambda x: x[1] / x[2])[:4]}
    return {
        "actions_on_root": actions_on_root,
        "stated_top": stated.most_common(5), "root_top": root.most_common(5), "mention_top": mentions.most_common(5),
        "front_mentions": {f: mentions[f] for f in FRONT}, "front_causal": causal_front,
        "token_cache": {"incidents": len(tc), "share": round(len(tc) / len(year_), 3),
                        "callers": sorted({i.symptom for i in tc}),
                        "stated_rank": rank(stated, "token-cache"), "root_rank": rank(root, "token-cache"),
                        "mention_rank": rank(mentions, "token-cache"), "mentions": mentions["token-cache"],
                        "actions": len(tc_actions),
                        "actions_owned_by_callers": sum(1 for a in tc_actions if a["service"] in TC_CALLERS),
                        "actions_on_token_cache": sum(1 for a in tc_actions if a["service"] == "token-cache")},
    }


def rank(c: Counter, k: str) -> int | None:
    for r, (n, _) in enumerate(c.most_common(), 1):
        if n == k:
            return r
    return None


def slow_fixes(year_: list[PMIncident], window_days: int = 90) -> dict:
    """Closed actions followed by a recurrence of the same root within the window."""
    by_root = defaultdict(list)
    for i in year_:
        if i.chain:
            by_root[i.chain[0]].append(i)
    closed_then_recurred = Counter()
    closed = Counter()
    for root, incs in by_root.items():
        for i in incs:
            for a in i.actions:
                if a["closed"] and a["closed_on"]:
                    closed[root] += 1
                    if any(a["closed_on"] < j.date <= a["closed_on"] + dt.timedelta(days=window_days) for j in incs):
                        closed_then_recurred[root] += 1
    return {"closed": dict(closed), "recurred": dict(closed_then_recurred),
            "top": closed_then_recurred.most_common(3)}
