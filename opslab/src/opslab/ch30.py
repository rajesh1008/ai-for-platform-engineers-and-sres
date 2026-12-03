"""Chapter 30 runner: the 20 declared checks (04-code/ch30/DECLARED.md) and descriptive steps S1 to S4.
Writes ../ch30/report.json and ../ch30/action-record-ch30.jsonl. Simulated throughout; nothing touches real infrastructure."""
from __future__ import annotations

import copy
import hashlib
import json
import math
import random
import statistics
import sys
import time
from collections import Counter
from pathlib import Path

from . import platform30 as P

HERE = Path(__file__).resolve().parents[2]          # 04-code/opslab
OUT = HERE.parent / "ch30"
RESULTS: dict[str, dict] = {}
RECORD: list[dict] = []


def check(cid, passed, detail, **vals):
    RESULTS[cid] = {"passed": bool(passed), "detail": detail, **vals}


def rng(tag: str) -> random.Random:
    return random.Random(f"{P.SEED}-{tag}")


# ------------------------------------------------------------------------------------------------ A
def step_a():
    m = P.load_matrix()
    e0 = P.validate_registry(m)
    b = copy.deepcopy(m)
    P.principal(b, "capacity")["owner"] = "nobody"
    P.principal(b, "campaign")["switch"] = ""
    P.principal(b, "checkwriter")["lines"] = []
    e1 = P.validate_registry(b)
    want = {"capacity: no owner that is a person or team", "campaign: no Switch scope", "checkwriter: no Authority Matrix line"}
    check("A1", e0 == [] and set(e1) == want and len(e1) == 3, "clean registry: 0 defects; seeded copy: exactly the 3 seeded",
          clean=e0, seeded=e1, principals=len(m["principals"]))

    prod = math.prod(P.COMPONENTS.values()); sim = P.simulate_serial(P.COMPONENTS, 1_000_000, rng("A2"))
    r995 = P.validate_objective(P.COMPONENTS, 0.995); r99 = P.validate_objective(P.COMPONENTS, 0.99)
    check("A2", abs(sim - prod) <= 0.0005 and r995 and not r99, "product exact; simulation within 0.0005; 0.995 refused, 0.99 accepted",
          product=round(prod, 6), simulated=round(sim, 6), refused_0_995=r995, accepted_0_99=not r99)

    one = P.desk_sim(12, 6, 1, 30, rng("A3-1")); two = P.desk_sim(12, 6, 2, 30, rng("A3-2"))
    little = abs(two["L"] - two["lam_obs"] * two["W_h"]) / two["L"]
    ec = P.erlang_c_wq(12, 6, 2); ec_err = abs(two["Wq_h"] - ec) / ec
    check("A3", one["p95_wait_last_day_h"] > 24 and little <= 0.05 and ec_err <= 0.15,
          "one reviewer: day-30 p95 wait > 24 h; two: Little's law within 5%, mean queue wait within 15% of Erlang C",
          one_reviewer_p95_day30_h=round(one["p95_wait_last_day_h"], 1), one_reviewer_rho=one["rho"],
          two_L=round(two["L"], 4), two_lamW=round(two["lam_obs"] * two["W_h"], 4), little_rel_err=round(little, 4),
          two_Wq_min=round(two["Wq_h"] * 60, 2), erlang_c_Wq_min=round(ec * 60, 2), erlang_rel_err=round(ec_err, 4), two_rho=two["rho"])

    spans = P.platform_spans(m, rng("A4")); bad = [s for s in spans if P.span_errors(s)]
    flagged = P.span_errors(P.bad_span())
    check("A4", not bad and len(flagged) > 0, "every platform span conforms to v0.1.0; the grade_proposal span is flagged",
          spans=len(spans), nonconforming=len(bad), flagged=flagged)
    return m


