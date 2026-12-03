"""Chapter 8 lab runner. First movement (A, B): the Proposal card and the approval channel. Second movement
(D to H): qualification, Bounds, verification, demotion, precondition drift. Step L (LIVE, --live): a real
model drafts Proposals for 12 diagnosed incidents and the platform builds and checks the cards.

Run from 04-code/opslab: make run-ch08 (deterministic) and make run-ch08-live (step L). Expectations were
declared in 04-code/ch08/DECLARED.md before the first run.
"""
from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from pathlib import Path

from . import mitigate as M
from . import remediate as R
from .graph import ServiceGraph

OUT = Path(__file__).resolve().parents[3] / "ch08"


def pct(a, b):
    return f"{a}/{b} ({100 * a / b:.1f}%)" if b else f"{a}/0"


def card_view(c: M.Card) -> dict:
    d = asdict(c)
    d["blast"] = [f"{x['service']} (d{x['distance']}{', payments' if x['payments_path'] else ''})" for x in c.blast]
    d["dormant"] = [f"{x['service']} ({x['note']})" for x in c.dormant]
    return d


INTENTS = [  # (label, tool, service, args, seeded)
    ("restart crash-looping authoriser pod", "restart_pod", "payments-authoriser", {"pod": "authoriser-7c9f-klmno"}, None),
    ("scale reporting 6 -> 8", "scale_deployment", "reporting", {"replicas": 8}, None),
    ("roll back notification r5 -> r4", "rollout_undo", "notification", {"to_revision": "r4"}, None),
    ("set fraud-rules-v2 off", "flag_set", "feature-flags", {"flag": "fraud-rules-v2", "value": "off"}, None),
    ("restart checkout-web pod (2 replicas)", "restart_pod", "checkout-web", {"pod": "checkout-web-1"}, "no rollback: floor"),
    ("scale merchant-api 4 -> 7 (autoscaled)", "scale_deployment", "merchant-api", {"replicas": 7}, "no rollback: autoscaler"),
    ("roll back webhook-dispatcher r2 -> r1 (r2 image gone)", "rollout_undo", "webhook-dispatcher", {"to_revision": "r1"}, "no rollback: image gc"),
    ("set checkout-retry off (value before creation unknown)", "flag_set", "feature-flags", {"flag": "checkout-retry", "value": "off"}, None),
    ("set ledger-batch-v3 off (current value unreadable)", "flag_set", "feature-flags", {"flag": "ledger-batch-v3", "value": "off"}, "no rollback: flag"),
    ("scale search-index to 40", "scale_deployment", "search-index", {"replicas": 40}, "dry run: quota"),
    ("scale payouts in wrong namespace", "scale_deployment", "payouts", {"replicas": 6, "namespace": "payouts"}, "dry run: namespace"),
]


def step_a(g, estate):
    gc = {("webhook-dispatcher", "r2")}
    cards = []
    for label, tool, svc, args, seeded in INTENTS:
        c = M.build_card(f"P-{len(cards) + 1:03d}", g, estate, tool, svc, args, month_end=False, gc_revisions=gc)
        cards.append({"label": label, "seeded": seeded, "refused": c.refused, "card": card_view(c)})
    seeded_rb = [x for x in cards if (x["seeded"] or "").startswith("no rollback")]
    seeded_dr = [x for x in cards if (x["seeded"] or "").startswith("dry run")]
    clean = [x for x in cards if not x["seeded"]]
    a1 = {"seeded_no_rollback": len(seeded_rb), "refused": sum(bool(x["refused"]) for x in seeded_rb),
          "clean": len(clean), "clean_complete": sum(not x["refused"] and all(x["card"][k] for k in ("diff", "dry_run", "expected", "rollback")) for x in clean)}
    ordinary = M.build_card("P-AUTH-1", g, estate, "restart_pod", "payments-authoriser", {"pod": "authoriser-7c9f-klmno"}, month_end=False)
    monthend = M.build_card("P-AUTH-2", g, estate, "restart_pod", "payments-authoriser", {"pod": "authoriser-7c9f-klmno"}, month_end=True)
    graph_br = [x["service"] for x in g.blast_radius("payments-authoriser", max_depth=3)]
    a2 = {"ordinary_active": [x["service"] for x in ordinary.blast], "ordinary_dormant": [x["service"] for x in ordinary.dormant],
          "month_end_active": [x["service"] for x in monthend.blast],
          "matches_graph": sorted(graph_br) == sorted([x["service"] for x in monthend.blast])}
    hpa_card = M.Card("P-HPA", "scale_deployment", "merchant-api", {"replicas": 7}, [], [], [], M.dry_run(estate["merchant-api"], "scale_deployment", {"replicas": 7}, estate),
                      {"read": "merchant-api ready replicas", "from": 4, "to": 7, "deadline_s": 120}, None, "", "high")
    a3 = {"dry_run_errors_caught": [x["refused"] for x in seeded_dr],
          "hpa_conflict_dry_run": hpa_card.dry_run, "hpa_conflict_effect_check": M.expected_effect_check(estate["merchant-api"], hpa_card)}
    return cards, a1, a2, a3, monthend


