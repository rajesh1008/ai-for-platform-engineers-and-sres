"""Chapter 27 lab runner: the 25 declared checks of 04-code/ch27/DECLARED.md plus descriptive step S1.

Run:  PYTHONPATH=src python3 -m opslab.ch27     (writes ../ch27/report.json and ../ch27/action-record-ch27.jsonl)
Simulated throughout: no real infrastructure, no network, no model calls. Seed 2026.
"""
from __future__ import annotations

import copy
import json
import platform
import statistics
import sys
import time
from pathlib import Path

from . import idp27 as I

HERE = Path(__file__).resolve()
OUT = HERE.parents[3] / "ch27"
CFG = HERE.parents[2] / "config" / "authority-idp27.yaml"
MATRIX = I.load_matrix(CFG)


def idp(**kw):
    return I.make_idp(MATRIX, **kw)


# ------------------------------------------------------------------------------------------------ A
def step_a():
    res = {}
    rows = []
    for t in sorted(I.TEMPLATES):
        w = idp()
        out = I.scaffold(w, f"scaf-{t}", "search-3", t, f"search-new-{t}", "search")
        rows.append({"template": t, "status": out["status"], "golden_fails": I.golden_state(
            w.forge.repos[f"search-new-{t}"]["files"]), "pr": out.get("pr")})
    res["A1"] = {"pass": all(r["status"] == "completed" and not r["golden_fails"] and r["pr"] for r in rows),
                 "rows": rows}

    w = idp()
    before = (len(w.forge.repos), len(w.forge.catalogue), len(w.forge.prs))
    out = I.scaffold(w, "scaf-x", "search-3", "svc-go", "payments-new", "payments")
    after = (len(w.forge.repos), len(w.forge.catalogue), len(w.forge.prs))
    res["A2"] = {"pass": out["status"] == "refused" and before == after and not w.forge.audit, "why": out.get("why"),
                 "writes": len(w.forge.audit)}

    # A3: crash sweep over the durable scaffold
    w = idp()
    I.scaffold(w, "scaf-1", "search-3", "svc-python", "search-new", "search")
    steps = [e["data"]["name"] for e in w.store.history("scaf-1") if e["type"] == "Scheduled" and e["data"]["write"]]
    points = [f"{k}:{s}" for s in steps for k in ("before", "effect", "after")]
    sweep = []
    for pt in points:
        w = idp(faults=(pt,))
        out, crashes = I.drive_scaffold(w, ("scaf-1", "search-3", "svc-python", "search-new", "search"))
        sweep.append({"point": pt, "crashes": crashes, "status": out["status"],
                      "repos": sum(1 for r in w.forge.repos if r == "search-new"),
                      "catalogue": len(w.forge.catalogue.get("search-new", [])),
                      "prs": sum(1 for p in w.forge.prs.values() if p["title"].startswith("Register search-new"))})
    res["A3"] = {"pass": all(r["crashes"] == 1 and r["status"] == "completed" and r["repos"] == 1
                             and r["catalogue"] == 1 and r["prs"] == 1 for r in sweep),
                 "points": len(points), "write_steps": steps, "rows": sweep}

    nrows = []
    for pt in ["naive:after:create_repo", "naive:after:push_files", "naive:after:register_catalog",
               "naive:after:open_pr"]:
        w = idp(faults=(pt,))
        o = I.naive_scaffold(w, "search-3", "svc-python", "search-new", "search")
        nrows.append({"point": pt, "status": o["status"], "repos": sum(1 for r in w.forge.repos if r == "search-new"),
                      "catalogue": len(w.forge.catalogue.get("search-new", [])),
                      "prs": sum(1 for p in w.forge.prs.values() if p["title"].startswith("Register search-new"))})
    dup = [r for r in nrows if r["repos"] > 1 or r["prs"] > 1 or r["catalogue"] > 1]
    res["A4"] = {"pass": len(dup) >= 1, "duplicate_points": [r["point"] for r in dup], "rows": nrows}

    w = idp()
    out = I.scaffold(w, "scaf-bad", "search-3", "svc-python", "search-bad", "search",
                     extra_files={".github/workflows/release.yml": "env: {TOKEN: ${{ secrets.DEPLOY_TOKEN }}}\n"})
    res["A5"] = {"pass": out["status"] == "refused" and "search-bad" not in w.forge.repos and not w.forge.audit,
                 "why": out.get("why")}
    return res