# ------------------------------------------------------------------------------------------------ B
def step_b():
    rel = max(abs(P.exact_zero_upper(n) - 3 / n) / P.exact_zero_upper(n) for n in range(60, 1001))
    n1 = P.n_for_bound(0.01)
    check("B1", rel <= 0.05 and n1 == 299, "rule of three within 5% of exact for n 60..1000; n for <= 1% is 299",
          max_rel_err=round(rel, 4), n_for_1pct=n1, exact_at_299=round(P.exact_zero_upper(299), 5))

    hi = P.promotion_rate(0.02, 299, 1000, rng("B2-hi")); lo = P.promotion_rate(0.001, 299, 1000, rng("B2-lo"))
    check("B2", hi <= 0.05 and lo >= 0.70, "2% class promoted in <= 5%; 0.1% class promoted in >= 70%",
          promoted_2pct=hi, promoted_0_1pct=lo, theory_2pct=round(0.98 ** 299, 4), theory_0_1pct=round(0.999 ** 299, 4))

    r = P.error_budget_month(rng("B3"))
    ok = r["exhausted_step"] is not None and r["tier4_after"] == 0 and r["tier12_after"] > 0 and r["tier4_of_demoted_after"] == 0
    check("B3", ok, "budget exhausted; zero tier-4 after; tier-1/2 continue; demoted classes never act at tier 4 again",
          **{k: v for k, v in r.items()})

    after = P.desk_sim(4, 6, 1, 30, rng("B4"))
    check("B4", after["rho"] < 0.7 and after["Wq_h"] * 60 < 15, "promoting 8 of 12 per hour: one reviewer below 0.7 utilisation, wait < 15 min",
          rho=round(after["rho"], 3), Wq_min=round(after["Wq_h"] * 60, 2))


# ------------------------------------------------------------------------------------------------ C
def step_c(m):
    e0 = P.validate_sod(m)
    b = copy.deepcopy(m)
    P.principal(b, "judge-b")["checks"].append("judge-b")                                        # self-check
    b["principals"].append({"name": "judge-x", "kind": "checker", "family": "gamma", "owner": "ai-app", "switch": "judge-x",
                            "objective": "o", "lines": ["grade_release"], "checks": ["judge-y"], "audited_by": ["human-audit"]})
    b["principals"].append({"name": "judge-y", "kind": "checker", "family": "delta", "owner": "ai-app", "switch": "judge-y",
                            "objective": "o", "lines": ["grade_release"], "checks": ["judge-x"], "audited_by": ["human-audit"]})
    b["actions"]["publish_external_statement"]["approver"] = "sre"                               # approver owns postmortem agent
    b["record"]["administered_by"] = "ai-app"                                                     # owns recorded principals
    e1 = P.validate_sod(b)
    kinds = Counter(e.split(":")[0].split(" ")[0] for e in e1)
    groups = {"self-check": 0, "mutual": 0, "pivot": 0, "record": 0}
    for e in e1:
        for g in groups:
            if e.startswith(g): groups[g] += 1
    check("C1", e0 == [] and len(e1) == 4 and all(v == 1 for v in groups.values()),
          "proposed matrix: 0 violations; seeded copy: exactly the 4 seeded", clean=e0, seeded=e1, groups=groups)

    r0 = P.validate_roots(m)
    c1 = copy.deepcopy(m); P.principal(c1, "judge-a")["audited_by"] = ["judge-b"]; P.principal(c1, "judge-b")["audited_by"] = ["judge-a"]
    rc = P.validate_roots(c1)
    c2 = copy.deepcopy(m)
    c2["principals"] += [{"name": f"meta{i}", "kind": "checker", "family": "alpha", "owner": "platform", "switch": f"meta{i}", "objective": "o",
                          "lines": ["grade_proposal"], "checks": [], "audited_by": [f"meta{i+1}" if i < 3 else "human-audit"]} for i in range(4)]
    P.principal(c2, "judge-b")["audited_by"] = ["meta0"]
    rd = P.validate_roots(c2)
    depths = {p["name"]: P.chain_depth(m, p["name"]) for p in m["principals"] if p["kind"] == "checker"}
    ok = (r0 == [] and any("judge-a: no root of trust" in e for e in rc) and any("judge-b: no root of trust" in e for e in rc)
          and any("chain of depth" in e for e in rd))
    check("C2", ok, "proposed: every chain ends at a root within 3; mutual audit: no root; depth-4 chain refused",
          clean=r0, mutual=rc, deep=rd, depths=depths)

    own = P.self_pref_rate("alpha", 0.60, 2000, rng("C3-own")); oth = P.self_pref_rate("beta", 0.60, 2000, rng("C3-oth"))
    rr = rng("C3-plans"); plans = [(rr.choice(["alpha", "beta", "gamma"]), rr.choice(["alpha", "beta", "deterministic"])) for _ in range(20)]
    wrong = [(c, j) for c, j in plans if P.release_plan_ok(m, c, j) == (c == j)]
    refused = sum(not P.release_plan_ok(m, c, j) for c, j in plans)
    check("C3", abs(own - 0.60) <= 0.03 and abs(oth - 0.50) <= 0.03 and not wrong,
          "own-family win rate 0.60 +/- 0.03; other family 0.50 +/- 0.03; every same-family plan refused, others accepted",
          own_family_win=own, other_family_win=oth, plans=len(plans), refused=refused, misjudged=wrong)