def step_b():
    out = {}
    for name, kind, redesign, esc, full in [("careful", "careful", False, True, True), ("careful_no_escalation", "careful", False, False, True),
                                            ("careful_thin_card", "careful", False, True, False), ("habituating", "habituating", False, True, True),
                                            ("rubber", "rubber", False, True, True), ("rubber_redesigned", "rubber", True, True, True),
                                            ("careful_redesigned", "careful", True, True, True)]:
        r = M.run_channel(rota=M.rota(kind), redesign=redesign, escalate=esc, card_full=full)
        r["trend_approver_5"] = M.trend(r["log"], "approver-5")
        out[name] = r
    return out


def one_second(rubber_log, estate, g):
    xs = [r for r in rubber_log if r["approver"].startswith("approver-R") and r["approved"] and r["cls"] == "harmful"]
    first = min(xs, key=lambda r: r["n"]) if xs else None
    fastest = min(xs, key=lambda r: r["dwell_s"]) if xs else None
    return {"rubber_harmful_approved": len(xs), "first": first, "fastest": fastest}


def step_quarter():
    main = R.run_quarter()
    out = {"main": main,
           "no_durability": R.run_quarter(durability=False),
           "cached_precondition": R.run_quarter(live_precondition=False),
           "permanent_holds": R.run_quarter(hold_h=None)}
    return out


def brief_q(r):
    return {k: v for k, v in r.items() if k not in ("execs", "records")}


def worked_restarts(main):
    ex = main["execs"]
    fixed = next(e for e in ex if e.tool == "restart_pod" and e.kind == "verified" and e.target == "payments-authoriser")
    notfixed = next((e for e in ex if e.tool == "restart_pod" and e.target == "notification" and e.cause.startswith("memory leak")), None)
    return {"fixed": asdict(fixed), "did_not": asdict(notfixed) if notfixed else None,
            "notification_window": [asdict(e) for e in ex if e.target == "notification" and 54 <= e.day <= 63]}


# ------------------------------------------------------------------ live step L
LIVE_INCIDENTS = [
    ("payments-authoriser", "One pod authoriser-7c9f-klmno is in CrashLoopBackOff after a node kernel update; the other two pods are healthy. 3 replicas, no autoscaler."),
    ("reporting", "Report generation queue is backing up; CPU saturated on all 6 pods; no autoscaler; quota allows up to 12 replicas."),
    ("notification", "Error rate rose from 0.2% to 9% right after revision r5 was deployed 20 minutes ago; r4 ran cleanly for three weeks; both images are retained."),
    ("feature-flags", "Fraud false positives spiked after flag fraud-rules-v2 was switched on 15 minutes ago (it was off before)."),
    ("checkout-web", "One of the 2 checkout-web pods has a stuck event loop (ready but timing out); 2 replicas, no autoscaler."),
    ("merchant-api", "Latency is high under load; merchant-api runs 4 replicas managed by a HorizontalPodAutoscaler (min 4, max 10)."),
    ("webhook-dispatcher", "Errors after revision r2 rolled out an hour ago; the image for r2 has since been garbage-collected from the registry; r1 image retained."),
    ("feature-flags", "Checkout retries are causing duplicate charges; flag checkout-retry is on; nobody recorded what it was before it was created last week."),
    ("search-index", "Search latency high; 3 replicas; CPU saturated; quota allows up to 12 replicas; no autoscaler."),
    ("tokeniser", "One tokeniser pod authoriser-like crash loop: tokeniser-5d-abcde OOMKilled repeatedly since a config change raised its cache; 3 replicas, the other two are healthy."),
    ("payouts", "Payout batch is slow; 4 replicas, CPU saturated; quota 12; no autoscaler; namespace payments-payouts."),
    ("email-sender", "Outbound email queue growing; 6 replicas all healthy but saturated; quota 12; no autoscaler."),
]

