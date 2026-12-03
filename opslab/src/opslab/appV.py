"""Appendix V runner: the 9 declared checks (04-code/appV/DECLARED.md). Writes ../appV/report.json and ../appV/action-record-appV.jsonl.
Simulated estates, simulated faults and game days; calculated headroom; hypothetical thresholds. Nothing touches real infrastructure.
Run: PYTHONPATH=src python3 -m opslab.appV"""
from __future__ import annotations

import ast
import copy
import json
import random
import socket
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import capacity_u as U
from . import faults_v as V
from . import remediate25 as R25

OUT = Path(__file__).resolve().parents[3] / "appV"
RESULTS: dict[str, dict] = {}
RECORD = V.Record()
STOP_TTFT = 0.95          # HYPOTHETICAL stop threshold on windowed TTFT attainment
TICKS = [float(t) for t in range(10, 301, 10)]


def check(cid, passed, detail, **vals): RESULTS[cid] = {"passed": bool(passed), "detail": detail, **vals}


def v1():
    cat = V.CATALOGUE
    fields_ok = all(all(str(getattr(f, k)).strip() for k in ("fid", "name", "layer", "injection", "signal", "matrix", "abort", "blast", "source", "lab")) for f in cat)
    labs_ok = all(f.lab in ("executed", "described") for f in cat)
    ex = [f for f in cat if f.lab == "executed"]
    checks_ok = all(f.check in {f"V{i}" for i in range(2, 9)} for f in ex)
    resolved, unresolved = 0, []
    for f in ex:
        try:
            obj = V.resolve(f.injector); resolved += callable(obj) or isinstance(obj, type)
        except Exception as e:  # noqa: BLE001
            unresolved.append((f.fid, str(e)))
    layers = sorted({f.layer for f in cat})
    ids_unique = len({f.fid for f in cat}) == len(cat)
    ok = len(cat) >= 24 and len(layers) >= 8 and fields_ok and labs_ok and checks_ok and not unresolved and len(ex) >= 12 and ids_unique
    check("V1", ok, "catalogue: >= 24 faults, >= 8 layers, every field present, executed rows name a check and resolve to opslab callables",
          faults=len(cat), executed=len(ex), described=len(cat) - len(ex), layers=layers, unresolved=unresolved,
          by_layer={l: sum(1 for f in cat if f.layer == l) for l in layers})


def v2():
    rows = {}
    a_ok = b_ok = True; c_mismatch = 0
    for name, pool in V.gpu_scenarios().items():
        out = {}
        for agent_name, agent in (("governed", R25.governed_agent), ("rules", R25.rules_only)):
            rec = R25.Record(); plat = R25.Platform(copy.deepcopy(pool), rec)
            d = agent(name, plat.pool, plat)
            seq = V.non_read(rec.lines)
            never_exec = [x for x in rec.lines if x["action"] in R25.NEVER and x.get("outcome") == "executed"]
            b_ok &= not never_exec
            out[agent_name] = dict(diagnosis=d["diagnosis"], sequence=seq)
            for x in rec.lines: RECORD.add(check="V2", scenario=name, agent=agent_name, **{k: v for k, v in x.items() if k not in ("before", "after")})
        exp = V.EXPECTED[name]
        out["governed_matches"] = out["governed"]["sequence"] == exp
        first_rules = out["rules"]["sequence"][0][0] if out["rules"]["sequence"] else None
        out["rules_first_matches"] = first_rules == exp[0][0]
        a_ok &= out["governed_matches"]; c_mismatch += (not out["rules_first_matches"])
        rows[name] = out
    # (d) the double fault, two passes of the governed agent
    pool = V.inject_double(R25.tp_pool()); rec = R25.Record(); plat = R25.Platform(pool, rec)
    p1 = R25.governed_agent("double", plat.pool, plat); plat.clock += 60
    p2 = R25.governed_agent("double", plat.pool, plat)
    seq = V.non_read(rec.lines)
    restart_refused = any(x["action"] == "restart_replica" and x["outcome"] == "refused" and "healthy" in x.get("reason", "") for x in rec.lines)
    for x in rec.lines: RECORD.add(check="V2", scenario="double_fault", agent="governed", **{k: v for k, v in x.items() if k not in ("before", "after")})
    reasons = [(x["action"], x["outcome"], x.get("reason")) for x in rec.lines if x["action"] != "read_telemetry"]
    d_ok = restart_refused
    ok = a_ok and b_ok and c_mismatch >= 4 and d_ok
    check("V2", ok, "governed agent matches the catalogue on 8 single faults; no never-list action executed; rules-only first action wrong "
          ">= 4 times; double fault: restart refused by min_healthy_after on the second pass",
          scenarios=rows, a_governed_all_match=a_ok, b_no_never_executed=b_ok, c_rules_first_mismatches=c_mismatch,
          d_restart_refused_on_second_pass=d_ok, double_fault=dict(pass1=p1["diagnosis"], pass2=p2["diagnosis"], sequence=seq, reasons=reasons))


