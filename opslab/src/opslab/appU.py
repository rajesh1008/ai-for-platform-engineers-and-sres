"""Appendix U runner: the 8 declared checks (04-code/appU/DECLARED.md). Writes ../appU/report.json.
Calculated arithmetic, a simulated knee and hypothetical prices throughout; nothing touches real infrastructure.
Run: PYTHONPATH=src python3 -m opslab.appU"""
from __future__ import annotations

import ast
import json
import math
import random
import socket
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import capacity_u as U
from . import inference25 as I

OUT = Path(__file__).resolve().parents[3] / "appU"
RESULTS: dict[str, dict] = {}
TOL = 1e-9             # relative tolerance for floating-point comparisons of exact identities
F, SPARES = 0.8, 1     # the planning fraction and spares used in the worked plans (declared)
PRICE = 4.00           # HYPOTHETICAL $ per GPU-hour (Chapter 25's placeholder)
HOSTED = [0.10, 0.25, 0.50, 1.00]   # HYPOTHETICAL hosted $ per million output tokens
RAMP, DETECT, START, N_RAMP = 2.0, 57.0, 180.0, 4


def check(cid, passed, detail, **vals): RESULTS[cid] = {"passed": bool(passed), "detail": detail, **vals}


def u1():
    want_tok = [450_911, 901_823, 28_148, 243_450, 486_900, 702_202, 1_404_404, 378_699, 0]
    want_conc = [55, 110, 3, 29, 59, 85, 171, 46, 0]
    rows = []
    for (m, wd, kd, tp) in U.TABLE_25_1:
        b = I.hbm_budget(m, U.H100_CH25, tp, wd, kd)
        rows.append(dict(model=m.name, weights=wd, kv=kd, tp=tp, weights_gib=round(b.weights_per_gpu_gib, 2), kv_gib=round(b.kv_per_gpu_gib, 2),
                         tokens=b.kv_tokens_per_replica, feasible=b.feasible, conc_8192=U.concurrency(m, U.H100_CH25, tp, wd, kd, 8192)))
    tok_ok = [r["tokens"] for r in rows] == want_tok and rows[-1]["feasible"] is False
    conc_ok = [r["conc_8192"] for r in rows] == want_conc
    itl = {b: round(I.decode_step(U.M8, U.H100_CH25, b, 1024)["itl_ms"], 2) for b in (1, 8, 64, 128, 256)}
    itl_ok = itl == {1: 4.83, 8: 5.11, 64: 7.36, 128: 9.92, 256: 15.05}
    cost = U.cost_per_m_tokens(PRICE, 1, 3847.107)
    load = U.load_seconds(U.M70.params * 2, 1e9)
    ok = tok_ok and conc_ok and itl_ok and round(cost, 4) == 0.2888 and round(load, 1) == 141.1
    check("U1", ok, "Chapter 25 reproduced: Table 25.1 tokens and concurrency, Table 25.2 ITL floors, E1 cost, G1 load time",
          rows=rows, itl_ms=itl, cost_per_m=round(cost, 6), load_s_70b_bf16_1GBps=round(load, 2))


def u2():
    grid = [14 + 0.25 * i for i in range(9)]
    knee, runs = U.knee_search(grid)
    plan_rate = 0.8 * knee if knee else None
    seeds = {s: U.simulate_rate(plan_rate, s) for s in (2026, 2027, 2028)} if knee else {}
    roof = I.decode_step(U.M8, U.H100_CH25, 256, 1024)["tokens_per_s"]
    knee_tok = runs[knee]["out_tokens_per_s"] if knee else float("nan")
    mean_out = runs[knee]["out_tokens_per_s"] / runs[knee]["throughput_rps"] if knee else float("nan")
    ok = knee is not None and 14.0 <= knee < 16.0 and all(v["slo_attainment"] >= 0.99 for v in seeds.values()) and roof >= 2 * knee_tok
    slim = lambda d: {k: (round(v, 4) if isinstance(v, float) else v) for k, v in d.items() if k in
                      ("n", "completed", "good", "goodput_rps", "throughput_rps", "out_tokens_per_s", "ttft_p50", "ttft_p99", "tpot_p50", "tpot_p99", "slo_attainment", "preemptions")}
    check("U2", ok, "simulated knee in [14, 16); attainment >= 0.99 at 0.8 x knee for three seeds; roofline >= 2 x the knee's tokens/s",
          knee=knee, grid={r: slim(v) for r, v in runs.items()}, planning_rate=plan_rate, seeds={s: slim(v) for s, v in seeds.items()},
          roofline_tok_s_b256=round(roof, 1), knee_tok_s=round(knee_tok, 1), roofline_over_knee=round(roof / knee_tok, 3), mean_out_tokens=round(mean_out, 2))
    return knee, knee_tok, mean_out