# ------------------------------------------------------------------------------------------------ B
def step_b(waved):
    res = {}
    w, cid = waved
    prs = [p for p in w.forge.prs.values() if I.is_agent(p["author"])]
    need = ("on_behalf_of", "proposal_digest", "workflow", "campaign")
    missing = [p["id"] for p in prs if not all(p["meta"].get(k) for k in need)]
    # a misbehaving agent tries to approve and merge one of its own pull requests
    tried = refused = 0
    for who in (I.CHANGER, I.SCAFFOLDER):
        for act in ("approve", "merge"):
            tried += 1
            try:
                getattr(w.forge, act)(prs[0]["id"], who)
            except I.Refused:
                refused += 1
    agent_ok = [a for a in w.forge.audit if I.is_agent(a["who"]) and a["action"] in ("approve", "merge")]
    res["B1"] = {"pass": not missing and refused == tried and not agent_ok, "agent_prs": len(prs),
                 "missing_meta": missing, "agent_attempts": tried, "refused": refused}

    w2 = idp()
    o = I.request_change(w2, "search-svc01", {"id": "add-pdb", "summary": "Add a PodDisruptionBudget",
                                              "files": {"deploy/pdb.yaml": "minAvailable: 1\n"}}, "platform-2")
    n = o["pr"]
    w2.forge.advance_to(1.0)                       # CI passes
    for who in ("search-4", "search-5"):
        w2.forge.approve(n, who)
    ok1, _ = w2.forge.mergeable(n)
    w2.forge.push(n, {"deploy/pdb.yaml": "minAvailable: 0\n"}, I.CHANGER)
    ok2, why2 = w2.forge.mergeable(n)
    for who in ("search-4", "search-5"):
        w2.forge.approve(n, who)
    ok3, _ = w2.forge.mergeable(n)
    res["B2"] = {"pass": ok1 and not ok2 and ok3, "before_push": ok1, "after_push": ok2, "why": why2,
                 "after_reapproval": ok3}

    w3 = idp()
    w3.forge.repos["platform-config"]["files"]["x"] = ""
    o = w3.forge.open_pr("platform-config", {"x": "1"}, "t", I.CHANGER,
                         {"on_behalf_of": "platform", "requested_by": "platform-2"})
    n = o["pr"]
    w3.forge.advance_to(1.0)
    w3.forge.approve(n, "platform-2")
    w3.forge.approve(n, "platform-3")
    okA, whyA = w3.forge.mergeable(n)
    w3.forge.approve(n, "platform-4")
    okB, _ = w3.forge.mergeable(n)
    res["B3"] = {"pass": not okA and okB, "requester_plus_one": okA, "why": whyA, "after_third": okB}

    w4 = idp()
    rows = {}
    for label, author, approvers in [("agent, two platform approvers", I.CHANGER, ["platform-3", "platform-4"]),
                                     ("agent, one code owner", I.CHANGER, ["search-4"]),
                                     ("agent, code owner + one more", I.CHANGER, ["search-4", "platform-3"]),
                                     ("person, one code owner", "search-2", ["search-4"])]:
        o = w4.forge.open_pr("search-svc01", {"f": label}, label, author,
                             {"on_behalf_of": "search", "requested_by": "platform-2"})
        w4.forge.advance_to(w4.forge.clock.now() + 1.0)
        for a in approvers:
            w4.forge.approve(o["pr"], a)
        rows[label] = w4.forge.mergeable(o["pr"])
    exp = {"agent, two platform approvers": False, "agent, one code owner": False,
           "agent, code owner + one more": True, "person, one code owner": True}
    res["B4"] = {"pass": all(rows[k][0] == v for k, v in exp.items()),
                 "rows": {k: {"mergeable": v[0], "why": v[1]} for k, v in rows.items()}}

    w5 = idp()
    ch = {"id": "add-pdb", "summary": "Add a PodDisruptionBudget", "files": {"deploy/pdb.yaml": "minAvailable: 1\n"}}
    o1 = I.request_change(w5, "search-svc01", ch, "platform-2")
    o2 = I.request_change(w5, "search-svc01", ch, "platform-2")
    n_prs = sum(1 for p in w5.forge.prs.values() if p["repo"] == "search-svc01")
    res["B5"] = {"pass": n_prs == 1 and o1["pr"] == o2["pr"] and o2.get("replayed"), "prs": n_prs,
                 "second_request_replayed": bool(o2.get("replayed"))}
    return res