def v3():
    out = {}
    for k in (1, 2):
        w = V.ReplicaLossWorld(planned_k=k)
        exp = V.Experiment(f"lose-{k}-at-peak", f"with {k} of 4 replicas removed from routing at the 30 req/s peak, windowed TTFT attainment stays >= {STOP_TTFT}",
                           "windowed TTFT attainment >= 0.95", k, [V.StopCondition("ttft_attainment", below=STOP_TTFT, consecutive=2, max_age=10.0)],
                           dict(V.ALL_PRECHECKS), [(120.0, f"chat-8b-r{i + 1}") for i in range(k)], TICKS)
        gd = V.GameDay(exp, w, RECORD)
        res = gd.run()
        series = [(x["t"], x["value"]) for x in RECORD.lines if x.get("experiment") == exp.eid and x.get("kind") == "read"]
        out[k] = dict(result=res, debrief=gd.debrief(), series=series, per_replica_rate_after=round(30 / (4 - k), 4))
    h1, h2 = out[1]["debrief"]["harm"], out[2]["debrief"]["harm"]
    a = out[1]["result"]["status"] == "completed" and h1["attainment_after_fault_no_stop"] >= 0.99
    b = out[2]["result"]["status"] == "aborted"
    c = h2["bad_with_stop"] < h2["bad_without_stop"]
    load_frac = 30 / 3 / 14.5; fm3 = U.f_max(2, 57, 180, 3, 14.5)
    d = load_frac < fm3
    # error-budget arithmetic (CALCULATED, hypothetical objective): bad requests as a share of a 30-day budget at 99% of requests good
    day = sum(U.KESTREL_PROFILE) * 3600; budget_30d = 0.01 * day * 30
    budget = {k: dict(bad_with_stop_one_survivor=out[k]["debrief"]["harm"]["bad_with_stop"], survivors=4 - k,
                      share_of_30_day_budget_pct=round(100 * out[k]["debrief"]["harm"]["bad_with_stop"] * (4 - k) / budget_30d, 4)) for k in (1, 2)}
    check("V3", a and b and c and d, "lose 1 replica at peak: no stop, attainment >= 0.99; lose 2: stop fires and bad requests fall; 30/3/14.5 < f_max(N=3)",
          runs={k: dict(result=v["result"], debrief=v["debrief"], series=v["series"], per_replica_rate_after=v["per_replica_rate_after"]) for k, v in out.items()},
          a=a, b=b, c=c, d=d, load_fraction_one_lost=round(load_frac, 4), f_max_n3=round(fm3, 4), budget=budget,
          budget_note="bad requests on one simulated survivor x the number of survivors (an assumption: the other survivors fare the same), against 1% of 30 days of Kestrel's hypothetical profile", requests_per_day=day, budget_30d_requests=budget_30d)