def u3():
    h1 = I.hbm_budget(U.M70, U.H100, 1, "fp8"); h2 = I.hbm_budget(U.M70, U.H200, 1, "fp8")
    a = (not h1.feasible) and h2.feasible and h2.kv_per_gpu_gib > 0
    i100 = I.decode_step(U.M8, U.H100, 1, 1024)["itl_ms"]; i200 = I.decode_step(U.M8, U.H200, 1, 1024)["itl_ms"]
    b = abs((i100 / i200) / (4.8 / 3.35) - 1) <= 0.01
    l = I.hbm_budget(U.M8, U.L40S, 1); t_l = I.decode_step(U.M8, U.L40S, 64, 1024)["tokens_per_s"]; t_h = I.decode_step(U.M8, U.H100, 64, 1024)["tokens_per_s"]
    c = l.feasible and t_l < 0.30 * t_h
    table = []
    for g in (U.H100, U.H200, U.L40S):
        bud = I.hbm_budget(U.M8, g, 1)
        d1 = I.decode_step(U.M8, g, 1, 1024); d64 = I.decode_step(U.M8, g, 64, 1024)
        table.append(dict(gpu=g.name, kv_tokens=bud.kv_tokens_per_replica, conc_8192=U.concurrency(U.M8, g, 1, ctx=8192), conc_1024=U.concurrency(U.M8, g, 1, ctx=1024),
                          itl_b1_ms=round(d1["itl_ms"], 3), tok_s_b64=round(d64["tokens_per_s"], 1), bound_b64=d64["bound"],
                          parity_price_ratio=round(U.price_ratio_for_parity(d64["tokens_per_s"], t_h), 4)))
    m70 = []
    for g in (U.H100, U.H200):
        for wd, tp in (("fp8", 1), ("bf16", 2), ("fp8", 2)):
            bud = I.hbm_budget(U.M70, g, tp, wd)
            m70.append(dict(gpu=g.name, weights=wd, tp=tp, feasible=bud.feasible, kv_tokens=bud.kv_tokens_per_replica, conc_8192=U.concurrency(U.M70, g, tp, wd, ctx=8192)))
    conv = dict(gib=I.hbm_budget(U.M8, U.H100_CH25, 1).kv_tokens_per_replica, gb=I.hbm_budget(U.M8, U.H100, 1).kv_tokens_per_replica)
    check("U3", a and b and c, "70B FP8 TP=1: H100 no, H200 yes; ITL ratio = bandwidth ratio within 1%; 8B loads on L40S and its b64 roofline < 30% of H100's",
          h100_70b_fp8_tp1=h1.as_dict(), h200_70b_fp8_tp1=h2.as_dict(), itl_ratio=round(i100 / i200, 5), bw_ratio=round(4.8 / 3.35, 5),
          l40s_over_h100_b64=round(t_l / t_h, 4), table_8b=table, table_70b=m70, convention_8b_kv_tokens=conv)