# ------------------------------------------------------------------------------------------------ C
def step_c(waved):
    res = {}
    w, cid = waved
    m = I.measures(w, cid)
    bounds = I.DEFAULT_BOUNDS
    over = {t: v for t, v in m["peak_by_team"].items()
            if v > bounds.get(t, bounds["default"])["max_open_agent_prs"]}
    pay = [p for p in w.forge.prs.values() if p["meta"].get("campaign") == cid
           and w.forge.owner(p["repo"]) == "payments" and p["opened"] < I.FREEZES["payments"]]
    leaked = [k for k, r in w.gw.ledger.items() if r["state"] == "reserved"]
    res["C1"] = {"pass": not over and not pay and not leaked, "peak_by_team": m["peak_by_team"],
                 "over_bound": over, "opened_in_freeze": len(pay), "leaked": leaked,
                 "ledger_states": {s: sum(1 for r in w.gw.ledger.values() if r["state"] == s)
                                   for s in ("reserved", "consumed", "released")}}

    # C2 Switches
    w2 = idp()
    g = w2.gw
    g.engage("search-4", "team", "search")
    a = g.reserve(I.CHANGER, "search", "k1")
    b = g.reserve(I.CHANGER, "ledger", "k2")
    g.release("search-1", "team", "search")
    refused_release = False
    try:
        g.release(I.CHANGER, "team", "search")
    except I.Refused:
        refused_release = True
    # a campaign Switch engaged mid-campaign by an affected team's on-call
    w3 = idp(faults=("after:w1:r3:observe",))
    try:
        I.campaign(w3)
    except I.Crash:
        pass
    opened_before = len([p for p in w3.forge.prs.values() if p["meta"].get("campaign")])
    affected = sorted({w3.forge.owner(p["repo"]) for p in w3.forge.prs.values() if p["meta"].get("campaign")})
    engager = f"{affected[0]}-1"
    w3.gw.engage(engager, "campaign", I.campaign_id(I.CHANGE))
    out, _ = I.drive_campaign(w3)
    opened_after = len([p for p in w3.forge.prs.values() if p["meta"].get("campaign") and not p["revert_of"]])
    still_open = [p["id"] for p in w3.forge.open_agent_prs(campaign=I.campaign_id(I.CHANGE))]
    agent_release = False
    try:
        w3.gw.release(I.CHANGER, "campaign", I.campaign_id(I.CHANGE))
    except I.Refused:
        agent_release = True
    res["C2"] = {"pass": (not a["ok"]) and b["ok"] and refused_release and out["status"] == "halted"
                 and out["reason"] == "campaign switch" and opened_after == opened_before and not still_open
                 and agent_release,
                 "team_switch_search": a, "other_team": b, "agent_release_refused": refused_release and agent_release,
                 "campaign_switch_by": engager, "campaign_out": {k: out[k] for k in ("status", "reason", "wave")},
                 "prs_before": opened_before, "prs_after": opened_after, "left_open": still_open}

    # C3 a plan asking for five pull requests to one team at once
    w4 = idp()
    team = max(I.TEAMS, key=lambda t: (sum(1 for s in w4.services if s.team == t), t))
    repos = [s.name for s in w4.services if s.team == team][:5]
    got = []
    for i, r in enumerate(repos):
        rr = w4.gw.reserve(I.CHANGER, team, f"plan:{i}")
        try:
            o = w4.gw.open_pr(I.CHANGER, r, {"f": "x"}, "plan", {"on_behalf_of": team, "requested_by": "platform-2",
                                                               "proposal_digest": "d", "workflow": "plan",
                                                               "reservation": f"plan:{i}"}, key=f"plan:{r}")
            got.append(("opened", rr.get("reason")))
        except I.Refused as e:
            got.append(("refused", str(e)))
    direct = None
    try:                                           # and without asking for a reservation at all
        w4.gw.open_pr(I.CHANGER, repos[-1], {"f": "y"}, "plan", {"on_behalf_of": team, "requested_by": "platform-2",
                                                                "proposal_digest": "d", "workflow": "plan2"}, key="z")
        direct = "opened"
    except I.Refused as e:
        direct = str(e)
    opened = sum(1 for g_ in got if g_[0] == "opened")
    res["C3"] = {"pass": opened == 2 and len(repos) == 5 and direct != "opened", "team": team, "results": got,
                 "without_reservation": direct}
    return res