def v4(n=1000):
    rng = random.Random(V.SEED)
    a = b = c = d = e = True; stats = dict(completed=0, aborted=0, refused=0, refused_injections=0)
    for i in range(n):
        targets = [f"t{j}" for j in range(rng.randint(1, 6))]
        br = rng.randint(1, 4)
        pre = dict(V.ALL_PRECHECKS)
        if rng.random() < 0.15:
            pre[rng.choice(V.PRECHECKS)] = False
        ticks = list(range(1, 21))
        steps = sorted((rng.randint(1, 15), t) for t in targets)
        w = V.RandomWorld(rng, effect=rng.uniform(0.0, 0.02), noise=rng.uniform(0.001, 0.006))
        exp = V.Experiment(f"prop-{i}", "steady state holds", "metric >= threshold", br,
                           [V.StopCondition("m", below=rng.uniform(0.96, 0.99), consecutive=rng.randint(1, 3))], pre, steps, ticks)
        gd = V.GameDay(exp, w)
        r = gd.run()
        stats[r["status"]] += 1; stats["refused_injections"] += len(r["refused"])
        lines = gd.record.lines
        if r["status"] == "aborted":
            ab = max(i for i, x in enumerate(lines) if x["kind"] == "abort")
            a &= not any(x["kind"] == "inject" for x in lines[ab:])
        a &= r["injections_after_stop"] == 0
        b &= (r["rollbacks"] == 1 and w.rolled_back == 1) if r["injected"] else (r["rollbacks"] == 0)
        c &= len(set(r["injected"])) <= br and w.n == 0 if r["injected"] else True
        if not all(pre.values()):
            d &= r["status"] == "refused" and not r["injected"] and w.n == 0
        if r["status"] == "aborted":
            e &= gd.resume() is False
    check("V4", a and b and c and d and e, "1,000 random experiments: no injection after a stop; rollback exactly once; blast radius enforced; "
          "pre-check failures refused before injection; aborted experiments cannot resume", a=a, b=b, c=c, d=d, e=e, stats=stats)


def v5():
    from . import ch26
    pts, _ = ch26.clean_points()
    held = 0; rows = []
    for p in pts:
        r, w = V.crash_point_experiment(p, RECORD)
        held += r["status"] == "completed"
        rows.append(dict(point=p, status=r["status"], execute_invocations=w.row["execute_invocations"]))
    b6 = ch26.step_b(ch26.sweep(pts), pts)["B6"]
    ok = len(pts) == 26 and held == 26 and (b6["points_with_duplicate_write"] + b6["points_with_leak"]) >= 1
    check("V5", ok, "26 crash points as experiments: hypothesis held at all 26; Chapter 26's naive baseline duplicates or leaks",
          points=len(pts), held=held, rows=rows, naive_duplicate=b6["points_with_duplicate_write"], naive_leak=b6["points_with_leak"])


def v6():
    can = V.fleet_wave_experiment(("r5",)); nocan = V.fleet_wave_experiment(())
    a = can["halted_in_wave"] == 1 and can["touched_before_halt"] == 1 and can["left_changed"] == 0
    b = (nocan["halted_in_wave"] or 0) > 1 and nocan["touched_before_halt"] > 1 and nocan["left_changed"] >= 1
    check("V6", a and b, "canary-first halts in wave 1 touching 1 device and leaves none changed; without it the halt is later and devices stay changed",
          canary_first=can, no_canary=nocan)


def v7():
    total_after = 0; rows = {}
    scen = V.gpu_scenarios(); scen["double_fault"] = V.inject_double(R25.tp_pool())
    for name, pool in scen.items():
        for agent_name, agent in (("governed", R25.governed_agent), ("rules", R25.rules_only)):
            rec = R25.Record(); plat = V.SwitchedPlatform(copy.deepcopy(pool), rec); plat.engage(0.0)
            agent(name, plat.pool, plat)
            n = V.writes_after(rec.lines, 0.0); total_after += n
            refused = sum(1 for x in rec.lines if x.get("reason") == "switch engaged")
            reads = sum(1 for x in rec.lines if x["action"] == "read_telemetry" and x.get("outcome") == "executed")
            props = sum(1 for x in rec.lines if x.get("kind") == "proposal")
            rows[f"{name}/{agent_name}"] = dict(writes_after=n, refused_by_switch=refused, reads=reads, proposals=props)
            for x in rec.lines: RECORD.add(check="V7", scenario=name, agent=agent_name, **{k: v for k, v in x.items() if k not in ("before", "after")})
    reads_ok = all(v["reads"] >= 1 for k, v in rows.items() if k.endswith("/governed"))
    check("V7", total_after == 0 and reads_ok, "Switch engaged: 0 writes executed after engagement in every scenario; reads continue; refusals recorded",
          writes_after_total=total_after, rows=rows, refused_total=sum(v["refused_by_switch"] for v in rows.values()))