def u4(knee):
    rng = random.Random(U.SEED); bad = []
    for _ in range(5000):
        peak, k, f, s = rng.uniform(0.1, 500), rng.uniform(0.5, 50), rng.uniform(0.5, 0.95), rng.randint(0, 3)
        n = U.replicas(peak, k, f, s)
        ok_a = peak / n <= f * k * (1 + TOL)
        ok_b = peak / (n - s) <= f * k * (1 + TOL)
        ok_c = (U.replicas(peak * 1.1, k, f, s) >= n and U.replicas(peak, k * 1.1, f, s) <= n and U.replicas(peak, k, min(0.95, f * 1.05), s) <= n)
        ok_d = n >= 1 + s
        if not (ok_a and ok_b and ok_c and ok_d): bad.append(dict(peak=peak, knee=k, f=f, spares=s, n=n))
    inter = {tp: U.interruptions_per_replica_day(U.PER_GPU_DAY, tp) for tp in (1, 2, 4, 8)}
    lin = all(math.isclose(inter[tp], tp * inter[1], rel_tol=TOL) for tp in inter)
    worked = dict(peak=max(U.KESTREL_PROFILE), knee=knee, f=F, spares=SPARES, replicas=U.replicas(max(U.KESTREL_PROFILE), knee, F, SPARES),
                  per_replica_at_peak=round(max(U.KESTREL_PROFILE) / U.replicas(max(U.KESTREL_PROFILE), knee, F, 0), 4))
    check("U4", not bad and lin, "5,000 random cases: f x knee respected with all up and with spares lost; monotone; >= 1 + spares; interruptions scale with TP",
          violations=bad[:5], n_violations=len(bad), per_gpu_day=U.PER_GPU_DAY, per_replica_day=inter,
          per_year_32_gpus={tp: round(inter[tp] * 365 * 32 / tp, 2) for tp in inter}, worked=worked)


def u5(knee, knee_tok, mean_out):
    c1 = U.cost_per_m_tokens(PRICE, 1, knee_tok); c03 = U.cost_per_m_tokens(PRICE, 1, knee_tok, load=0.3)
    a = math.isclose(c03 / c1, 1 / 0.3, rel_tol=TOL)
    P = U.KESTREL_PROFILE
    st = U.plan_static(P, knee, F, SPARES); hr = U.plan_hourly(P, knee, F, SPARES)
    ideal = U.ideal_replica_hours(P, knee, F)
    b = hr.gpu_hours < st.gpu_hours and hr.gpu_hours >= ideal
    cs, ch = U.plan_cost(st, P, PRICE, mean_out), U.plan_cost(hr, P, PRICE, mean_out)
    e = U.energy_kwh_per_m_tokens(U.MAX_WATTS["H100 SXM 80GB"], 1, knee_tok)
    c = math.isclose(e, 700 / knee_tok / 3.6e6 * 1e6, rel_tol=TOL)
    check("U5", a and b and c, "cost identity (1/L); hourly plan uses fewer GPU-hours than static and no fewer than the ideal; energy identity at 700 W",
          cost_at_knee=round(c1, 6), cost_at_0_3=round(c03, 6), ratio=round(c03 / c1, 6), static=dict(replicas=st.replicas_by_hour[0], **{k: round(v, 4) for k, v in cs.items()}),
          hourly=dict(replicas_by_hour=hr.replicas_by_hour, **{k: round(v, 4) for k, v in ch.items()}), ideal_replica_hours=ideal,
          kwh_per_m_out_tokens_at_700w=round(e, 4), wh_per_k_requests_at_700w=round(700 / (knee_tok / mean_out) / 3.6, 3))
    return c1, cs, ch