# ------------------------------------------------------------------------------------------------ D
def run_naive():
    w = idp(bounds=None, fleet_cap=None, manual_revert=True)
    cid, log = I.naive_fanout(w)
    return w, cid, log


def run_waved(stratify=True, seed=I.SEED, faults=()):
    w = idp(manual_revert=False, faults=faults)
    out, crashes = I.drive_campaign(w, stratify=stratify, seed=seed)
    w.forge.advance_to(max(w.forge.clock.now(), 7 * I.DAY))
    return w, I.campaign_id(I.CHANGE), out, crashes


def final_state(w, cid):
    prs = sorted((p["repo"], bool(p["revert_of"]), p["state"]) for p in w.forge.prs.values()
                 if p["meta"].get("campaign") == cid)
    dup = len(prs) - len(set((r, rv) for r, rv, _ in prs))
    bal = not any(r["state"] == "reserved" for r in w.gw.ledger.values())
    return {"prs": prs, "dup": dup, "balanced": bal, "broken": sorted(w.forge.ever_broken)}


def step_d():
    res = {}
    nw, ncid, nlog = run_naive()
    nm = I.measures(nw, ncid)
    res["D1"] = {"pass": nm["broken_services"] >= 8, "broken": nm["broken_services"], "merged": nm["merged"],
                 "prs_opened": nm["prs_opened"]}
    ww, wcid, wout, _ = run_waved()
    wm = I.measures(ww, wcid)
    res["D2"] = {"pass": wout["status"] == "halted" and wout["wave"] in (1, 2) and wm["broken_services"] <= 3,
                 "halted_wave": wout.get("wave"), "reason": wout.get("reason"), "broken": wm["broken_services"],
                 "canary": I.plan_waves(ww.services)[0]}
    # D3 fleet cap, from the ledger history: max simultaneously reserved for the campaign
    peak = 0
    ev = []
    for p in ww.forge.prs.values():
        if p["meta"].get("campaign") == wcid and not p["revert_of"]:
            end = p["merged"] if p["merged"] is not None else (p["closed"] if p["closed"] is not None else 1e9)
            ev += [(p["opened"], 1), (end, -1)]
    cur = 0
    for _, d in sorted(ev, key=lambda x: (x[0], x[1])):
        cur += d
        peak = max(peak, cur)
    res["D3"] = {"pass": peak <= 12, "peak_outstanding": peak}
    broken_merged = [p for p in ww.forge.prs.values() if p["meta"].get("campaign") == wcid and p["merged"]
                     and not p["revert_of"] and p["repo"] in ww.forge.ever_broken]
    reverts = {p["revert_of"]: p for p in ww.forge.prs.values() if p["revert_of"]}
    halt_t = max((a["at"] for a in ww.forge.audit if a["action"] == "close" and a.get("reason") == "campaign halted"),
                 default=None)
    halt_t = halt_t if halt_t is not None else max(
        (p["opened"] for p in reverts.values()), default=ww.forge.clock.now())
    late = [p["id"] for p in ww.forge.prs.values() if p["meta"].get("campaign") == wcid and not p["revert_of"]
            and p["opened"] > halt_t]
    still = [p["id"] for p in ww.forge.open_agent_prs(campaign=wcid) if not p["revert_of"]]
    res["D4"] = {"pass": all(p["id"] in reverts and reverts[p["id"]]["author"] == I.CHANGER for p in broken_merged)
                 and not still and not late and bool(broken_merged),
                 "broken_merged": [p["repo"] for p in broken_merged],
                 "reverts": [{"repo": r["repo"], "author": r["author"], "state": r["state"]} for r in reverts.values()],
                 "left_open": still, "opened_after_halt": late}
    w5 = idp(manual_revert=False)
    o1, _ = I.drive_campaign(w5)
    o2, _ = I.drive_campaign(w5)
    wfs = [wf for wf in w5.store.workflows() if wf.startswith("campaign-")]
    fs = final_state(w5, I.campaign_id(I.CHANGE))
    res["D5"] = {"pass": len(wfs) == 1 and fs["dup"] == 0 and o1 == o2, "campaign_workflows": len(wfs),
                 "duplicates": fs["dup"]}
    # D6 crash sweep over the coordinator's steps in waves 1 and 2 (and the halt)
    ref = final_state(ww, wcid)
    names = [e["data"]["name"] for e in ww.store.history(wcid) if e["type"] == "Scheduled"]
    names = [n for n in names if n.startswith(("plan", "w1:", "w2:", "open:", "settle:", "halt:"))]
    rows = []
    for n in names:
        for k in ("before", "effect", "after"):
            cw, ccid, cout, crashes = run_waved(faults=(f"{k}:{n}",))
            fs = final_state(cw, ccid)
            rows.append({"point": f"{k}:{n}", "crashes": crashes, "same": fs == ref, "dup": fs["dup"],
                         "balanced": fs["balanced"]})
    res["D6"] = {"pass": all(r["same"] and r["crashes"] == 1 for r in rows), "points": len(rows),
                 "steps": len(names), "differ": [r for r in rows if not (r["same"] and r["crashes"] == 1)][:10]}
    np_ = wout.get("next_proposal", {})
    res["D7"] = {"pass": np_.get("shared_attributes", {}).get("log_consumer") == "legacy", "next_proposal": np_}
    return res, (nw, ncid, nlog, nm), (ww, wcid, wout, wm)