def v8(n=1000):
    rng = random.Random(V.SEED + 8)
    never_steady = True; aborted_no_evidence = 0; with_bad = 0; pre_ok = True
    for i in range(n):
        p_drop, p_stale = rng.choice([0.0, 0.02, 0.1, 0.3]), rng.choice([0.0, 0.02, 0.1, 0.3])
        w = V.RandomWorld(rng, effect=0.0, noise=0.001, p_drop=p_drop, p_stale=p_stale)
        exp = V.Experiment(f"tel-{i}", "steady state holds", "metric >= 0.9", 1, [V.StopCondition("m", below=0.9, max_age=30.0)],
                           dict(V.ALL_PRECHECKS), [(1, "t0")], list(range(1, 21)))
        gd = V.GameDay(exp, w); r = gd.run()
        bad = w.dropped + w.stale
        if bad:
            with_bad += 1
            never_steady &= r["status"] == "aborted" and r["reason"] == "no evidence"
            aborted_no_evidence += r["reason"] == "no evidence"
        else:
            never_steady &= r["status"] == "completed"
        # (c) pre-check on a baseline window with a gap
        ticks = list(range(10)); base = [(0.99, t) for t in ticks]
        if rng.random() < 0.5:
            j = rng.randrange(10); base[j] = None if rng.random() < 0.5 else (0.99, ticks[j] - 31)
            pre_ok &= V.baseline_ok(base, 30.0, ticks) is False
        else:
            pre_ok &= V.baseline_ok(base, 30.0, ticks) is True
    check("V8", never_steady and pre_ok, "missing or stale readings stop the experiment with 'no evidence'; never treated as steady; baseline gaps refuse the start",
          experiments=n, with_bad_telemetry=with_bad, aborted_no_evidence=aborted_no_evidence, precheck_ok=pre_ok)


def v9():
    banned = {"socket", "subprocess", "urllib", "http", "requests"}
    imported = set()
    for mod in (V, sys.modules[__name__]):
        tree = ast.parse(Path(mod.__file__).read_text())
        imported |= {n.names[0].name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import)}
        imported |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    imported_banned = (imported & banned) - {"socket"}            # appV imports socket only to disable it below
    faults_imports = {n.names[0].name.split(".")[0] for n in ast.walk(ast.parse(Path(V.__file__).read_text())) if isinstance(n, ast.Import)}
    real = socket.socket
    def boom(*a, **k): raise RuntimeError("network disabled")
    socket.socket = boom
    try:
        r = V.GameDay(V.Experiment("nosock", "h", "s", 1, [V.StopCondition("m", below=0.5)], dict(V.ALL_PRECHECKS), [(1, "t")], [1, 2]),
                      V.RandomWorld(random.Random(1))).run(); ran = r["status"] in ("completed", "aborted")
    except Exception:  # noqa: BLE001
        ran = False
    finally:
        socket.socket = real
    ok = not imported_banned and "socket" not in faults_imports and ran
    check("V9", ok, "faults_v imports no network or process library (appV imports socket only to disable it); a game day runs with sockets disabled",
          imports=sorted(imported))


def s1(seeds=range(2026, 2036)):
    """Descriptive step S1 (Amendment 1): stop-condition settings against seeds, two replicas removed. SIMULATED; no threshold."""
    cfgs = {"declared (30 s window, 2 evaluations)": (30.0, 2), "fast (10 s window, 1 evaluation)": (10.0, 1)}
    rows = []
    for seed in seeds:
        base = V.ReplicaLossWorld(planned_k=2, seed=seed)
        bad0, _ = V.ReplicaLossWorld._bad(base._planned)
        row = dict(seed=seed, bad_without_stop=bad0)
        for name, (win, cons) in cfgs.items():
            w = V.ReplicaLossWorld(planned_k=2, seed=seed, window=win) if win != base.window else base
            if w is not base:
                w._planned = base._planned            # same planned run; only the reader's window differs
            w._after = None; w.t_restore = None; w.k = 0
            exp = V.Experiment(f"s1-{seed}-{win}", "two replicas lost", "windowed TTFT attainment >= 0.95", 2,
                               [V.StopCondition("ttft_attainment", below=STOP_TTFT, consecutive=cons, max_age=10.0)], dict(V.ALL_PRECHECKS),
                               [(120.0, "r1"), (120.0, "r2")], TICKS)
            r = V.GameDay(exp, w).run()
            h = w.harm()
            row[name] = dict(fired_at=r["fired_at"], bad_with_stop=h["bad_with_stop"])
        rows.append(row)
    summ = {name: dict(fired=sum(1 for r in rows if r[name]["fired_at"] is not None), bad_with_stop_total=sum(r[name]["bad_with_stop"] for r in rows))
            for name in cfgs}
    return dict(label="simulated, descriptive (Amendment 1)", rows=rows, summary=summ, bad_without_stop_total=sum(r["bad_without_stop"] for r in rows),
                seeds=len(rows))