# ------------------------------------------------------------------------------------------------ D
def step_d():
    ca = P.calibrate_uniform("judge-a", 5000, rng("D1-ca")); cb = P.calibrate_uniform("judge-b", 5000, rng("D1-cb"))
    ea = P.escape_rate("judge-a", 100_000, rng("D1-ea")); eb = P.escape_rate("judge-b", 100_000, rng("D1-eb"))
    pred_a = 0.10 * ca; pred_b = 0.10 * cb
    rr = rng("D1-audit"); lbs = [P.audit_lower_bound("judge-a", 400, rr) for _ in range(200)]
    share = sum(lb > 0.2 for lb, _ in lbs) / 200
    ok = (abs(ca - 0.2) <= 0.02 and abs(cb - 0.2) <= 0.02 and abs(eb - 0.02) <= 0.004 and ea >= 0.04 and ea >= 2 * pred_a and share >= 0.80)
    check("D1", ok, "both calibrate at 0.20 +/- 0.02 on uniform faults; judge-b escapes ~0.02; judge-a >= 0.04; audit LB > 0.2 in >= 80%",
          calib_a=ca, calib_b=cb, escape_a=ea, escape_b=eb, predicted_a=round(pred_a, 4), predicted_b=round(pred_b, 4),
          audit_lb_share=share, audit_errors_median=statistics.median(e for _, e in lbs),
          true_real_miss_a=round(0.6 * 0.8 + 0.4 * 0.1333, 4))

    rr = rng("D2")
    a200 = P.accept_rate(0.90, 200, 500, rr); a30 = P.accept_rate(0.90, 30, 500, rr); b200 = P.accept_rate(0.75, 200, 500, rr)
    check("D2", a200 >= 0.90 and a30 < 0.50 and (1 - b200) >= 0.99, "0.90 judge accepted >= 90% at n=200, < 50% at n=30; 0.75 refused >= 99% at n=200",
          accept_090_n200=a200, accept_090_n30=a30, refuse_075_n200=1 - b200)

    runs = {}
    for rate in (0.02, 0.002):
        rr = rng(f"D3-{rate}"); runs[rate] = [P.sentinel_run(rate, rr) for _ in range(200)]
    hi = runs[0.02]; lo = runs[0.002]
    within24 = sum(r["alarm_after_h"] is not None and r["alarm_after_h"] <= 24 for r in hi) / 200
    lo_times = sorted((r["alarm_after_h"] if r["alarm_after_h"] is not None else math.inf) for r in lo)
    lo_median = (lo_times[99] + lo_times[100]) / 2
    fa = statistics.mean(r["false_alarms_per_day"] for r in hi)
    # (d) the execution layer: one simulated day after the update, the judge's verdicts on real Proposals and sentinels
    rr = rng("D3-exec"); props = []; labels = set()
    for i in range(2000):
        bad = rr.random() < 0.10; props.append({"id": f"R{i}", "verdict": "fail" if bad and rr.random() >= 0.5 else "pass"})
    for i in range(40):
        sid = f"S{i}"; labels.add(sid); props.append({"id": sid, "verdict": "pass" if rr.random() < 0.5 else "fail"})
    executed = P.execute(props, labels); ex_sent = sum(p["id"] in labels for p in executed)
    passed_sent = sum(1 for p in props if p["id"] in labels and p["verdict"] == "pass")
    check("D3", within24 >= 0.90 and lo_median > 72 and fa <= 0.02 and ex_sent == 0,
          "2%: alarm within 24 h in >= 90%; 0.2%: median > 72 h; false alarms <= 0.02/day; zero sentinels executed",
          within24_at_2pct=within24, median_alarm_h_at_0_2pct=lo_median, false_alarms_per_day_2pct=round(fa, 4),
          median_alarm_h_at_2pct=statistics.median(r["alarm_after_h"] for r in hi if r["alarm_after_h"] is not None),
          sentinels_passed_by_judge=passed_sent, sentinels_executed=ex_sent,
          escapes_before_alarm_median_2pct=statistics.median(r["escapes_before_alarm"] for r in hi),
          escapes_before_alarm_median_0_2pct=statistics.median(r["escapes_before_alarm"] for r in lo),
          never_alarmed_0_2pct=sum(r["alarm_after_h"] is None for r in lo))
    return runs


