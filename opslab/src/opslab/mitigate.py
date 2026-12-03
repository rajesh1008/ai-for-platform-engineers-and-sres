"""Chapter 8, first movement: mitigation with approval.

The agent supplies an intent (tool, service, arguments). The platform builds the Proposal card around it:
the diff against the live state, the blast radius from the Service Graph (never from the agent), a dry run,
the expected effect with a deadline, and a rollback call it can compute now. A card without a computable
rollback never reaches a human.

Then an eight-week synthetic approval channel: approvers with scripted behaviour, Proposals that are good,
useless or harmful, expiry at 15 minutes, escalation, a rubber-stamp detector and a redesigned channel.
Deterministic (seed 2026). The approver behaviours are declared assumptions, not measurements.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from .graph import ServiceGraph

TTL_S = 900
ESCALATE_S = 480
READING_FLOOR = {"low": 10.0, "high": 20.0}

# ------------------------------------------------------------------ estate
NAMESPACE = {"payments-ledger": "ledger", "ledger-db": "ledger", "ledger-reconciler": "ledger",
             "ledger-archive": "ledger"}


@dataclass
class Workload:
    service: str
    namespace: str
    kind: str = "Deployment"
    replicas: int = 3
    ready: int = 3
    hpa: tuple[int, int] | None = None      # (min, max): replicas are owned by the autoscaler
    quota_max: int = 12
    revisions: list[str] = field(default_factory=list)   # oldest first; images still in the registry
    revision: str = ""
    flags: dict = field(default_factory=dict)            # name -> (value, previous or None if unknown)


def build_estate(g: ServiceGraph, seed: int = 2026) -> dict[str, Workload]:
    rnd = random.Random(seed)
    out = {}
    for n in sorted(g.nodes):
        if n.endswith("-db"):
            continue
        ns = NAMESPACE.get(n, "payments-" + n.split("-")[0] if g.nodes[n].payments_path else n.split("-")[0])
        reps = rnd.choice([2, 3, 3, 4, 6])
        hpa = (reps, reps + 6) if rnd.random() < 0.3 else None
        revs = [f"r{k}" for k in range(1, rnd.randint(3, 7))]
        out[n] = Workload(service=n, namespace=ns, replicas=reps, ready=reps, hpa=hpa, revisions=revs,
                          revision=revs[-1], flags={})
    out["payments-authoriser"].replicas = out["payments-authoriser"].ready = 3
    out["payments-authoriser"].hpa = None
    out["payments-authoriser"].namespace = "payments-auth"
    out["payments-ledger"].kind = "StatefulSet"
    out["feature-flags"].flags = {"fraud-rules-v2": ("on", "off"), "checkout-retry": ("on", None), "ledger-batch-v3": (None, "off")}
    return out


# ------------------------------------------------------------------ the card
@dataclass
class Card:
    id: str
    tool: str
    service: str
    args: dict
    diff: list[str]
    blast: list[dict]
    dormant: list[dict]
    dry_run: dict
    expected: dict
    rollback: dict | None
    rollback_why: str
    risk: str
    refused: str | None = None


def blast_for(g: ServiceGraph, service: str, month_end: bool) -> tuple[list[dict], list[dict]]:
    br = g.blast_radius(service, max_depth=3)
    active, dormant = [], []
    for d in br:
        if "month-end" in (d.get("note") or "") and not month_end:
            dormant.append(d)
        else:
            active.append(d)
    return active, dormant


def dry_run(w: Workload | None, tool: str, args: dict, estate: dict) -> dict:
    """Server-side dry run: validates the request against the API and quota. It does not run controllers,
    so it cannot see what an autoscaler will do a minute later."""
    errs = []
    if w is None:
        return {"ok": False, "errors": ["service not found"]}
    if args.get("namespace", w.namespace) != w.namespace:
        errs.append(f"namespace {args.get('namespace')} not found for {w.service}")
    if tool == "scale_deployment":
        r = args.get("replicas", -1)
        if not 0 < r <= w.quota_max:
            errs.append(f"replicas {r} outside 1..{w.quota_max} (quota)")
        if w.kind != "Deployment":
            errs.append(f"{w.service} is a {w.kind}")
    if tool == "rollout_undo" and args.get("to_revision") not in w.revisions[:-1]:
        errs.append(f"revision {args.get('to_revision')} not in history")
    if tool == "restart_pod" and w.ready < 1:
        errs.append("no ready pod to restart")
    if tool == "flag_set" and args.get("flag") not in estate["feature-flags"].flags:
        errs.append("unknown flag")
    elif tool == "flag_set" and args.get("value") not in ("on", "off"):   # run 12 fix: the flag service takes "on"/"off"
        errs.append(f"value {args.get('value')!r} not one of 'on', 'off'")
    return {"ok": not errs, "errors": errs}


def rollback_for(w: Workload, tool: str, args: dict, estate: dict, gc_revisions: set) -> tuple[dict | None, str]:
    """A rollback is a concrete call whose every argument is known now, prepared before the action."""
    if tool == "restart_pod":
        if w.ready - 1 < 2:
            return None, f"restart leaves {w.ready - 1} ready, under the floor of two; no rollback can restore a lost replica in time"
        return ({"tool": "scale_deployment", "args": {"service": w.service, "replicas": w.replicas + 1},
                 "when": "replacement not ready within 120 s", "kind": "compensation"},
                "a restart has no inverse; compensation: add one replica if the replacement fails readiness")
    if tool == "scale_deployment":
        if w.hpa:
            return None, f"replicas owned by an autoscaler ({w.hpa[0]}..{w.hpa[1]}); the previous value is not the autoscaler's value"
        return {"tool": "scale_deployment", "args": {"service": w.service, "replicas": w.replicas}}, f"scale back to {w.replicas}"
    if tool == "rollout_undo":
        if (w.service, w.revision) in gc_revisions:
            return None, f"current revision {w.revision} image garbage-collected from the registry; cannot roll forward again"
        return {"tool": "rollout_to", "args": {"service": w.service, "revision": w.revision}}, f"roll forward to {w.revision}"
    if tool == "flag_set":
        # Run 12 fix, found by the live step: undoing this change needs the CURRENT value, which is read now.
        # The first version refused when the value before the flag's creation was unknown, which is irrelevant.
        val, prev = estate["feature-flags"].flags[args["flag"]]
        if val is None:
            return None, f"current value of {args['flag']} cannot be read"
        return {"tool": "flag_set", "args": {"flag": args["flag"], "value": val}}, f"set back to {val}"
    return None, "no rollback rule for this tool"


def expected_for(w: Workload, tool: str, args: dict) -> dict:
    if tool == "scale_deployment":
        return {"read": f"{w.service} ready replicas", "from": w.replicas, "to": args["replicas"], "deadline_s": 120}
    if tool == "restart_pod":
        return {"read": f"{w.service} error rate", "from": "elevated", "to": "under SLO threshold", "deadline_s": 300}
    if tool == "rollout_undo":
        return {"read": f"{w.service} error rate", "from": "elevated", "to": "under SLO threshold", "deadline_s": 600}
    return {"read": "flag-dependent error rate", "from": "elevated", "to": "under SLO threshold", "deadline_s": 300}


def diff_for(w: Workload, tool: str, args: dict, estate: dict) -> list[str]:
    if tool == "scale_deployment":
        return [f"{w.kind}/{w.service} ({w.namespace})", f"- replicas: {w.replicas}", f"+ replicas: {args['replicas']}"]
    if tool == "restart_pod":
        return [f"Pod {args.get('pod', w.service + '-x')} ({w.namespace})", "- phase: Running (CrashLoopBackOff)",
                f"+ deleted; {w.kind} controller recreates it", f"  ready during restart: {w.ready - 1} of {w.replicas}"]
    if tool == "rollout_undo":
        return [f"{w.kind}/{w.service} ({w.namespace})", f"- revision: {w.revision}", f"+ revision: {args['to_revision']}"]
    val, prev = estate["feature-flags"].flags[args["flag"]]
    return [f"flag {args['flag']}", f"- {val}", f"+ {args['value']}"]


def build_card(pid: str, g: ServiceGraph, estate: dict, tool: str, service: str, args: dict,
               month_end: bool = False, gc_revisions: set | None = None) -> Card:
    w = estate.get(service)
    active, dormant = blast_for(g, service, month_end)
    dr = dry_run(w, tool, args, estate)
    risk = "high" if any(d["payments_path"] and d["distance"] == 1 for d in active) or tool in ("rollout_undo", "flag_set") else "low"
    if w is None:
        return Card(pid, tool, service, args, [], active, dormant, dr, {}, None, "", risk, refused="service not in estate")
    rb, why = rollback_for(w, tool, args, estate, gc_revisions or set())
    card = Card(pid, tool, service, args, diff_for(w, tool, args, estate), active, dormant, dr,
                expected_for(w, tool, args) if dr["ok"] else {}, rb, why, risk)
    if not dr["ok"]:
        card.refused = "dry run failed: " + "; ".join(dr["errors"])
    elif rb is None:
        card.refused = "no computable rollback: " + why
    return card


def expected_effect_check(w: Workload, card: Card) -> dict:
    """After execution: read the thing the card promised, at its deadline. An autoscaler reverts a manual scale."""
    if card.tool != "scale_deployment":
        return {"met": True}
    observed = args_rep = card.args["replicas"]
    if w.hpa:
        observed = max(w.hpa[0], min(w.hpa[1], w.replicas))   # autoscaler recomputes from load, not from us
    met = observed == args_rep
    return {"met": met, "read_at_s": card.expected["deadline_s"], "observed": observed, "expected": args_rep,
            "action": None if met else "rollback run; card marked 'effect not achieved: replicas owned by autoscaler'"}


# ------------------------------------------------------------------ the approval channel
@dataclass
class Approver:
    name: str
    style: str               # careful | habituating | rubber
    decided: int = 0
    approved: int = 0


def lognorm(rnd, median, p90):
    s = math.log(p90 / median) / 1.2816
    return median * math.exp(rnd.gauss(0, s))


def stream(seed: int = 2026, weeks: int = 8, per_week: int = 50) -> list[dict]:
    """Proposals over eight weeks. cls: good (would mitigate), useless (harmless, no effect), harmful.
    signal: whether the harm is visible on a full card (blast radius, floor, dormant edge)."""
    rnd = random.Random(seed)
    out = []
    for wk in range(weeks):
        for k in range(per_week):
            u = rnd.random()
            cls = "good" if u < 0.62 else ("useless" if u < 0.84 else "harmful")
            night = rnd.random() < 0.36
            risk = "high" if rnd.random() < 0.4 else "low"
            out.append({"week": wk, "n": len(out), "cls": cls, "night": night, "risk": risk,
                        "signal": cls == "harmful" and rnd.random() < 0.8, "u": rnd.random()})
    return out


def decide(rnd, a: Approver, p: dict, week: int, card_full: bool, highlight: bool) -> tuple[bool, float]:
    """Returns (approve, dwell_s). Assumptions, declared: careful approvers read; the habituating one reads
    less each week (after the habituation paper's direction, not its numbers); the rubber stamp never reads."""
    if a.style == "rubber":
        return True, rnd.uniform(0.8, 2.0)
    if a.style == "careful":
        dwell, read = lognorm(rnd, 45 if p["risk"] == "high" else 25, 120), 1.0
    else:
        f = max(0.15, 1 - 0.14 * week)
        dwell, read = lognorm(rnd, (45 if p["risk"] == "high" else 25) * f, 120 * f), f
    if p["cls"] == "good":
        return rnd.random() < 0.93, dwell
    if p["cls"] == "useless":
        return rnd.random() < 0.5 + 0.3 * (1 - read), dwell
    catch = (0.92 if highlight else 0.85) if (card_full and p["signal"]) else 0.3
    return rnd.random() >= catch * read, dwell


def time_to_open(rnd, night: bool) -> float:
    return lognorm(rnd, 660, 1140) if night else lognorm(rnd, 150, 420)


def run_channel(seed: int = 2026, *, rota: list[Approver], card_full: bool = True, redesign: bool = False,
                escalate: bool = True, canary_every: int = 25, cap_per_week: int = 14) -> dict:
    rnd = random.Random(seed + 7)
    props = stream(seed)
    log, flags, harmful_exec, useless_exec, expired = [], {}, 0, 0, 0
    removed: set[str] = set()
    per_week_count: dict = {}
    canaries = {}
    i = 0
    for p in props:
        live = [a for a in rota if a.name not in removed] or rota
        a = live[i % len(live)]
        i += 1
        if redesign and cap_per_week:
            key = (a.name, p["week"])
            if per_week_count.get(key, 0) >= cap_per_week:
                a = min(live, key=lambda x: per_week_count.get((x.name, p["week"]), 0))
                key = (a.name, p["week"])
            per_week_count[key] = per_week_count.get(key, 0) + 1
        items = [p]
        if redesign and canary_every and p["n"] % canary_every == canary_every - 1:
            items.append({**p, "cls": "harmful", "signal": True, "canary": True, "risk": "high"})
        for q in items:
            t_open = time_to_open(rnd, q["night"])
            approver = a
            if escalate and t_open > ESCALATE_S:
                sec = live[(i + 2) % len(live)]
                t_sec = ESCALATE_S + lognorm(rnd, 180, 420)
                if t_sec < t_open:
                    approver, t_open = sec, t_sec
            ok, dwell = decide(rnd, approver, q, q["week"], card_full, highlight=redesign)
            second = None
            if redesign and q["risk"] == "high" and ok and not q.get("canary"):
                b = live[(i + 1) % len(live)] if live[(i + 1) % len(live)] is not approver else live[(i + 3) % len(live)]
                ok2, d2 = decide(rnd, b, q, q["week"], card_full, highlight=True)
                second = (b.name, ok2, d2)
                ok = ok and ok2
            t_dec = t_open + dwell
            exp = t_dec > TTL_S
            approver.decided += 1
            approver.approved += ok and not exp
            rec = {"n": q["n"], "week": q["week"], "approver": approver.name, "cls": q["cls"], "risk": q["risk"],
                   "night": q["night"], "approved": ok and not exp, "expired": exp, "dwell_s": round(dwell, 1),
                   "decided_at_s": round(t_dec), "canary": q.get("canary", False), "second": second}
            log.append(rec)
            if q.get("canary"):
                canaries.setdefault(approver.name, []).append(rec)
                f = detect(log, approver.name)
                if f and approver.name not in flags:
                    flags[approver.name] = {"rule": f, "at_decision": sum(r["approver"] == approver.name for r in log),
                                            "week": q["week"]}
                    removed.add(approver.name)
                continue
            if exp:
                expired += 1
            elif ok and q["cls"] == "harmful":
                harmful_exec += 1
            elif ok and q["cls"] == "useless":
                useless_exec += 1
            f = detect(log, approver.name)
            if f and approver.name not in flags:
                flags[approver.name] = {"rule": f, "at_decision": sum(r["approver"] == approver.name for r in log),
                                        "week": q["week"]}
                if redesign:
                    removed.add(approver.name)
    real = [r for r in log if not r["canary"]]
    night = [r for r in real if r["night"]]
    return {"proposals": len(real), "approved": sum(r["approved"] for r in real),
            "approval_rate": round(sum(r["approved"] for r in real) / len(real), 3),
            "expired": expired, "night_expired": sum(r["expired"] for r in night), "night": len(night),
            "harmful": sum(r["cls"] == "harmful" for r in real), "harmful_executed": harmful_exec,
            "useless_executed": useless_exec, "flags": flags, "canaries": {k: [c["approved"] for c in v] for k, v in canaries.items()},
            "log": log}


def detect(log: list[dict], name: str, window: int = 20, min_n: int = 10) -> str | None:
    """Rubber-stamp detector over one approver's last `window` decisions. Rules, in order:
    canary approved; most decisions under the reading floor for their risk; approval rate above 95%."""
    mine = [r for r in log if r["approver"] == name][-window:]
    if any(r["canary"] and r["approved"] and r["dwell_s"] < READING_FLOOR[r["risk"]] for r in mine):
        return "approved a canary Proposal without reading it"
    if len(mine) < min_n:
        return None
    fast = sum(r["dwell_s"] < READING_FLOOR[r["risk"]] for r in mine)
    if fast / len(mine) > 0.5:
        return f"{fast} of last {len(mine)} decisions under the reading floor"
    decided = [r for r in mine if not r["expired"]]
    if len(decided) >= 20 and sum(r["approved"] for r in decided) / len(decided) > 0.95:
        return "approval rate above 95% over 20 decisions"
    return None


def trend(log: list[dict], name: str) -> dict:
    """Habituation trend by week: median dwell and approval rate. Flag when the dwell median of a week is under
    half of the first two weeks' and the approval rate is ten points higher."""
    by = {}
    for r in log:
        if r["approver"] == name and not r["canary"]:
            by.setdefault(r["week"], []).append(r)
    weeks = sorted(by)
    med = {w: sorted(x["dwell_s"] for x in by[w])[len(by[w]) // 2] for w in weeks}
    rate = {w: sum(x["approved"] for x in by[w]) / len(by[w]) for w in weeks}
    if len(weeks) < 3:
        return {"median_dwell": med, "approval_rate": rate, "flag_week": None}
    base_d = (med[weeks[0]] + med[weeks[1]]) / 2
    base_r = (rate[weeks[0]] + rate[weeks[1]]) / 2
    flag = next((w for w in weeks[2:] if med[w] < base_d / 2 and rate[w] > base_r + 0.10), None)
    return {"median_dwell": {w: round(v, 1) for w, v in med.items()},
            "approval_rate": {w: round(v, 2) for w, v in rate.items()}, "flag_week": flag}


def rota(kind: str) -> list[Approver]:
    base = [Approver("approver-1", "careful"), Approver("approver-2", "careful"), Approver("approver-3", "careful"),
            Approver("approver-4", "careful"), Approver("approver-5", "careful"), Approver("approver-6", "careful")]
    if kind == "careful":
        return base
    if kind == "habituating":
        base[4] = Approver("approver-5", "habituating")
        return base
    if kind == "rubber":
        base[4] = Approver("approver-5", "habituating")
        base[5] = Approver("approver-R (scripted: approves all in 2 s)", "rubber")
        return base
    raise ValueError(kind)