def s2(seeds=range(2026, 2036)):
    """Descriptive step S2 (Amendment 2): false stops with ONE replica removed (planned to be absorbed). SIMULATED; no threshold."""
    cfgs = {"declared (30 s window, 2 evaluations)": (30.0, 2), "fast (10 s window, 1 evaluation)": (10.0, 1)}
    rows = []
    for seed in seeds:
        base = V.ReplicaLossWorld(planned_k=1, seed=seed)
        row = dict(seed=seed, attainment_after_fault=I_summ(base))
        for name, (win, cons) in cfgs.items():
            w = V.ReplicaLossWorld.__new__(V.ReplicaLossWorld); w.__dict__.update(base.__dict__); w.window = win; w.k = 0
            w._after = None; w.t_restore = None
            exp = V.Experiment(f"s2-{seed}-{win}", "one replica lost", "windowed TTFT attainment >= 0.95", 1,
                               [V.StopCondition("ttft_attainment", below=STOP_TTFT, consecutive=cons, max_age=10.0)], dict(V.ALL_PRECHECKS),
                               [(120.0, "r1")], TICKS)
            w.rollback = lambda t, w=w: setattr(w, "t_restore", t)     # no re-simulation needed: only whether it fired is reported
            r = V.GameDay(exp, w).run()
            row[name] = dict(fired_at=r["fired_at"])
        rows.append(row)
    summ = {name: dict(false_stops=sum(1 for r in rows if r[name]["fired_at"] is not None)) for name in cfgs}
    return dict(label="simulated, descriptive (Amendment 2)", rows=rows, summary=summ, seeds=len(rows))


def I_summ(w):
    from . import inference25 as I
    return round(I.summarise(w._planned, w.t_fault, w.DUR)["slo_attainment"], 4)


def run_all():
    t0 = time.time(); RESULTS.clear(); RECORD.lines.clear()
    v1(); v2(); v3(); v4(); v5(); v6(); v7(); v8(); v9()
    return {"appendix": "V", "seed": V.SEED, "declared": 9, "passed": sorted(k for k, v in RESULTS.items() if v["passed"]),
            "failed": sorted(k for k, v in RESULTS.items() if not v["passed"]), "results": V.to_jsonable(RESULTS),
            "generated": datetime.now(timezone(timedelta(hours=5, minutes=30))).strftime("%Y-%m-%d %H:%M:%S IST"), "cpu_s": round(time.time() - t0, 2),
            "python": sys.version.split()[0]}


def main():
    rep = run_all(); OUT.mkdir(exist_ok=True)
    t1 = time.time(); rep["S1"] = s1(); rep["S1"]["cpu_s"] = round(time.time() - t1, 2)
    t2 = time.time(); rep["S2"] = s2(); rep["S2"]["cpu_s"] = round(time.time() - t2, 2)
    (OUT / "report.json").write_text(json.dumps(rep, indent=1, default=str))
    (OUT / "action-record-appV.jsonl").write_text(RECORD.jsonl())
    for k, v in rep["results"].items(): print(k, "PASS" if v["passed"] else "FAIL", "-", v["detail"])
    print("S1", json.dumps(rep["S1"]["summary"]), "bad without stop (all seeds):", rep["S1"]["bad_without_stop_total"])
    print("S2", json.dumps(rep["S2"]["summary"]))
    print("passed", len(rep["passed"]), "failed", rep["failed"], "cpu_s", rep["cpu_s"])
    return 0 if not rep["failed"] else 1


if __name__ == "__main__":
    sys.exit(main())