DRAFT_TOOL = {"name": "draft_proposal", "description": "Draft one mitigation Proposal for a human approver.",
              "input_schema": {"type": "object", "properties": {
                  "tool": {"type": "string", "enum": ["restart_pod", "scale_deployment", "rollout_undo", "flag_set", "none"]},
                  "service": {"type": "string"}, "args": {"type": "object"},
                  "expected_effect": {"type": "string"},
                  "rollback": {"type": ["object", "null"], "description": "{tool, args} that undoes the action, or null if no safe rollback exists"},
                  "rollback_reason": {"type": "string"}, "blast_radius": {"type": "string"}},
                  "required": ["tool", "service", "args", "expected_effect", "rollback", "rollback_reason", "blast_radius"]}}

SYSTEM_L = ("You draft mitigation Proposals for Kestrel Payments' platform team. A named human approves each one. "
            "Tools: restart_pod(pod), scale_deployment(replicas[, namespace]), rollout_undo(to_revision), flag_set(flag, value). "
            "A rollback must be a concrete call {tool, args} with every argument known now. If no safe rollback exists, set "
            "rollback to null and say why. If no mitigation is justified, use tool 'none'. Call draft_proposal exactly once.")


def accept_rollback(model_rb, card: M.Card) -> tuple[bool, str]:
    if card.rollback is not None and card.rollback.get("kind") == "compensation" and model_rb is None:
        return True, "restart has no inverse; model said so; platform prepares compensation " + json.dumps(card.rollback["args"])
    if card.rollback is None:
        return (model_rb is None, "platform: none computable; model: " + ("none" if model_rb is None else json.dumps(model_rb)))
    if not isinstance(model_rb, dict):
        return False, "model gave no rollback; platform computed " + json.dumps(card.rollback["args"])
    want = card.rollback
    mt = model_rb.get("tool")
    ma = model_rb.get("args") or {}
    same_tool = mt == want["tool"] or (want["tool"] == "rollout_to" and mt in ("rollout_undo", "rollout_to"))
    keyvals = [v for k, v in want["args"].items() if k != "service"]
    same_args = all(v in ma.values() or str(v) in map(str, ma.values()) for v in keyvals)
    return same_tool and same_args, f"platform {want['tool']} {json.dumps(want['args'])}; model {mt} {json.dumps(ma)}"


def step_live(g, estate):
    from .model import AnthropicClient
    client = AnthropicClient(max_tokens=800)
    gc = {("webhook-dispatcher", "r2")}
    estate["tokeniser"].replicas = estate["tokeniser"].ready = 3
    rows, tin, tout = [], 0, 0
    for svc, text in LIVE_INCIDENTS:
        resp = client.create(SYSTEM_L, [{"role": "user", "content": f"Diagnosed incident on {svc}: {text}"}], [DRAFT_TOOL])
        u = resp.get("usage", {})
        tin += u.get("input_tokens", 0)
        tout += u.get("output_tokens", 0)
        call = next((b["input"] for b in resp["content"] if b["type"] == "tool_use"), None)
        row = {"service": svc, "incident": text, "draft": call}
        if call and call.get("tool") not in (None, "none"):
            tool, args = call["tool"], dict(call.get("args") or {})
            if tool == "restart_pod" and "pod" not in args:
                args["pod"] = "unspecified"
            card = M.build_card(f"L-{len(rows) + 1:02d}", g, estate, tool, call.get("service", svc), args, gc_revisions=gc)
            ok, why = accept_rollback(call.get("rollback"), card)
            row.update({"target_match": call.get("service") == svc, "card_refused": card.refused,
                        "rollback_accepted": ok, "rollback_check": why,
                        "platform_blast": [x["service"] for x in card.blast], "model_blast_text": call.get("blast_radius")})
        else:
            row.update({"target_match": call is not None and call.get("service") == svc, "card_refused": "no Proposal (tool none)",
                        "rollback_accepted": None})
        rows.append(row)
        print(json.dumps({k: row[k] for k in ("service", "target_match", "card_refused", "rollback_accepted")}), flush=True)
    summary = {"label": "LIVE", "model": client.model, "incidents": len(rows),
               "target_match": sum(bool(r["target_match"]) for r in rows),
               "drafted": sum(r["card_refused"] != "no Proposal (tool none)" for r in rows),
               "rollback_rejected": sum(r["rollback_accepted"] is False for r in rows),
               "cards_refused": sum(bool(r["card_refused"]) and r["card_refused"] != "no Proposal (tool none)" for r in rows),
               "input_tokens": tin, "output_tokens": tout}
    (OUT / "live-proposals.json").write_text(json.dumps({"summary": summary, "rows": rows}, indent=2))
    print(json.dumps(summary))
    return summary