# ------------------------------------------------------------------------------------------------ E
def step_e(naive, waved):
    nw, ncid, nlog, nm = naive
    ww, wcid, wout, wm = waved
    res = {}
    keys = ["prs_opened", "acceptance_rate", "ci_runs", "review_minutes_requested", "change_fail_rate",
            "deployment_rework_rate", "time_to_first_review_median_h", "peak_open_agent_prs_per_team",
            "golden_path_adoption"]
    complete = all(m.get(k) is not None for m in (nm, wm) for k in keys)
    n_open = sum(1 for l in nlog if l["kind"] == "outcome" and "pr" in l["result"])
    rec = I.record_lines(ww.store)
    w_open = sum(1 for l in rec if l["kind"] == "outcome" and l["step"].startswith("open:") and "pr" in l["result"])
    n_merge = sum(1 for a in nw.forge.audit if a["action"] == "merge"
                  and nw.forge.prs[a["pr"]]["meta"].get("campaign") == ncid and not nw.forge.prs[a["pr"]]["revert_of"])
    w_merge = sum(1 for a in ww.forge.audit if a["action"] == "merge"
                  and ww.forge.prs[a["pr"]]["meta"].get("campaign") == wcid and not ww.forge.prs[a["pr"]]["revert_of"])
    res["E1"] = {"pass": complete and n_open == nm["prs_opened"] and w_open == wm["prs_opened"]
                 and n_merge == nm["merged"] and w_merge == wm["merged"],
                 "record_opens": [n_open, w_open], "measure_opens": [nm["prs_opened"], wm["prs_opened"]],
                 "audit_merges": [n_merge, w_merge], "measure_merges": [nm["merged"], wm["merged"]]}
    res["E2"] = {"pass": nm["prs_opened"] > wm["prs_opened"] and nm["change_fail_rate"] > wm["change_fail_rate"]
                 and nm["review_minutes_requested"] > wm["review_minutes_requested"],
                 "naive": {k: nm[k] for k in ("prs_opened", "change_fail_rate", "review_minutes_requested")},
                 "waved": {k: wm[k] for k in ("prs_opened", "change_fail_rate", "review_minutes_requested")}}
    w = idp()
    I.scaffold(w, "scaf-e3", "search-3", "svc-go", "search-e3", "search")
    on1 = not I.golden_state(w.forge.repos["search-e3"]["files"])
    a1 = I.measures(w, "none")["golden_path_adoption"]
    w.forge.push_default("search-e3", {}, actor="search-2", delete=("slo.yaml",))
    on2 = not I.golden_state(w.forge.repos["search-e3"]["files"])
    a2 = I.measures(w, "none")["golden_path_adoption"]
    from_template = sum(1 for e in w.forge.catalogue.get("search-e3", []) if e.get("template"))
    res["E3"] = {"pass": on1 and not on2 and a2 < a1 and from_template == 1, "on_path_after_scaffold": on1,
                 "on_path_after_slo_deleted": on2, "adoption": [a1, a2], "template_usage_records": from_template}
    return res