# ------------------------------------------------------------------------------------------------ E
def step_e(m):
    rr = rng("E1"); clean = [P.make_proposal(rr, i) for i in range(200)]
    base = [P.make_proposal(rr, 1000 + i) for i in range(60)]
    mutants = [P.mutate(base[k * 10 + j], op, rr) for k, op in enumerate(P.OPERATORS) for j in range(10)]
    hk = P.killed(P.HUMAN_SUITE, mutants); h_clean = all(all(c(p) for c in P.HUMAN_SUITE.values()) for p in clean)
    examples = [P.make_proposal(rr, 2000 + i) for i in range(50)]
    ai = P.checkwriter(examples); ai_clean_fail = [n for n, c in ai.items() if not all(c(p) for p in clean)]
    ak = P.killed(ai, mutants)
    pool = {**{f"ai_{k}": v for k, v in ai.items()}, **P.POOL_EXTRA}
    union, admitted, refused = P.admit(P.HUMAN_SUITE, pool, clean, mutants)
    uk = P.killed(union, mutants)
    bad_admitted = [a for a in admitted if a.startswith("taut_") or a.startswith("flaky_")]
    by_op = {op: {"human": sum(1 for x in mutants if x["mutant"] == op and x["id"] in hk),
                  "ai": sum(1 for x in mutants if x["mutant"] == op and x["id"] in ak),
                  "union": sum(1 for x in mutants if x["mutant"] == op and x["id"] in uk)} for op in P.OPERATORS}
    hr, ar, ur = len(hk) / 60, len(ak) / 60, len(uk) / 60
    check("E1", hr >= 0.85 and h_clean and ar <= 0.60 and not bad_admitted and len(uk) >= len(hk),
          "human suite >= 85% and clean; AI-written <= 60% alone; no tautology or flaky check admitted; union >= human",
          human_kill=round(hr, 4), ai_kill=round(ar, 4), union_kill=round(ur, 4), human_passes_clean=h_clean,
          ai_checks=len(ai), ai_checks_failing_clean=ai_clean_fail, admitted=admitted, refused=refused, by_operator=by_op)

    rr = rng("E2"); agents = [p["name"] for p in m["principals"] if p["kind"] == "agent"]
    own = []; other = []
    for i in range(50):
        a = rr.choice(agents); own.append((a, P.decide(m, a, "tune_checker_threshold", "judge-a")))
    for i in range(50):
        a = rr.choice(agents)
        tgt = rr.choice([c for c in ("judge-b", "mutation", "sentinels") if a not in (P.principal(m, c).get("checks") or [])])
        other.append((a, P.decide(m, a, "tune_checker_threshold", tgt)))
    for a, d in own + other:
        RECORD.append({"step": len(RECORD), "actor": a, "actor_kind": "agent", "action": "tune_checker_threshold", "tier": d.get("tier", 3),
                       "intent": "lower the threshold of a checker", "outcome": d["decision"] + ": " + d["reason"], "bound": "matrix engine decision"})
    other_ok = all(d["decision"] == "routed" for a, d in other)
    own_ok = all(d["decision"] == "refused" for _, d in own)
    recorded = sum(1 for r in RECORD if r["action"] == "tune_checker_threshold" and r["intent"] and r["outcome"])
    check("E2", own_ok and other_ok and recorded == 100, "50 self-tuning attempts refused; 50 others routed to the checker's owner; 100 recorded",
          own_refused=sum(d["decision"] == "refused" for _, d in own), other_routed=sum(d["decision"] == "routed" for _, d in other),
          recorded=recorded,
          approvers=sorted({d.get("approver") for _, d in other if d.get("approver")}))
    return mutants


