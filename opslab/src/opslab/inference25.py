"""Chapter 25: inference capacity arithmetic and a continuous-batching simulator (CPU only, no GPU, no model calls).

Everything here is a teaching model. GPU figures are datasheet numbers; model shapes are published configurations.
The simulator's step-time model is  t = overhead + max(bytes_moved / bandwidth, flops / (peak * mfu)).
It is not vLLM, SGLang or TensorRT-LLM, and its latencies are not measurements.
"""
from __future__ import annotations

import heapq
import math
import random
from collections import deque
from dataclasses import dataclass, field

GiB = 2 ** 30
SEED = 2026


# ---------------------------------------------------------------- hardware and model shapes
@dataclass(frozen=True)
class GPU:
    name: str
    hbm_bytes: float          # usable HBM as the driver reports it (80 GiB class)
    bandwidth: float          # bytes/s
    dense_flops: float        # dense BF16/FP16 Tensor Core FLOP/s (datasheet sparse figure / 2)


H100_SXM = GPU("H100 SXM 80GB", 80 * GiB, 3.35e12, 1979e12 / 2)


@dataclass(frozen=True)
class Model:
    name: str
    params: float
    layers: int
    hidden: int
    heads: int
    kv_heads: int

    @property
    def head_dim(self) -> int:
        return self.hidden // self.heads


LLAMA3_8B = Model("Llama 3 8B", 8.03e9, 32, 4096, 32, 8)
LLAMA3_70B = Model("Llama 3 70B", 70.55e9, 80, 8192, 64, 8)
LLAMA3_405B = Model("Llama 3 405B", 405.85e9, 126, 16384, 128, 8)

DTYPE_BYTES = {"bf16": 2.0, "fp16": 2.0, "fp8": 1.0, "int8": 1.0, "int4": 0.5}


def kv_bytes_per_token(m: Model, kv_dtype: str = "bf16") -> float:
    """Keys and values, every layer, every KV head: 2 * L * H_kv * d_head * bytes."""
    return 2 * m.layers * m.kv_heads * m.head_dim * DTYPE_BYTES[kv_dtype]


def kv_bytes_per_token_per_gpu(m: Model, tp: int, kv_dtype: str = "bf16") -> float:
    """KV heads are split across tensor-parallel ranks; if TP exceeds the KV-head count they are replicated."""
    heads_per_gpu = max(1, math.ceil(m.kv_heads / tp))
    return 2 * m.layers * heads_per_gpu * m.head_dim * DTYPE_BYTES[kv_dtype]


@dataclass
class HBMBudget:
    model: str
    tp: int
    weight_dtype: str
    kv_dtype: str
    weights_per_gpu_gib: float
    available_per_gpu_gib: float
    kv_per_gpu_gib: float
    kv_tokens_per_replica: int
    feasible: bool

    def as_dict(self) -> dict:
        return dict(self.__dict__)