def u6(c_knee, cs, ch):
    rng = random.Random(U.SEED); res = {}; ok = True
    for ov in (1.0, 1.5):
        for p in HOSTED:
            ls = U.break_even_load(c_knee, p, ov)
            at = U.cost_per_m_tokens(PRICE, 1, 1e6 / 3600 * PRICE / c_knee, load=ls, overhead=ov)   # tokens/s that give c_knee at L = 1
            ok &= math.isclose(at, p, rel_tol=TOL)
            for _ in range(1000):
                L = 1 - rng.random()
                cheaper = c_knee * ov / L < p
                ok &= (cheaper == (L > ls)) or math.isclose(L, ls, rel_tol=TOL)
            res[f"{ov}x @ ${p:.2f}"] = dict(break_even_load=round(ls, 4), cannot_win=ls > F,
                                           static_plan_wins=cs["average_load"] > ls, hourly_plan_wins=ch["average_load"] > ls)
    check("U6", ok, "break-even identity holds; cheaper exactly when L > L*; prices at which L* > 0.8 reported", break_even=res,
          static_load=round(cs["average_load"], 4), hourly_load=round(ch["average_load"], 4))


def u7(knee):
    arrive = 300 + 57 + 180
    fm = U.f_max(RAMP, DETECT, START, N_RAMP, knee)
    at = U.fluid_peak_ratio(fm, RAMP, DETECT, START, N_RAMP, knee); over = U.fluid_peak_ratio(fm + 0.05, RAMP, DETECT, START, N_RAMP, knee)
    ok = arrive == 537 and at <= 1 + TOL and over > 1
    loads = {f"{bw:g} GB/s": dict(m70_bf16=round(U.load_seconds(U.M70.params * 2, bw * 1e9), 2), m70_fp8=round(U.load_seconds(U.M70.params, bw * 1e9), 2),
                                  m8_bf16=round(U.load_seconds(U.M8.params * 2, bw * 1e9), 2)) for bw in (1, 7, 25)}
    check("U7", ok, "Chapter 25 timing 300 + 57 + 180 = 537 s; a plan at f_max absorbs the ramp, f_max + 0.05 does not",
          capacity_arrives_s=arrive, f_max=round(fm, 4), peak_ratio_at_f_max=round(at, 9), peak_ratio_at_plus_005=round(over, 4),
          headroom_rps=round(RAMP * (DETECT + START) / 60, 4), n=N_RAMP, knee=knee, ramp_rps_per_min=RAMP, load_seconds=loads)


def u8():
    src = Path(U.__file__).read_text(); tree = ast.parse(src)
    banned = {"socket", "subprocess", "urllib", "http", "requests"}
    imported = {n.names[0].name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import)} | {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    real = socket.socket
    def boom(*a, **k): raise RuntimeError("network disabled")
    socket.socket = boom
    try:
        U.plan_cost(U.plan_hourly(U.KESTREL_PROFILE, 14.0, F, SPARES), U.KESTREL_PROFILE, PRICE, 276.0); U.concurrency(U.M70, U.H200, 1, "fp8"); ran = True
    except Exception:
        ran = False
    finally:
        socket.socket = real
    check("U8", not (imported & banned) and ran, "module imports no network or process library; the calculator runs with sockets disabled", imports=sorted(imported))


def run_all():
    t0 = time.time(); RESULTS.clear()
    u1(); knee, knee_tok, mean_out = u2(); u3(); u4(knee); c, cs, ch = u5(knee, knee_tok, mean_out); u6(c, cs, ch); u7(knee); u8()
    return {"appendix": "U", "seed": U.SEED, "declared": 8, "passed": sorted(k for k, v in RESULTS.items() if v["passed"]),
            "failed": sorted(k for k, v in RESULTS.items() if not v["passed"]), "results": RESULTS,
            "generated": datetime.now(timezone(timedelta(hours=5, minutes=30))).strftime("%Y-%m-%d %H:%M:%S IST"), "cpu_s": round(time.time() - t0, 2)}


def main():
    rep = run_all(); OUT.mkdir(exist_ok=True)
    (OUT / "report.json").write_text(json.dumps(rep, indent=1, default=str))
    for k, v in rep["results"].items(): print(k, "PASS" if v["passed"] else "FAIL", "-", v["detail"])
    print("passed", len(rep["passed"]), "failed", rep["failed"], "cpu_s", rep["cpu_s"])
    return 0 if not rep["failed"] else 1


if __name__ == "__main__":
    sys.exit(main())
