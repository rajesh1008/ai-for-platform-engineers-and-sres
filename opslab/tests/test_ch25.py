"""Chapter 25 tests: inference arithmetic, simulator invariants, Bounds and the Action Record. CPU only, fast."""
import copy

from opslab import inference25 as I
from opslab import remediate25 as R


def test_kv_bytes_per_token_published_shapes():
    assert I.kv_bytes_per_token(I.LLAMA3_70B) == 327_680
    assert I.kv_bytes_per_token(I.LLAMA3_8B) == 131_072
    assert I.kv_bytes_per_token(I.LLAMA3_8B, "fp8") == 65_536


def test_kv_heads_replicate_when_tp_exceeds_kv_heads():
    # 8 KV heads over TP=16: each rank still holds one head per layer
    assert I.kv_bytes_per_token_per_gpu(I.LLAMA3_70B, 16) == 2 * 80 * 1 * 128 * 2


def test_405b_bf16_does_not_fit_on_eight_80gb_gpus():
    assert not I.hbm_budget(I.LLAMA3_405B, I.H100_SXM, 8, "bf16").feasible
    assert I.hbm_budget(I.LLAMA3_405B, I.H100_SXM, 8, "fp8").feasible


def test_decode_is_memory_bound_at_batch_one():
    d = I.decode_step(I.LLAMA3_8B, I.H100_SXM, 1, 1024)
    assert d["bound"] == "memory" and 4.5 < d["itl_ms"] < 5.5


def test_8b_never_compute_bound_at_1k_context():
    assert I.compute_bound_batch(I.LLAMA3_8B, I.H100_SXM, 1024) is None


def _small(rate=6, **cfg):
    rq = I.make_workload(lambda t: rate, 40.0)
    res = I.simulate(rq, I.EngineConfig(**cfg), 120.0)
    return rq, res


def test_every_request_completes_and_tokens_are_accounted():
    rq, res = _small()
    assert all(r.finish >= r.first_token >= r.arrival for r in rq)
    assert res.output_tokens >= sum(r.out for r in rq)      # recompute after preemption may re-emit nothing extra here


def test_kv_blocks_conserved_after_drain():
    eng_cfg = I.EngineConfig(kv_capacity_scale=0.05)
    rq = I.make_workload(lambda t: 6, 30.0)
    res = I.simulate(rq, eng_cfg, 400.0)
    assert all(r.blocks == 0 for r in rq if r.finish >= 0)


def test_static_batching_holds_slots_until_longest_finishes():
    rq, res = _small(rate=2, policy="static")
    s = I.summarise(res, 0, 40)
    rq2, res2 = _small(rate=2)
    s2 = I.summarise(res2, 0, 40)
    assert s["ttft_p99"] > s2["ttft_p99"]


def test_bound_refuses_scale_out_beyond_reservation():
    p = R.base_pool(reservation_gpus=4)
    plat = R.Platform(p, R.Record())
    e = plat.execute("agent", "scale_out", replicas=1)
    assert e["outcome"] == "refused" and "reservation" in e["reason"]
    assert plat.record.lines[-1]["outcome"] == "refused"


def test_bound_limits_scale_out_rate():
    plat = R.Platform(R.base_pool(reservation_gpus=64), R.Record())
    assert plat.execute("a", "scale_out", replicas=2)["outcome"] == "executed"
    assert plat.execute("a", "scale_out", replicas=1)["outcome"] == "refused"


def test_never_list_refused_even_as_proposal():
    plat = R.Platform(R.base_pool(), R.Record())
    assert plat.execute("a", "gpu_reset", "n1")["reason"] == "never-list"
    assert plat.propose("a", "change_quantisation", "chat-8b")["outcome"] == "refused"


def test_tier_two_and_three_cannot_execute():
    plat = R.Platform(R.base_pool(), R.Record())
    assert plat.execute("a", "rollback_model_artifact", "chat-8b")["outcome"] == "refused"
    assert plat.execute("a", "gateway_shed_tenant", "t")["outcome"] == "refused"


def test_restart_does_not_fix_fallen_off_gpu_and_verification_says_so():
    p = R.scenarios()["xid79"]
    plat = R.Platform(copy.deepcopy(p), R.Record())
    e = plat.execute("rules", "restart_replica", "reason-70b-r1")
    assert e["outcome"] == "executed" and e["verified"]["passed"] is False


def test_drain_takes_whole_tp_group():
    out = R.run_all()
    ln = [x for x in out["xid79"]["record"] if x["action"] == "cordon_drain_tp_group"][0]
    assert len(ln["verified"]["gpus"]) == 4 and ln["verified"]["passed"]


def test_quality_regression_gets_no_runtime_action():
    out = R.run_all()
    rec = out["quant_regression"]["record"]
    assert [x["action"] for x in rec if x.get("outcome") == "executed"] == ["read_telemetry"]