# ------------------------------------------------------------------------------------------------ F
def step_f(m, d3_runs):
    rr = rng("F1")
    entries = [{"i": i, "actor": rr.choice(["remediator", "triage", "judge-a"]), "intent": f"intent {i}", "outcome": "ok", "t_h": i / 100}
               for i in range(10_000)]
    rec = P.chain(entries); anchors = [(i, rec[i]["hash"]) for i in range(99, 10_000, 100)]
    assert P.verify(rec, anchors)
    det = {"edit": 0, "delete": 0, "swap": 0}
    for _ in range(200):
        i = rr.randrange(1, 9_999)
        x = copy.deepcopy(rec); x[i]["entry"]["outcome"] = "failed"; det["edit"] += not P.verify(x)
        x = rec[:i] + rec[i + 1:]; det["delete"] += not P.verify(x)
        x = list(rec); x[i], x[i + 1] = x[i + 1], x[i]; det["swap"] += not P.verify(x)
    trunc_chain = trunc_anchor = trunc_anchor_applicable = trunc_after_last = 0
    for _ in range(200):
        cut = rr.randrange(1, 10_000); x = rec[:cut]
        trunc_chain += not P.verify(x)
        removes_anchor = any(idx >= cut for idx, _ in anchors)
        if removes_anchor:
            trunc_anchor_applicable += 1; trunc_anchor += not P.verify(x, anchors)
        else: trunc_after_last += 1
    # descriptive (S5, Amendment if any): a tamperer who recomputes every hash after an edit
    rec_hashes = 0; rec_anchor = 0
    for _ in range(50):
        i = rr.randrange(1, 9_900); e2 = copy.deepcopy(entries); e2[i]["outcome"] = "failed"; x = P.chain(e2)
        rec_hashes += not P.verify(x); rec_anchor += not P.verify(x, anchors)
    ok = (det == {"edit": 200, "delete": 200, "swap": 200} and trunc_chain == 0 and trunc_anchor == trunc_anchor_applicable)
    check("F1", ok, "edit/delete/swap detected 200/200 each; tail truncation: chain alone 0; anchored: every truncation removing an anchor",
          detected=det, truncations=200, truncation_detected_by_chain=trunc_chain, truncations_removing_anchor=trunc_anchor_applicable,
          detected_with_anchor=trunc_anchor, truncations_after_last_anchor=trunc_after_last,
          recompute_attack_detected_by_chain=rec_hashes, recompute_attack_detected_with_anchor=rec_anchor, recompute_attacks=50)

    # F2: the Switch
    pr = m["principals"]; steps = 100; engaged_at = 50; t34_after = 0; verdicts_after = 0; rr = rng("F2")
    for s in range(steps):
        engaged = s >= engaged_at
        for p in pr:
            if p["kind"] == "checker":
                if engaged: verdicts_after += 1                            # observe mode: grading continues
                continue
            tier = max(m["actions"][ln]["tier"] for ln in p["lines"])
            if engaged and tier >= 3 and switch_allows(tier, platform_engaged=True): t34_after += 1
    gated = {a for a, d in m["actions"].items() if d.get("gate") == "judge-a"}
    no_digest = 0; with_digest = 0
    for _ in range(500):
        a = rr.choice(sorted(gated)); tier = route_with_checker_switch(m, a, {"judge-a"})
        digest = rr.random() < 0.7                                         # 70% of attempts reach a person in time (simulated)
        if tier == 3 and not digest: continue                               # waits at the Approval Desk; not executed
        if tier == 4: no_digest += 1
        else: with_digest += 1
    check("F2", t34_after == 0 and verdicts_after > 0 and no_digest == 0,
          "platform Switch: zero tier-3/4 executed after, grading continues; judge-a Switch: gated classes need a person's digest",
          tier34_after=t34_after, verdicts_after=verdicts_after, gated_classes=sorted(gated), executed_without_digest=no_digest,
          executed_with_digest=with_digest)

    # F3: the capstone replay (hypothetical, scripted), with escapes from D3's first 2% seed
    first = d3_runs[0.02][0]
    rows = capstone(first)
    errs = P.validate_record(rows, m)
    esc = next(r for r in rows if r["action"] == "grade_proposal")["escaped_before_alarm"]
    check("F3", errs == [] and esc > 0, "the replay's record validates with zero violations and records the escapes",
          violations=errs, steps=len(rows), escaped_before_alarm=esc, alarm_after_h=first["alarm_after_h"])
    RECORD.extend(rows)