def hbm_budget(m: Model, gpu: GPU, tp: int, weight_dtype: str = "bf16", kv_dtype: str = "bf16",
               mem_util: float = 0.9, activation_reserve: float = 2 * GiB) -> HBMBudget:
    weights = m.params * DTYPE_BYTES[weight_dtype] / tp
    avail = gpu.hbm_bytes * mem_util - activation_reserve
    kv = avail - weights
    tokens = int(kv // kv_bytes_per_token_per_gpu(m, tp, kv_dtype)) if kv > 0 else 0
    return HBMBudget(m.name, tp, weight_dtype, kv_dtype, weights / GiB, avail / GiB, kv / GiB, tokens, tokens > 0)


# ---------------------------------------------------------------- decode roofline
def decode_step(m: Model, gpu: GPU, batch: int, ctx: int, tp: int = 1, weight_dtype: str = "bf16",
                kv_dtype: str = "bf16") -> dict:
    """Lower bound on one decode iteration per GPU: weights once, every sequence's KV once."""
    w_bytes = m.params * DTYPE_BYTES[weight_dtype] / tp
    kv_read = batch * ctx * kv_bytes_per_token_per_gpu(m, tp, kv_dtype)
    flops = batch * (2 * m.params + 4 * m.layers * ctx * m.hidden) / tp
    t_mem = (w_bytes + kv_read) / gpu.bandwidth
    t_cmp = flops / gpu.dense_flops
    t = max(t_mem, t_cmp)
    return dict(batch=batch, ctx=ctx, tp=tp, weight_bytes=w_bytes, kv_bytes=kv_read, t_mem_ms=t_mem * 1e3,
                t_cmp_ms=t_cmp * 1e3, itl_ms=t * 1e3, tokens_per_s=batch / t, bound="memory" if t_mem >= t_cmp else "compute")


def compute_bound_batch(m: Model, gpu: GPU, ctx: int, tp: int = 1, weight_dtype: str = "bf16",
                        kv_dtype: str = "bf16", limit: int = 100_000):
    """Smallest batch at which the compute term exceeds the memory term, or None if the KV term grows faster."""
    w = m.params * DTYPE_BYTES[weight_dtype] / tp
    k = ctx * kv_bytes_per_token_per_gpu(m, tp, kv_dtype)
    f = (2 * m.params + 4 * m.layers * ctx * m.hidden) / tp
    slope = f / gpu.dense_flops - k / gpu.bandwidth
    if slope <= 0:
        return None
    b = math.ceil((w / gpu.bandwidth) / slope)
    return b if b <= limit else None


def load_seconds(weight_bytes: float, read_bw: float, warmup_s: float = 0.0) -> float:
    return weight_bytes / read_bw + warmup_s


# ---------------------------------------------------------------- workload
@dataclass
class Request:
    rid: int
    arrival: float
    prompt: int
    out: int
    shared_prefix: int = 0
    tenant: str = "default"
    # runtime
    admitted_at: float = -1.0
    prefill_left: int = 0
    generated: int = 0
    blocks: int = 0
    first_token: float = -1.0
    finish: float = -1.0
    last_token: float = -1.0
    max_gap: float = 0.0
    preemptions: int = 0

    @property
    def ctx(self) -> int:
        return self.prompt + self.generated


def lognormal_int(rng: random.Random, median: float, sigma: float, lo: int, hi: int) -> int:
    return int(min(hi, max(lo, round(rng.lognormvariate(math.log(median), sigma)))))


def make_workload(rate_fn, duration: float, seed: int = SEED, prompt_median=1000, out_median=200,
                  shared_prefix: int = 0, unique_median=None, long_share: float = 0.0, long_median=6000):
    """Poisson arrivals with a time-varying rate (thinning). rate_fn(t) -> requests per second."""
    rng = random.Random(seed)
    peak = max(rate_fn(t) for t in [i * duration / 400 for i in range(401)])
    t, rid, out = 0.0, 0, []
    while True:
        t += rng.expovariate(peak)
        if t > duration:
            break
        if rng.random() > rate_fn(t) / peak:
            continue
        if shared_prefix:
            uniq = lognormal_int(rng, unique_median or 400, 0.8, 16, 6000)
            p = shared_prefix + uniq
        elif long_share and rng.random() < long_share:
            p = lognormal_int(rng, long_median, 0.3, 2048, 16000)
        else:
            p = lognormal_int(rng, prompt_median, 0.9, 32, 8192)
        o = lognormal_int(rng, out_median, 0.8, 8, 2048)
        out.append(Request(rid, t, p, o, shared_prefix=shared_prefix))
        rid += 1
    return out


# ---------------------------------------------------------------- engine
@dataclass
class EngineConfig:
    model: Model = LLAMA3_8B
    gpu: GPU = H100_SXM
    tp: int = 1
    weight_dtype: str = "bf16"
    kv_dtype: str = "bf16"
    mfu: float = 0.5
    overhead_s: float = 0.004
    block_tokens: int = 16
    kv_capacity_scale: float = 1.0      # 0.25 = long-context surge stand-in
    max_num_seqs: int = 256
    policy: str = "continuous"          # or "static"
    chunked_prefill: bool = True
    step_token_budget: int = 2048       # max_num_batched_tokens when chunked
    unchunked_budget: int = 16384
    prefix_caching: bool = False
    static_batch: int = 32
    static_wait_s: float = 1.0
    sample_every: float = 1.0


@dataclass
class SimResult:
    cfg: EngineConfig
    requests: list
    samples: list = field(default_factory=list)   # (t, busy_fraction, waiting, running, kv_usage)
    preemptions: int = 0
    iterations: int = 0
    end_time: float = 0.0
    output_tokens: int = 0


class Engine:
    def __init__(self, cfg: EngineConfig):
        self.cfg = cfg
        b = hbm_budget(cfg.model, cfg.gpu, cfg.tp, cfg.weight_dtype, cfg.kv_dtype)
        self.kv_tokens = int(b.kv_tokens_per_replica * cfg.kv_capacity_scale)
        self.total_blocks = self.kv_tokens // cfg.block_tokens
        self.free_blocks = self.total_blocks
        self.kv_tok_bytes = kv_bytes_per_token_per_gpu(cfg.model, cfg.tp, cfg.kv_dtype)
        self.w_bytes = cfg.model.params * DTYPE_BYTES[cfg.weight_dtype] / cfg.tp
        self.prefix_warm = False
        self.prefix_blocks = 0

    def step_time(self, prefill_tokens: int, decode_seqs: int, kv_tokens_read: int, prefill_ctx_tokens: int = 0) -> float:
        m, g, c = self.cfg.model, self.cfg.gpu, self.cfg
        tokens = prefill_tokens + decode_seqs
        flops = (2 * m.params * tokens + 4 * m.layers * m.hidden * (kv_tokens_read + prefill_ctx_tokens)) / c.tp
        bytes_ = self.w_bytes + kv_tokens_read * self.kv_tok_bytes
        return c.overhead_s + max(bytes_ / g.bandwidth, flops / (g.dense_flops * c.mfu))

    def blocks_for(self, tokens: int) -> int:
        return -(-tokens // self.cfg.block_tokens)


def simulate(reqs, cfg: EngineConfig, horizon: float) -> SimResult:
    eng = Engine(cfg)
    res = SimResult(cfg, reqs)
    arrivals = deque(sorted(reqs, key=lambda r: r.arrival))
    waiting: deque = deque()
    running: list = []
    t = 0.0
    busy_acc, next_sample, last_sample_t = 0.0, cfg.sample_every, 0.0

    def sample(now):
        nonlocal busy_acc, next_sample, last_sample_t
        while now >= next_sample:
            span = next_sample - last_sample_t
            used = 1 - eng.free_blocks / max(1, eng.total_blocks)
            res.samples.append((round(next_sample, 3), min(1.0, busy_acc / span) if span else 0.0, len(waiting),
                                len(running), used))
            busy_acc, last_sample_t = 0.0, next_sample
            next_sample += cfg.sample_every

    def emit(r, now):
        if r.first_token < 0:
            r.first_token = now
        elif r.last_token >= 0:
            r.max_gap = max(r.max_gap, now - r.last_token)
        r.last_token = now
        r.generated += 1
        res.output_tokens += 1

    def release(r):
        eng.free_blocks += r.blocks
        r.blocks = 0

    def preempt(victim):
        release(victim)
        victim.preemptions += 1
        res.preemptions += 1
        victim.prefill_left = victim.ctx          # recompute mode: prompt plus generated so far
        victim.admitted_at = -1.0
        running.remove(victim)
        waiting.appendleft(victim)

    while t < horizon:
        while arrivals and arrivals[0].arrival <= t:
            waiting.append(arrivals.popleft())
        if not running and not waiting:
            if not arrivals:
                break
            nt = arrivals[0].arrival
            sample(nt)
            t = nt
            continue

        if cfg.policy == "static":
            # wait for a full batch or the oldest request's deadline
            if len(waiting) < cfg.static_batch and waiting[0].arrival + cfg.static_wait_s > t and arrivals:
                nt = min(arrivals[0].arrival, waiting[0].arrival + cfg.static_wait_s)
                sample(nt)
                t = nt
                continue
            batch = [waiting.popleft() for _ in range(min(cfg.static_batch, len(waiting)))]
            ptoks = sum(r.prompt for r in batch)
            dt = eng.step_time(ptoks, 0, 0, prefill_ctx_tokens=sum(r.prompt * r.prompt // 2 for r in batch))
            t += dt; busy_acc += dt; res.iterations += 1
            for r in batch:
                r.admitted_at = t; emit(r, t)
            longest = max(r.out for r in batch)
            for _ in range(longest - 1):
                kv = sum(r.ctx for r in batch)             # finished sequences stay padded in the batch
                dt = eng.step_time(0, len(batch), kv)
                t += dt; busy_acc += dt; res.iterations += 1
                for r in batch:
                    if r.generated < r.out:
                        emit(r, t)
                        if r.generated == r.out:
                            r.finish = t
                sample(t)
            for r in batch:
                if r.finish < 0:
                    r.finish = t
            continue

        # ---- continuous batching: admit
        while waiting and len(running) < cfg.max_num_seqs:
            r = waiting[0]
            cached = 0
            if cfg.prefix_caching and r.shared_prefix and eng.prefix_warm and r.generated == 0:
                cached = r.shared_prefix
            need_tokens = (r.ctx - cached) + 1
            need = eng.blocks_for(need_tokens)
            if need > eng.free_blocks:
                break
            waiting.popleft()
            eng.free_blocks -= need
            r.blocks = need
            r.prefill_left = r.ctx - cached
            r.admitted_at = t
            running.append(r)

        if not running:          # nothing fits: head-of-line request larger than free KV
            if arrivals:
                nt = arrivals[0].arrival
                sample(nt); t = nt
                continue
            break

        decoders = [r for r in running if r.prefill_left == 0]
        prefilling = [r for r in running if r.prefill_left > 0]
        plan = []                # (request, prefill tokens this step)
        if cfg.chunked_prefill:
            budget = cfg.step_token_budget - len(decoders)
            for r in prefilling:
                if budget <= 0:
                    break
                n = min(r.prefill_left, budget)
                plan.append((r, n)); budget -= n
            step_decoders = decoders
        else:
            if prefilling:       # prefill-first: decodes pause while any prompt is prefilled
                budget = cfg.unchunked_budget
                for r in prefilling:
                    if r.prefill_left > budget and plan:
                        break
                    n = r.prefill_left
                    plan.append((r, n)); budget -= n
                step_decoders = []
            else:
                step_decoders = decoders
        ptoks = sum(n for _, n in plan)
        kv_read = sum(r.ctx for r in step_decoders)
        pctx = sum(n * (r.ctx - r.prefill_left + n // 2) for r, n in plan)   # each new token attends to its prefix
        dt = eng.step_time(ptoks, len(step_decoders), kv_read, prefill_ctx_tokens=pctx)
        t += dt; busy_acc += dt; res.iterations += 1

        finished = []
        for r, n in plan:
            r.prefill_left -= n
            if r.prefill_left == 0:
                if cfg.prefix_caching and r.shared_prefix and not eng.prefix_warm:
                    eng.prefix_warm = True
                emit(r, t)
                if r.generated >= r.out:
                    finished.append(r)
        for r in step_decoders:
            emit(r, t)
            if r.generated >= r.out:
                finished.append(r)
        for r in finished:
            r.finish = t
            release(r)
            if r in running:
                running.remove(r)
        # grow blocks for sequences that crossed a block boundary; preempt newest on exhaustion
        for r in list(running):
            if r not in running:
                continue
            need = eng.blocks_for(r.ctx + 1) - r.blocks
            while need > 0:
                if eng.free_blocks >= need:
                    eng.free_blocks -= need; r.blocks += need; need = 0
                else:
                    victim = max((x for x in running if x is not r), key=lambda x: x.admitted_at, default=None)
                    if victim is None:
                        preempt(r); need = 0
                    else:
                        preempt(victim)
        sample(t)
    res.end_time = t
    return res


# ---------------------------------------------------------------- metrics
def pct(xs, q):
    if not xs:
        return float("nan")
    xs = sorted(xs)
    k = (len(xs) - 1) * q
    f, c = math.floor(k), math.ceil(k)
    return xs[f] if f == c else xs[f] + (xs[c] - xs[f]) * (k - f)


def summarise(res: SimResult, t0: float, t1: float, slo_ttft=2.0, slo_tpot=0.100, gpu_hour=4.00, gpus=1) -> dict:
    win = [r for r in res.requests if t0 <= r.arrival < t1]
    done = [r for r in win if r.finish >= 0]
    ttft = [r.first_token - r.arrival for r in done]
    tpot = [(r.finish - r.first_token) / (r.out - 1) for r in done if r.out > 1]
    gaps = [r.max_gap for r in done if r.out > 1]
    good = [r for r in done if (r.first_token - r.arrival) <= slo_ttft and
            (r.out <= 1 or (r.finish - r.first_token) / (r.out - 1) <= slo_tpot)]
    span = t1 - t0
    out_tok = sum(r.out for r in done)
    cost = gpu_hour / 3600 * gpus * span
    return dict(n=len(win), completed=len(done), good=len(good), goodput_rps=len(good) / span,
                throughput_rps=len(done) / span, out_tokens_per_s=out_tok / span,
                ttft_p50=pct(ttft, .5), ttft_p99=pct(ttft, .99), tpot_p50=pct(tpot, .5), tpot_p99=pct(tpot, .99),
                max_gap_p99=pct(gaps, .99), slo_attainment=len(good) / max(1, len(win)),
                preemptions=sum(r.preemptions for r in win),
                cost_per_m_out_tokens=cost / max(1, out_tok) * 1e6, cost_per_good_request=cost / max(1, len(good)),
                cost_per_request=cost / max(1, len(done)))