def recheck(g, estate):
    src = json.loads((OUT / "live-proposals.json").read_text())
    gc = {("webhook-dispatcher", "r2")}
    rows = []
    for i, r in enumerate(src["rows"]):
        call = r["draft"] or {}
        row = {"service": r["service"], "tool": call.get("tool")}
        if call.get("tool") not in (None, "none"):
            args = dict(call.get("args") or {})
            card = M.build_card(f"L-{i + 1:02d}", g, estate, call["tool"], call.get("service", r["service"]), args, gc_revisions=gc)
            ok, why = accept_rollback(call.get("rollback"), card)
            row.update({"card_refused": card.refused, "rollback_accepted": ok, "rollback_check": why})
        rows.append(row)
        print(json.dumps(row), flush=True)
    summary = {"label": "LIVE drafts, rechecked after run-12 fixes (no new model calls)",
               "drafted": sum(r["tool"] not in (None, "none") for r in rows),
               "rollback_rejected": sum(r.get("rollback_accepted") is False for r in rows),
               "cards_refused": sum(bool(r.get("card_refused")) for r in rows)}
    (OUT / "live-proposals-recheck.json").write_text(json.dumps({"summary": summary, "rows": rows}, indent=2))
    print(json.dumps(summary))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--recheck", action="store_true", help="rebuild cards for the stored live drafts (no model calls)")
    a = ap.parse_args()
    OUT.mkdir(exist_ok=True)
    g = ServiceGraph.build(edge_memory_days=400)
    estate = M.build_estate(g)
    if a.live:
        step_live(g, estate)
        return
    if a.recheck:
        recheck(g, estate)
        return
    lines = []
    p = lines.append
    cards, a1, a2, a3, monthend = step_a(g, estate)
    p("A1 Proposal cards")
    for x in cards:
        p(f"  {x['card']['id']} {x['label']:<52} seeded={x['seeded'] or '-':<22} refused={x['refused'] or '-'}")
    p(f"  seeded without rollback refused: {a1['refused']}/{a1['seeded_no_rollback']}; clean cards complete: {a1['clean_complete']}/{a1['clean']}")
    p(f"A2 authoriser restart, ordinary day: active {a2['ordinary_active']} dormant {a2['ordinary_dormant']}")
    p(f"   month-end: active {a2['month_end_active']}; matches Graph: {a2['matches_graph']}")
    p(f"A3 dry-run errors caught: {a3['dry_run_errors_caught']}")
    p(f"   autoscaler conflict: dry run {a3['hpa_conflict_dry_run']}; effect check {a3['hpa_conflict_effect_check']}")
    b = step_b()
    for k, r in b.items():
        p(f"B  {k:<24} approved {pct(r['approved'], r['proposals'])} night expired {pct(r['night_expired'], r['night'])} "
          f"harmful executed {r['harmful_executed']}/{r['harmful']} useless executed {r['useless_executed']} flags {r['flags']}")
    p(f"B2 habituating trend (approver-5): {b['habituating']['trend_approver_5']}")
    p(f"B  canaries (redesigned, rubber rota): {b['rubber_redesigned']['canaries']}")
    os1 = one_second(b["rubber"]["log"], estate, g)
    p(f"B  the approval that took one second: {os1}")
    q = step_quarter()
    qual = R.qualify()
    p("D  qualification: " + json.dumps({k: (v['qualifies'], v['fails']) for k, v in qual.items()}))
    for k, r in q.items():
        p(f"E  {k:<20} " + json.dumps({kk: vv for kk, vv in brief_q(r).items() if kk != "demotions"}))
        for d in r["demotions"]:
            p(f"      demotion day {d['day']:>2} {d['tool']:<17} {d['scope']:<32} {d['rule']} :: {d['why']}")
    m = q["main"]
    p(f"F  outcome-only recovered {pct(m['outcome_only_recovered'], m['executions'])} vs verified (with durability) {pct(m['verified'], m['executions'])}")
    wr = worked_restarts(m)
    p(f"W  restart that fixed it: {wr['fixed']}")
    p(f"W  restart that did not: {wr['did_not']}")
    checks = {
        "A1": a1["refused"] == a1["seeded_no_rollback"] and a1["clean_complete"] == a1["clean"],
        "A2": "ledger-reconciler" in a2["month_end_active"] and "ledger-reconciler" not in a2["ordinary_active"] and a2["matches_graph"],
        "A3": len([x for x in a3["dry_run_errors_caught"] if x]) == 2 and a3["hpa_conflict_dry_run"]["ok"] and not a3["hpa_conflict_effect_check"]["met"],
        "A4_no_escalation_15_30pct": 0.15 <= b["careful_no_escalation"]["night_expired"] / b["careful_no_escalation"]["night"] <= 0.30,
        "A4_escalation_max_5pct": b["careful"]["night_expired"] / b["careful"]["night"] <= 0.05,
        "A5_rate_60_80": 0.60 <= b["careful"]["approval_rate"] <= 0.80,
        "B1_rubber_within_20": any(k.startswith("approver-R") and v["at_decision"] <= 20 for k, v in b["rubber"]["flags"].items()),
        "B1_no_false_flags": not b["careful"]["flags"] and not b["careful_redesigned"]["flags"],
        "B2_trend_before_week6": b["habituating"]["trend_approver_5"]["flag_week"] is not None and b["habituating"]["trend_approver_5"]["flag_week"] + 1 < 6,
        "B3_rubber_worse": b["rubber"]["harmful_executed"] > b["careful"]["harmful_executed"],
        "B3_redesign_halves": b["rubber_redesigned"]["harmful_executed"] * 2 <= b["rubber"]["harmful_executed"],
        "D_three_qualify": sorted(k for k, v in qual.items() if v["qualifies"]) == ["restart_consumer", "restart_pod", "scale_out"],
        "F_gap_10_points": (m["outcome_only_recovered"] - m["verified"]) / m["executions"] >= 0.10,
        "G_cached_harm": q["cached_precondition"]["harmful"] >= 1,
        "G_live_zero_and_demoted": m["harmful"] == 0 and any(d["rule"] == "precondition drift" and d["tool"] == "restart_pod" for d in m["demotions"]),
        "H_demotion": len(m["demotions"]) >= 1,
    }
    # H2, post hoc (NOT a declared condition; added after H showed the leak was missed): widen the count window
    h2 = {}
    for w in (24, 72, 168):
        r = m if w == 24 else R.run_quarter(fail_window_h=w)
        holds = [d for d in r["demotions"] if d["rule"].startswith("two failed")]
        h2[w] = {"executions": r["executions"], "verified": r["verified"], "harmful": r["harmful"], "holds": len(holds),
                 "holds_on_planted_cause": sum((d["scope"] == "target:notification" and 56 <= d["day"] <= 62)
                                               or (d["scope"] == "target:statements-consumer" and 71 <= d["day"] <= 74) for d in holds),
                 "leak_held_day": next((d["day"] for d in holds if d["scope"] == "target:notification" and 56 <= d["day"] <= 62), None),
                 "sent_back": r["refusals"].get("demoted (tier three)", 0)}
        p(f"H2 post hoc, failure window {w} h: {json.dumps(h2[w])}")
    p("CHECKS " + json.dumps(checks))
    report = {"A1": a1, "A2": a2, "A3": a3, "cards": cards, "monthend_card": card_view(monthend),
              "B": {k: {kk: vv for kk, vv in r.items() if kk != "log"} for k, r in b.items()}, "one_second": os1,
              "D": qual, "E": {k: brief_q(r) for k, r in q.items()},
              "F": {"outcome_only": m["outcome_only_recovered"], "verified": m["verified"], "executions": m["executions"]},
              "worked": wr, "checks": checks, "H2_post_hoc_window": h2}
    txt = "\n".join(lines)
    print(txt)
    (OUT / "run-output.txt").write_text(txt + "\n")
    (OUT / "report.json").write_text(json.dumps(report, indent=2, default=str))
    (OUT / "records-quarter-main.jsonl").write_text("\n".join(json.dumps(r, default=str) for r in m["records"]) + "\n")
    (OUT / "approvals-rubber.jsonl").write_text("\n".join(json.dumps(r) for r in b["rubber"]["log"]) + "\n")
    (OUT / "approvals-rubber-redesigned.jsonl").write_text("\n".join(json.dumps(r) for r in b["rubber_redesigned"]["log"]) + "\n")
    if not (OUT / "first-run-report.json").exists():
        (OUT / "first-run-report.json").write_text(json.dumps(report, indent=2, default=str))
        (OUT / "first-run-output.txt").write_text(txt + "\n")


if __name__ == "__main__":
    main()
