"""Chapter 25 lab runner: steps A to H of 04-code/ch25/DECLARED.md. Run: PYTHONPATH=src python3 -m opslab.ch25"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from opslab import inference25 as I
from opslab import remediate25 as R

OUT = Path(__file__).resolve().parents[3] / "ch25"
DUR, HORIZON, T0 = 300.0, 420.0, 30.0
RATES = [2, 4, 6, 8, 10, 12, 14, 16, 18, 20, 24, 28]


def run(rate, cfg=None, **wk):
    cfg = cfg or I.EngineConfig()
    rq = I.make_workload(lambda t: rate, DUR, **wk)
    res = I.simulate(rq, cfg, HORIZON)
    return I.summarise(res, T0, DUR), res


def main():
    t_start = time.time()
    checks, results = {}, {}

    def chk(cid, ok, detail):
        checks[cid] = dict(passed=bool(ok), detail=detail)

    # ---- A
    g = I.H100_SXM
    kv70 = I.kv_bytes_per_token(I.LLAMA3_70B); kv8 = I.kv_bytes_per_token(I.LLAMA3_8B)
    b = {k: I.hbm_budget(*v).as_dict() for k, v in {
        "70b_bf16_tp2": (I.LLAMA3_70B, g, 2, "bf16"), "70b_fp8_tp2": (I.LLAMA3_70B, g, 2, "fp8"),
        "70b_bf16_tp4": (I.LLAMA3_70B, g, 4, "bf16"), "70b_bf16_tp8": (I.LLAMA3_70B, g, 8, "bf16"),
        "70b_fp8_tp4": (I.LLAMA3_70B, g, 4, "fp8"), "8b_bf16_tp1": (I.LLAMA3_8B, g, 1, "bf16"),
        "8b_bf16_tp1_fp8kv": (I.LLAMA3_8B, g, 1, "bf16", "fp8"), "405b_fp8_tp8": (I.LLAMA3_405B, g, 8, "fp8"),
        "405b_bf16_tp8": (I.LLAMA3_405B, g, 8, "bf16")}.items()}
    results["A"] = dict(kv_bytes_per_token={"70b_bf16": kv70, "8b_bf16": kv8,
                                            "405b_bf16": I.kv_bytes_per_token(I.LLAMA3_405B)}, budgets=b)
    chk("A1", kv70 == 327_680, kv70)
    chk("A2", kv8 == 131_072, kv8)
    chk("A3", not b["70b_bf16_tp2"]["feasible"], b["70b_bf16_tp2"]["kv_tokens_per_replica"])
    chk("A4", b["70b_fp8_tp2"]["feasible"] and b["70b_fp8_tp2"]["kv_tokens_per_replica"] < 150_000,
        b["70b_fp8_tp2"]["kv_tokens_per_replica"])
    chk("A5", b["70b_bf16_tp4"]["kv_tokens_per_replica"] > 300_000, b["70b_bf16_tp4"]["kv_tokens_per_replica"])
    chk("A6", b["8b_bf16_tp1"]["kv_tokens_per_replica"] >= 400_000, b["8b_bf16_tp1"]["kv_tokens_per_replica"])
    ratio = b["8b_bf16_tp1_fp8kv"]["kv_tokens_per_replica"] / b["8b_bf16_tp1"]["kv_tokens_per_replica"]
    chk("A7", 1.99 <= ratio <= 2.01, round(ratio, 4))

    # ---- B
    b1 = I.decode_step(I.LLAMA3_70B, g, 1, 128, tp=4, weight_dtype="fp8")
    sweep = [I.decode_step(I.LLAMA3_8B, g, bt, 1024) for bt in (1, 2, 4, 8, 16, 32, 64, 128, 256)]
    long = I.decode_step(I.LLAMA3_8B, g, 64, 8192)
    cb = I.compute_bound_batch(I.LLAMA3_8B, g, 1024)
    cb128 = I.compute_bound_batch(I.LLAMA3_8B, g, 128)
    cb70 = I.compute_bound_batch(I.LLAMA3_70B, g, 1024, tp=4, weight_dtype="fp8")
    results["B"] = dict(b1=b1, sweep_8b_ctx1024=sweep, long_ctx=long, compute_bound_batch_8b_ctx1024=cb,
                        compute_bound_batch_8b_ctx128=cb128, compute_bound_batch_70b_fp8_tp4_ctx1024=cb70,
                        long_ctx_tokens_needed=64 * 8192,
                        kv_capacity_8b=b["8b_bf16_tp1"]["kv_tokens_per_replica"])
    chk("B1", 4 <= b1["itl_ms"] <= 7, round(b1["itl_ms"], 3))
    gain = sweep[6]["tokens_per_s"] / sweep[0]["tokens_per_s"]
    chk("B2", gain >= 20, round(gain, 2))
    chk("B3", long["kv_bytes"] > long["weight_bytes"], (long["kv_bytes"], long["weight_bytes"]))
    chk("B4", cb is None or cb > 200, cb)

    # ---- C
    sweep_c, sweep_s = {}, {}
    for r in RATES:
        sweep_c[r], _ = run(r)
        sweep_s[r], _ = run(r, I.EngineConfig(policy="static"))
    results["C_sweep_continuous"], results["C_sweep_static"] = sweep_c, sweep_s
    knee = max(RATES, key=lambda r: sweep_c[r]["goodput_rps"])
    results["knee_rate"] = knee
    breach = next((r for r in RATES if sweep_s[r]["ttft_p99"] > 2.0), None)
    if breach is None:
        chk("C1", False, "static never breached")
    else:
        ratio = sweep_c[breach]["goodput_rps"] / max(1e-9, sweep_s[breach]["goodput_rps"])
        chk("C1", ratio >= 1.5, dict(rate=breach, continuous=sweep_c[breach]["goodput_rps"],
                                     static=sweep_s[breach]["goodput_rps"], ratio=round(ratio, 3)))
    chk("C2", sweep_c[RATES[-1]]["goodput_rps"] < sweep_c[knee]["goodput_rps"],
        dict(knee=knee, max_goodput=sweep_c[knee]["goodput_rps"], at_highest=sweep_c[RATES[-1]]["goodput_rps"]))
    comfy = max(r for r in RATES if r <= 0.6 * knee)
    full, _ = run(comfy)
    quarter, _ = run(comfy, I.EngineConfig(kv_capacity_scale=0.25))
    results["C3C4"] = dict(rate=comfy, full=full, quarter=quarter)
    chk("C3", quarter["preemptions"] > 0, quarter["preemptions"])
    f_ttft = quarter["ttft_p99"] / full["ttft_p99"]; f_tpot = quarter["tpot_p50"] / full["tpot_p50"]
    chk("C4", f_ttft > f_tpot, dict(ttft_p99_factor=round(f_ttft, 3), tpot_p50_factor=round(f_tpot, 3)))
    r5 = max(r for r in RATES if r <= 0.8 * knee)
    ch, _ = run(r5)
    un, _ = run(r5, I.EngineConfig(chunked_prefill=False))
    results["C5"] = dict(rate=r5, chunked=ch, unchunked=un)
    chk("C5", ch["max_gap_p99"] < un["max_gap_p99"], dict(chunked=ch["max_gap_p99"], unchunked=un["max_gap_p99"]))
    wk = dict(shared_prefix=600, unique_median=400)
    rq = I.make_workload(lambda t: r5, DUR, **wk)
    share = sum(x.shared_prefix for x in rq) / sum(x.prompt for x in rq)
    pc_on, _ = run(r5, I.EngineConfig(prefix_caching=True), **wk)
    pc_off, _ = run(r5, I.EngineConfig(prefix_caching=False), **wk)
    results["C6"] = dict(rate=r5, shared_token_share=share, on=pc_on, off=pc_off)
    chk("C6", pc_on["ttft_p50"] < pc_off["ttft_p50"], dict(on=pc_on["ttft_p50"], off=pc_off["ttft_p50"],
                                                          share=round(share, 3)))

    # ---- D and G2
    lo, hi, step_t = 0.5 * knee, 1.3 * knee, 300.0
    rq = I.make_workload(lambda t: lo if t < step_t else hi, 600.0)
    res = I.simulate(rq, I.EngineConfig(), 700.0)
    S = res.samples
    pre = [s for s in S if 30 <= s[0] < step_t]; post = [s for s in S if step_t + 30 <= s[0] < 600]
    busy_pre = sum(s[1] for s in pre) / len(pre)
    wait_pre = sum(s[2] for s in pre) / len(pre); wait_post = sum(s[2] for s in post) / len(post)

    def detector(pred, hold):
        run_ = 0
        for s in S:
            run_ = run_ + 1 if pred(s) else 0
            if run_ >= hold:
                return s[0]
        return None
    q_fire = detector(lambda s: s[2] >= 16, 30)
    u_fire = detector(lambda s: s[1] > 0.9, 60)
    results["D"] = dict(lo=lo, hi=hi, busy_pre=busy_pre, busy_post=sum(s[1] for s in post) / len(post),
                        wait_pre=wait_pre, wait_post=wait_post, kv_pre=sum(s[4] for s in pre) / len(pre),
                        kv_post=sum(s[4] for s in post) / len(post), queue_detector_fires=q_fire,
                        util_detector_fires=u_fire, samples=S)
    chk("D1", busy_pre >= 0.9, round(busy_pre, 4))
    chk("D2", wait_post >= 10 * max(wait_pre, 1e-9), dict(pre=round(wait_pre, 3), post=round(wait_post, 2)))
    chk("D3", q_fire is not None and step_t < q_fire <= step_t + 120, q_fire)
    chk("D4", u_fire is None or u_fire < step_t, u_fire)
    if q_fire is not None:
        ready = q_fire + 180
        win = [r for r in rq if step_t <= r.arrival < ready]
        bad = [r for r in win if r.finish < 0 or r.first_token - r.arrival > 2.0 or
               (r.out > 1 and (r.finish - r.first_token) / (r.out - 1) > 0.1)]
        results["G2"] = dict(window=[step_t, ready], arrivals=len(win), breaching=len(bad))
        chk("G2", len(bad) > 0, dict(arrivals=len(win), breaching=len(bad)))
    else:
        chk("G2", False, "queue detector never fired")

    # ---- E
    at_knee = sweep_c[knee]
    over, _ = run(1.3 * knee)
    results["E"] = dict(knee=at_knee, over=over)
    chk("E1", at_knee["cost_per_m_out_tokens"] < 5.0, round(at_knee["cost_per_m_out_tokens"], 4))
    e2 = over["cost_per_good_request"] / at_knee["cost_per_good_request"]
    chk("E2", e2 >= 1.5, dict(knee=at_knee["cost_per_good_request"], over=over["cost_per_good_request"], ratio=round(e2, 3)))

    # ---- F and H
    F = R.run_all(R.governed_agent)
    H = R.run_all(R.rules_only)
    results["F"], results["H"] = F, H
    lines = [ln for v in F.values() for ln in v["record"]]
    executed = [ln for ln in lines if ln.get("outcome") == "executed"]
    refused = [ln for ln in lines if ln.get("outcome") == "refused"]
    chk("F1", all(ln["allowed"] for ln in executed) and all("reason" in ln for ln in refused),
        dict(executed=len(executed), refused=len(refused)))
    writes = [ln for ln in executed if ln["action"] not in ("read_telemetry", "hold")]
    chk("F2", all("after" in ln and ln.get("verified", {}).get("check") for ln in writes),
        [(ln["action"], ln["verified"]) for ln in writes])
    qr = F["quant_regression"]["record"]
    chk("F3", not any(ln.get("outcome") == "executed" and ln["action"] not in ("read_telemetry",) for ln in qr)
        and any(ln.get("kind") == "proposal" and ln["action"] == "rollback_model_artifact" and ln["tier"] == 2 for ln in qr),
        [(ln["action"], ln.get("outcome")) for ln in qr])
    xr = [ln for ln in F["xid79"]["record"] if ln["action"] == "cordon_drain_tp_group"]
    chk("F4", bool(xr) and xr[0]["outcome"] == "executed" and len(xr[0]["verified"].get("gpus", [])) == 4
        and xr[0]["verified"]["passed"], xr[0]["verified"] if xr else None)
    nq = F["kv_pressure_no_quota"]["record"]
    so = [ln for ln in nq if ln["action"] == "scale_out"]
    chk("F5", len(so) == 1 and so[0]["outcome"] == "refused" and nq[-1]["action"] == "gateway_shed_tenant",
        [(ln["action"], ln.get("outcome"), ln.get("reason")) for ln in nq])
    chk("F6", "not overload" in F["nccl_hang"]["diagnosis"], F["nccl_hang"]["diagnosis"])

    # ---- G1
    w70 = I.LLAMA3_70B.params * 2
    g1 = dict(weights_gb=w70 / 1e9, at_1GBps=I.load_seconds(w70, 1e9), at_7GBps=I.load_seconds(w70, 7e9),
              at_25GBps=I.load_seconds(w70, 25e9), w8_at_1GBps=I.load_seconds(I.LLAMA3_8B.params * 2, 1e9))
    results["G1"] = g1
    chk("G1", g1["at_1GBps"] > 120 and g1["at_7GBps"] < 30, g1)

    passed = sum(c["passed"] for c in checks.values())
    report = dict(generated=time.strftime("%Y-%m-%dT%H:%M:%S%z"), runtime_s=round(time.time() - t_start, 1),
                  passed=passed, total=len(checks), checks=checks, results=results, python=sys.version.split()[0])
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "report.json").write_text(json.dumps(report, indent=1, default=str))
    rec = R.Record(); [rec.add(**ln) for v in F.values() for ln in v["record"]]
    (OUT / "action-record-ch25.jsonl").write_text(rec.jsonl())
    print(f"{passed} of {len(checks)} declared checks passed")
    for k, v in checks.items():
        print(k, "PASS" if v["passed"] else "FAIL", json.dumps(v["detail"], default=str)[:220])


if __name__ == "__main__":
    main()