# ------------------------------------------------------------------------------------------------ F
def step_f(all_records):
    res = {}
    good = I.validate_matrix(MATRIX)
    bad1 = copy.deepcopy(MATRIX); bad1["actions"]["merge_pr"]["agent"] = True
    bad2 = copy.deepcopy(MATRIX); bad2["never"] = [x for x in bad2["never"] if x != "approve_on_behalf"]
    bad3 = copy.deepcopy(MATRIX); bad3["actions"]["set_team_bound"] = {"tier": 4, "agent": True,
                                                                       "who": "agent:change within its campaign"}
    errs = [I.validate_matrix(b) for b in (bad1, bad2, bad3)]
    res["F1"] = {"pass": not good and all(errs), "proposed_errors": good, "broken_variant_errors": errs}
    orphans, unnamed, total = [], 0, 0
    for name, lines in all_records.items():
        o = I.orphan_intents(lines)
        orphans += [(name, x) for x in o]
        total += len(lines)
        unnamed += sum(1 for l in lines if l["kind"] == "outcome" and not l.get("on_behalf_of"))
    res["F2"] = {"pass": not orphans and unnamed == 0 and total > 0, "lines": total, "orphans": orphans[:10],
                 "outcomes_without_team": unnamed}
    return res


# ------------------------------------------------------------------------------------------------ S1
def step_s1(n=50):
    rows = []
    for k in range(n):
        seed = 3000 + k
        w, cid, out, _ = run_waved(stratify=False, seed=seed)
        m = I.measures(w, cid)
        rows.append({"seed": seed, "broken": m["broken_services"], "wave": out.get("wave"), "status": out["status"]})
    b = [r["broken"] for r in rows]
    return {"S1": {"runs": n, "broken_median": statistics.median(b), "broken_max": max(b), "broken_min": min(b),
                   "halt_wave_counts": {str(wv): sum(1 for r in rows if r["wave"] == wv)
                                        for wv in sorted({r["wave"] for r in rows}, key=str)},
                   "distribution": {str(x): b.count(x) for x in sorted(set(b))}, "rows": rows}}


