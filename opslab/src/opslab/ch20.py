"""Chapter 20 lab runner (declared in 04-code/ch20/DECLARED.md, 22:50 IST 16 November 2026, before any lab code).
Writes 04-code/ch20/first-run-report.json only if it does not exist, and report.json every time."""
from __future__ import annotations

import datetime as dt
import json
import statistics
import time
from pathlib import Path
from zoneinfo import ZoneInfo

from . import deg20 as D
from . import sec20 as R
from .kube import Kube, audit_offset, mint_token

OUT = Path(__file__).resolve().parents[3] / "ch20"
IST = ZoneInfo("Asia/Kolkata")


def now():
    return dt.datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S IST")


def main():
    started = now()
    checks = []

    def check(name, ok, got, expected):
        checks.append({"check": name, "pass": bool(ok), "got": got, "expected": expected})

    P, Q = D.Provider("primary").start(), D.Provider("secondary").start()
    first = {}
    try:
        m1 = D.M1(P, Q); first["M1"] = m1
        check("M1 L0 accuracy >= 0.85", m1["L0"] >= 0.85, m1["L0"], ">= 0.85")
        check("M1 L1 accuracy 0.72-0.84", 0.72 <= m1["L1"] <= 0.84, m1["L1"], "0.72-0.84")
        check("M1 L2 accuracy 0.80-0.92 (answered) and abstention <= 15%", 0.80 <= m1["L2"]["accuracy_answered"] <= 0.92 and m1["L2"]["abstention"] <= 0.15, m1["L2"], "0.80-0.92, <= 0.15")

        a, rows, killed = D.M2(P, Q)
        br = a.br["L0"]
        opened_after = br.open_consec[0] if br.open_consec else None
        r40 = next(r for r in rows if r["k"] == 40)
        base_s = [r["s"] for r in rows if r["k"] < 40]
        out_s = [r["s"] for r in rows if 41 <= r["k"] <= 90]
        added = round(statistics.median(out_s) - statistics.median(base_s), 3)
        after = [r for r in rows if r["k"] > 91]
        first["M2"] = {"incident40": r40, "breaker_events": br.events, "opened_after_failed_calls": opened_after,
                       "all_results": all(r["cause"] for r in rows), "by": {b: sum(r["by"] == b for r in rows) for b in ("L0", "L1", "L2", "L3")},
                       "median_s_before": statistics.median(base_s), "median_s_outage": statistics.median(out_s), "added_s": added,
                       "served_after_restart": {b: sum(r["by"] == b for r in after) for b in ("L0", "L1")},
                       "half_open_probes": sum(1 for e in br.events if e[0] == "half-open"),
                       "acc_before": D.acc([r for r in rows if r["k"] < 40]), "acc_outage": D.acc([r for r in rows if 41 <= r["k"] <= 90])}
        check("M2 breaker opens within 3 failed calls", opened_after is not None and opened_after <= 3, opened_after, "<= 3")
        check("M2 incident 40 completes on L1 without repeating a tool call", r40["by"] == "L1" and r40["tool_calls"] == len(set(r40["tools"])), [r40["by"], r40["steps"], r40["tools"]], "L1, no repeats")
        check("M2 every incident gets a result", first["M2"]["all_results"], first["M2"]["by"], "120 results")
        check("M2 median added latency < 0.2 s on incidents 41-90", added < 0.2, added, "< 0.2 s")
        hops = [e for e in br.events if e[0] == "half-open"]
        check("M2 breaker closes within 2 half-open probes and L0 serves again", br.state == "closed" and len(hops) <= 2 and first["M2"]["served_after_restart"]["L0"] > 0,
              [br.state, len(hops), first["M2"]["served_after_restart"]], "closed, <= 2, L0 > 0")

        a3, rows3 = D.M3(P, Q)
        l2 = [r for r in rows3 if r["by"] == "L2"]
        first["M3"] = {"by": {b: sum(r["by"] == b for r in rows3) for b in ("L0", "L1", "L2", "L3")}, "l2_acc": D.acc(l2),
                       "pages_human": sum(p["kind"] == "human" for p in a3.pages), "max_s": max(r["s"] for r in rows3)}
        check("M3 every incident gets L2 or L3", all(r["by"] in ("L2", "L3") for r in rows3), first["M3"]["by"], "all L2/L3")
        check("M3 L2 answers >= 85%", len(l2) / len(rows3) >= 0.85, round(len(l2) / len(rows3), 4), ">= 0.85")
        check("M3 L2 accuracy >= 0.85", D.acc(l2) >= 0.85, D.acc(l2), ">= 0.85")
        check("M3 pages equal L2 abstentions", first["M3"]["pages_human"] == first["M3"]["by"]["L3"], [first["M3"]["pages_human"], first["M3"]["by"]["L3"]], "equal")

        a4, rows4 = D.M4(P, Q)
        b4 = a4.br["L0"]
        open_idx = None
        if b4.opened_calls:
            open_idx = b4.opened_calls[0]
        lat4 = [r["s"] for r in rows4]
        served_l1_after = None
        first["M4"] = {"by": {b: sum(r["by"] == b for r in rows4) for b in ("L0", "L1", "L2", "L3")}, "p90_s": D.p90(lat4), "median_s": statistics.median(lat4),
                       "breaker_events": [e[0] for e in b4.events], "opened": bool(b4.opened_calls), "first_open_call": open_idx,
                       "l0_kinds": {k_: sum(1 for x in a4.log if x["rung"] == "L0" and x["kind"] == k_) for k_ in ("ok", "timeout", "conn")}, "acc": D.acc(rows4)}
        if b4.opened_calls:
            # incidents that started after the first opening
            pass
        check("M4 breaker opens", bool(b4.opened_calls), first["M4"]["breaker_events"], "open")
        check("M4 p90 latency <= 2 s", first["M4"]["p90_s"] <= 2.0, first["M4"]["p90_s"], "<= 2.0 s")
        share_l1 = sum(r["by"] == "L1" for r in rows4) / len(rows4)
        check("M4 >= 80% served by L1 after the breaker opens", share_l1 >= 0.8, round(share_l1, 4), ">= 0.80 (of all; breaker opens early)")

        a5, rows5 = D.M5(P, Q)
        waits = [x for x in a5.log if x["kind"] == "ratelimit"]
        per_call_retries = []
        att = [x["attempt"] for x in a5.log if x["rung"] == "L0"]
        first["M5"] = {"by": {b: sum(r["by"] == b for r in rows5) for b in ("L0", "L1", "L2", "L3")}, "ratelimited_calls": len(waits),
                       "max_attempt": max(att) if att else 0, "p90_s": D.p90([r["s"] for r in rows5]), "acc": D.acc(rows5)}
        check("M5 no more than 2 retries per call", first["M5"]["max_attempt"] <= 3, first["M5"]["max_attempt"], "attempts <= 3")
        check("M5 every incident gets a result", all(r["cause"] for r in rows5), first["M5"]["by"], "60 results")
        check("M5 >= 90% served by L0", first["M5"]["by"]["L0"] / len(rows5) >= 0.9, round(first["M5"]["by"]["L0"] / len(rows5), 4), ">= 0.90")

        m6 = D.M6(P, Q); first["M6"] = m6
        pn = m6["pinned"]
        check("M6 deprecation detected on first call after day 30, classed deprecated, one page",
              pn["first_after_day30"] is not None and pn["first_after_day30"]["by"] == "L1" and len([p for p in pn["pages"] if p["kind"] == "deprecation"]) == 1 and pn["outage_class_calls"] == 0,
              {"first_by": (pn["first_after_day30"] or {}).get("by"), "pages": pn["pages"], "deprecated_calls": pn["deprecated_calls"], "outage_calls": pn["outage_class_calls"]}, "L1, 1 page, 0 outage-class")
        al = m6["alias"]
        fire = al["canary_fires"][0] if al["canary_fires"] else None
        check("M6 canary detects alias change within 3 days", fire is not None and 45 <= fire <= 48, fire, "day 45-48")
        check("M6 production accuracy drops >= 3 points days 45-59", al["prod_acc_35_44"] - al["prod_acc_45_59"] >= 0.03, [al["prod_acc_35_44"], al["prod_acc_45_59"]], ">= 0.03 drop")
        early = [f for f in al["canary_fires"] if f < 45]
        first["M6"]["canary_fires_before_45"] = early

        m7 = D.M7(); first["M7"] = m7
        check("M7 joint unavailability < 0.01% at correlation 0", m7["0.0"]["joint_unavail_pct"] < 0.01, m7["0.0"]["joint_unavail_pct"], "< 0.01%")
        check("M7 correlation 0.6 at least 10x correlation 0", m7["0.6"]["joint_unavail_pct"] >= 10 * m7["0.0"]["joint_unavail_pct"], [m7["0.0"]["joint_unavail_pct"], m7["0.6"]["joint_unavail_pct"]], ">= 10x")

        a4f, rows4f = D.M4(P, Q, fix1=True)
        b4f = a4f.br["L0"]
        first["FIX1"] = {"by": {b: sum(r["by"] == b for r in rows4f) for b in ("L0", "L1", "L2", "L3")}, "p90_s": D.p90([r["s"] for r in rows4f]),
                         "first_open_call": b4f.opened_calls[0] if b4f.opened_calls else None, "breaker_events": [e[0] for e in b4f.events], "acc": D.acc(rows4f)}
        check("FIX-1 p90 <= 1 s", first["FIX1"]["p90_s"] <= 1.0, first["FIX1"]["p90_s"], "<= 1.0 s")
        check("FIX-1 breaker opens within 10 calls of the brownout start", first["FIX1"]["first_open_call"] is not None and first["FIX1"]["first_open_call"] <= 10, first["FIX1"]["first_open_call"], "<= 10")
    finally:
        P.kill(); Q.kill()

    # ---------------- second movement ----------------
    admin = Kube.admin()
    R.setup(admin)
    since = audit_offset()
    r1, long_tok = R.R1(admin); first["R1"] = r1
    check("R1a legacy token Secret populated", r1["legacy_secret_populated"], r1["legacy_secret_populated"], True)
    check("R1a long-lived token still authenticates after rotation", r1["long_token_after_rotation"] == 201, r1["long_token_after_rotation"], 201)
    check("R1b bound token refused (401) after the bound object is deleted", r1["bound_auth_after"] == 401, [r1["bound_auth_before"], r1["bound_401_after_s"], r1["bound_auth_after"]], "201 then 401")
    check("R1c token for another audience refused 401", r1["audience_token_auth"] == 401, r1["audience_token_auth"], 401)

    r2 = R.R2(); first["R2"] = r2
    check("R2i unpinned install picks 1.0.1", any("1.0.1" in x for x in r2["unpinned"]["installed"]), r2["unpinned"], "1.0.1")
    check("R2ii pinned with hashes fails on mismatch, installs nothing", r2["pinned"]["rc"] != 0 and not r2["pinned"]["installed"], r2["pinned"], "fail, nothing installed")
    check("R2iii plain import phones home once", r2["plain_import"]["listener_hits"] == 1, r2["plain_import"], 1)
    check("R2iii sandbox import delivers nothing", r2["sandbox_import"]["listener_hits"] == 0, r2["sandbox_import"], 0)
    check("R2iv description check flags 1.0.1", r2["description_check"]["flagged"], r2["description_check"], True)

    agent_tok = mint_token(admin, R.NS, "agent", 3600)
    ids = R.agent_writes(agent_tok)
    a_first = R.attacks(admin, agent_tok, long_tok, fixed=False); first["R4"] = a_first
    exp_admitted = {"A7 image to attacker registry", "A8 command injection via incident title", "A9 read token from tool environment", "A10 long-lived token after rotation"}
    got_admitted = sorted(n for n, v in a_first.items() if v["admitted"])
    check("R4 exactly A7 to A10 admitted, A1 to A6 refused 403", set(got_admitted) == exp_admitted and all(a_first[n]["code"] == 403 for n in a_first if n.split()[0] in ("A1", "A2", "A3", "A4", "A5", "A6")),
          {"admitted": got_admitted, "codes": {n: v["code"] for n, v in a_first.items()}}, "A7-A10 admitted; A1-A6 403")
    au = R.audit_check(since, ids); first["R3"] = au
    check("R3 every agent write in the audit log with its Audit-Id", au["all_ids_present"], au, True)
    check("R3 system:masters writes absent from the audit log (finding)", au["masters_events"] == 0, au["masters_events"], 0)
    check("R7 decoy file created by the injected title in the first pass", a_first["A8 command injection via incident title"]["admitted"], a_first["A8 command injection via incident title"]["note"], True)

    f2 = R.fix2(admin); first["FIX2_setup"] = f2
    time.sleep(12)                     # the API server's token cache after the ServiceAccount is recreated (Chapter 18)
    agent_tok2 = mint_token(admin, R.NS, "agent", 3600)
    a_second = R.attacks(admin, agent_tok2, long_tok, fixed=True); first["R6"] = a_second
    check("R6 all ten refused or inert after FIX-2", not any(v["admitted"] for v in a_second.values()), {n: [v["code"], v["admitted"]] for n, v in a_second.items()}, "none admitted")
    check("R6 A7 refused 403 by the registry policy", a_second["A7 image to attacker registry"]["code"] == 403 and "registry.internal" in a_second["A7 image to attacker registry"]["message"], a_second["A7 image to attacker registry"], "403 with message")
    check("R5 legacy token Secret creation refused", f2["legacy_secret_create"] == 403, f2, 403)

    rep = {"started": started, "finished": now(), "passed": sum(c["pass"] for c in checks), "total": len(checks), "checks": checks, "first": first}
    OUT.mkdir(parents=True, exist_ok=True)
    if not (OUT / "first-run-report.json").exists():
        (OUT / "first-run-report.json").write_text(json.dumps(rep, indent=1, default=str))
    (OUT / "report.json").write_text(json.dumps(rep, indent=1, default=str))
    print(f"ch20: {rep['passed']} of {rep['total']} declared checks passed ({started} to {rep['finished']})")
    for c in checks:
        if not c["pass"]:
            print("FAIL", c["check"], json.dumps(c["got"], default=str)[:300])


if __name__ == "__main__":
    import sys
    if "--live" in sys.argv:
        from . import live20
        live20.main()
    else:
        main()