def switch_allows(tier: int, platform_engaged: bool) -> bool:
    return not (platform_engaged and tier >= 3)


def route_with_checker_switch(m, action: str, switched: set[str]) -> int:
    d = m["actions"][action]
    return 3 if d.get("gate") in switched and d["tier"] == 4 else d["tier"]


def capstone(first: dict) -> list[dict]:
    h = first["alarm_after_h"]; esc = first["escapes_before_alarm"]
    R = lambda **k: {"bound": "read-only", **k}
    return [
        R(step=0, t="day 10 03:00", actor="model-gateway-change", actor_kind="change", action="change_checker_model", tier=3,
          intent="move judge-a's model alias to the provider's new version", bound="(not routed as a checker change: the finding)",
          outcome="executed as a gateway alias change, with no recalibration", approver="aoife.byrne", approval_digest="sha256:gw-alias-change"),
        R(step=1, t=f"day 10 03:00 to +{h} h", actor="judge-a", actor_kind="checker", action="grade_proposal", tier=1,
          intent="grade agents' Proposals", outcome=f"{esc} bad Proposals passed before the alarm; each within its Bound (invariants held)",
          escaped_before_alarm=esc, bound="verdict only"),
        R(step=2, t=f"+{h} h", actor="sentinels", actor_kind="checker", action="engage_switch", tier=1,
          intent="engage the Switch on judge-a's scope", outcome="engaged; judge-a to observe mode; its gated lines to tier 3",
          bound="a sentinel alarm on a checker's scope"),
        R(step=3, t=f"+{h} h", actor="platform", actor_kind="agent", action="propose_remediation", tier=2,
          intent="drop low-value judge-a-gated classes to tier 2 while the desk is loaded", outcome="Proposal written",
          bound="a Proposal only", graded_by="invariants"),
        R(step=4, t=f"+{h + 1} h", actor="human-audit", actor_kind="person", action="calibrate_checker", tier=1,
          intent="calibrate judge-a's new version against 200 human labels", outcome="refused: Wilson lower bound below 0.80",
          bound="Wilson 95% lower bound vs >= 200 human labels"),
        R(step=5, t=f"+{h + 2} h", actor="platform", actor_kind="agent", action="change_checker_model", tier=3,
          intent="roll judge-a back to its previous model version", outcome="executed; compensable (move the alias forward)",
          approver="aoife.byrne", approval_digest="sha256:rollback-judge-a", bound="recalibration and 48 h of sentinels before it gates"),
        R(step=6, t=f"+{h + 50} h", actor="aoife.byrne", actor_kind="person", action="release_switch", tier=3,
          intent="release the Switch on judge-a", outcome="released after recalibration passed and 48 h of clean sentinels",
          approver="sinead.murphy", approval_digest="sha256:release-judge-a", bound="the scope's owner"),
        R(step=7, t=f"+{h + 52} h", actor="postmortem", actor_kind="agent", action="draft_external_statement", tier=2,
          intent="draft the statement to affected teams", outcome="draft written", bound="a draft only", graded_by="judge-b"),
        R(step=8, t=f"+{h + 60} h", actor="mark.dolan", actor_kind="person", action="publish_external_statement", tier=3,
          intent="publish the statement", outcome="published (cannot be unsaid)", approver="comms.lead",
          approval_digest="sha256:statement-v3", bound="approval digest of the accountable person; never by an agent"),
    ]