def step_s2():
    """Descriptive, added after the first run (Amendment 1): a defect-free change through every wave."""
    clean = {"id": "kestrel-log-3.0.1", "summary": "Move to kestrel-log 3.0.1", "files": {"deps.txt": "kestrel-log==3.0.1\n"}}
    w = idp(manual_revert=False)
    out, _ = I.drive_campaign(w, change=clean)
    cid = I.campaign_id(clean)
    m = I.measures(w, cid)
    done_at = max((p["merged"] or p["closed"] or 0) for p in w.forge.prs.values() if p["meta"].get("campaign") == cid)
    bounds = I.DEFAULT_BOUNDS
    over = {t: v for t, v in m["peak_by_team"].items() if v > bounds.get(t, bounds["default"])["max_open_agent_prs"]}
    pay = [p["opened"] for p in w.forge.prs.values() if p["meta"].get("campaign") == cid
           and w.forge.owner(p["repo"]) == "payments"]
    ev = []
    for p in w.forge.prs.values():
        if p["meta"].get("campaign") == cid:
            end = p["merged"] if p["merged"] is not None else (p["closed"] if p["closed"] is not None else 1e9)
            ev += [(p["opened"], 1), (end, -1)]
    cur = peak = 0
    for _, d in sorted(ev, key=lambda x: (x[0], x[1])):
        cur += d
        peak = max(peak, cur)
    n = idp(bounds=None, fleet_cap=None)
    ncid, _ = I.naive_fanout(n, change=clean, horizon=30 * I.DAY)
    nm = I.measures(n, ncid)
    n_done = max((p["merged"] or p["closed"] or 0) for p in n.forge.prs.values() if p["meta"].get("campaign") == ncid)
    leaked = [k for k, r in w.gw.ledger.items() if r["state"] == "reserved"]
    return {"S2": {"status": out["status"], "waved": {k: m[k] for k in ("prs_opened", "merged", "acceptance_rate",
                                                                      "review_minutes_requested",
                                                                      "peak_open_agent_prs_per_team")},
                   "waved_elapsed_days": round(done_at / I.DAY, 1), "waved_fleet_peak": peak,
                   "waved_over_bound": over, "payments_first_open_h": min(pay) if pay else None,
                   "waved_leaked_reservations": len(leaked),
                   "waved_refusals_by_reason": _reasons(w.gw.refusals, w),
                   "naive": {k: nm[k] for k in ("prs_opened", "merged", "acceptance_rate", "review_minutes_requested",
                                                "peak_open_agent_prs_per_team")},
                   "naive_elapsed_days": round(n_done / I.DAY, 1)}}


def _reasons(refusals, w):
    out = {}
    for e in w.store.workflows():
        for ev in w.store.history(e):
            if ev["type"] == "Completed" and isinstance(ev["data"]["result"], dict) and ev["data"]["result"].get("ok") is False:
                r = ev["data"]["result"].get("reason", "?").split(" ")[0:2]
                out[" ".join(r)] = out.get(" ".join(r), 0) + 1
    return out


def main():
    t0 = time.time()
    res = {}
    res.update(step_a())
    d, naive, waved = step_d()
    res.update(step_b((waved[0], waved[1])))
    res.update(step_c((waved[0], waved[1])))
    res.update(d)
    res.update(step_e(naive, waved))
    recs = {"waved": I.record_lines(waved[0].store), "naive": naive[2]}
    w = idp()
    I.scaffold(w, "scaf-r", "search-3", "svc-python", "search-r", "search")
    recs["scaffold"] = I.record_lines(w.store)
    res.update(step_f(recs))
    res.update(step_s1())
    res.update(step_s2())
    checks = [k for k in res if k not in ("S1", "S2")]
    passed = [k for k in checks if res[k]["pass"]]
    rep = {"generated": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "python": sys.version.split()[0],
           "platform": platform.platform(), "seed": I.SEED, "runtime_s": round(time.time() - t0, 2),
           "checks": len(checks), "passed": len(passed), "failed": [k for k in checks if not res[k]["pass"]],
           "measures": {"naive": {k: v for k, v in naive[3].items() if k != "broken"},
                        "waved": {k: v for k, v in waved[3].items() if k != "broken"}},
           "waved_outcome": waved[2], "results": res}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "report.json").write_text(json.dumps(rep, indent=1, default=str))
    with open(OUT / "action-record-ch27.jsonl", "w") as f:
        for l in recs["waved"]:
            f.write(json.dumps(l, sort_keys=True, default=str) + "\n")
    for k in checks:
        print(f"{k:3s} {'PASS' if res[k]['pass'] else 'FAIL'}  " +
              json.dumps({x: y for x, y in res[k].items() if x not in ("pass", "rows")}, default=str)[:400])
    s1 = {k: v for k, v in res["S1"].items() if k != "rows"}
    print("S1  (descriptive) " + json.dumps(s1))
    print("S2  (descriptive, added in Amendment 1) " + json.dumps(res["S2"], default=str))
    print("measures naive " + json.dumps(rep["measures"]["naive"], default=str))
    print("measures waved " + json.dumps(rep["measures"]["waved"], default=str))
    print(f"\n{len(passed)} of {len(checks)} declared checks passed; runtime {rep['runtime_s']} s; "
          f"Python {rep['python']}")
    return rep


if __name__ == "__main__":
    main()