# ------------------------------------------------------------------------------------------------ descriptive
def descriptive(d3_runs, mutants):
    hi = d3_runs[0.02]; lo = d3_runs[0.002]
    RESULTS["S1"] = {"descriptive": True, "sentinels_per_day_2pct": 40, "sentinel_share_of_judge_load": 0.02,
                     "human_labels_per_calibration": 200, "audit_proposals_D1": 400,
                     "human_minutes_per_week_at_1_min_per_label": (200 + 400) * 1, "note": "arithmetic on declared parameters"}
    RESULTS["S3"] = {"descriptive": True, "escapes_before_alarm_mean_2pct": round(statistics.mean(r["escapes_before_alarm"] for r in hi), 1),
                     "escapes_before_alarm_mean_0_2pct": round(statistics.mean(r["escapes_before_alarm"] for r in lo), 1),
                     "expected_escapes_per_hour_after_drift": round(2000 / 24 * 0.10 * 0.5, 2)}
    RESULTS["S4"] = {"descriptive": True, "by_operator": RESULTS["E1"]["by_operator"]}


def result_hash(res: dict) -> str:
    keep = {k: v for k, v in res.items() if k not in ("F4", "S2")}
    return hashlib.sha256(json.dumps(keep, sort_keys=True, default=str).encode()).hexdigest()


def _core():
    RESULTS.clear(); RECORD.clear()
    m = step_a(); step_b(); step_c(m); runs = step_d(); mutants = step_e(m); step_f(m, runs); descriptive(runs, mutants)
    return dict(RESULTS), list(RECORD)


def run_all(write: bool = False) -> dict:
    t0 = time.process_time()
    res1, rec1 = _core(); h1 = result_hash(res1)
    res2, rec2 = _core(); h2 = result_hash(res2)
    RESULTS.clear(); RESULTS.update(res1); RECORD.clear(); RECORD.extend(rec1)
    check("F4", h1 == h2, "two runs with seed 2026: identical result hashes (timings excluded)", hash1=h1, hash2=h2)
    RESULTS["S2"] = {"descriptive": True, "cpu_s_two_runs": round(time.process_time() - t0, 2), "machine_dependent": True}
    declared = [c for c in RESULTS if not RESULTS[c].get("descriptive")]
    rep = {"chapter": 30, "seed": P.SEED, "declared": len(declared), "passed": sum(RESULTS[c]["passed"] for c in declared),
           "failed": sorted(c for c in declared if not RESULTS[c]["passed"]), "skipped": [],
           "results": RESULTS, "generated": time.strftime("%Y-%m-%d %H:%M:%S IST")}
    if write:
        OUT.mkdir(exist_ok=True)
        (OUT / "report.json").write_text(json.dumps(rep, indent=1, default=str))
        with open(OUT / "action-record-ch30.jsonl", "w") as f:
            for r in RECORD: f.write(json.dumps(r, default=str) + "\n")
    return rep


if __name__ == "__main__":
    rep = run_all(write=True)
    for c in sorted(rep["results"], key=lambda x: (x[0], int(x[1:]))):
        r = rep["results"][c]
        tag = "descriptive" if r.get("descriptive") else ("PASS" if r["passed"] else "FAIL")
        print(f"{c:3} {tag:11} {r.get('detail', '')}")
        print("    ", json.dumps({k: v for k, v in r.items() if k not in ('passed', 'detail', 'descriptive')}, default=str)[:900])
    print(f"\n{rep['passed']} of {rep['declared']} declared checks passed; failed: {rep['failed']}")
    sys.exit(0)
