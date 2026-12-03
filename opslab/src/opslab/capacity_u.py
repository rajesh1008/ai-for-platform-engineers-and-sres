"""Appendix U: a GPU capacity and inference economics calculator (CPU only; no GPU, no model call, no network, no price feed).

It wraps the Chapter 25 calculator and simulator (`inference25`, unchanged) and adds the planning arithmetic a capacity plan needs:
concurrency at a context length, the planning knee, replicas with a planning fraction and spares, a day's profile, cost per million
output tokens and per request, energy at the datasheet maximum, break-even against a hosted per-token price, and cold-start headroom.

Evidence labels: memory, roofline, replicas, cost, energy, break-even and headroom are CALCULATED (exact for their inputs). The knee is
SIMULATED (Chapter 25's teaching engine). GPU figures are DATASHEET numbers. Every price, every demand profile and the ramp are
HYPOTHETICAL. Declared checks: 04-code/appU/DECLARED.md.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from . import inference25 as I

GiB = I.GiB
SEED = 2026

# ------------------------------------------------------------------------------------------------ hardware (datasheet figures)
# Chapter 25's convention (80 GB treated as 80 GiB) is kept in H100_CH25 so that Chapter 25 reproduces exactly (check U1).
# For comparisons between GPUs every part uses the datasheet's decimal gigabytes (check U3).
H100_CH25 = I.H100_SXM
H100 = I.GPU("H100 SXM", 80e9, 3.35e12, 1979e12 / 2)          # 80 GB HBM3, 3.35 TB/s, 1,979 TFLOPS BF16 with sparsity
H200 = I.GPU("H200 SXM", 141e9, 4.8e12, 1979e12 / 2)          # 141 GB HBM3e, 4.8 TB/s, 1,979 TFLOPS BF16 with sparsity
L40S = I.GPU("L40S", 48e9, 864e9, 362.05e12)                  # 48 GB GDDR6, 864 GB/s, 362.05 TFLOPS BF16 dense
MAX_WATTS = {"H100 SXM": 700.0, "H100 SXM 80GB": 700.0, "H200 SXM": 700.0, "L40S": 350.0}   # datasheet maximum, not a measurement

M8, M70, M405 = I.LLAMA3_8B, I.LLAMA3_70B, I.LLAMA3_405B

# Table 25.1's rows: (model, weight dtype, kv dtype, tp)
TABLE_25_1 = [(M8, "bf16", "bf16", 1), (M8, "bf16", "fp8", 1), (M70, "bf16", "bf16", 2), (M70, "fp8", "bf16", 2),
              (M70, "bf16", "bf16", 4), (M70, "fp8", "bf16", 4), (M70, "bf16", "bf16", 8), (M405, "fp8", "bf16", 8),
              (M405, "bf16", "bf16", 8)]


# ------------------------------------------------------------------------------------------------ stage 1: memory and concurrency
def concurrency(m: I.Model, gpu: I.GPU, tp: int, weight_dtype="bf16", kv_dtype="bf16", ctx=8192, **kw) -> int:
    """Sequences of `ctx` tokens whose KV cache fits in one replica at once (worst case: every sequence at full length)."""
    b = I.hbm_budget(m, gpu, tp, weight_dtype, kv_dtype, **kw)
    return b.kv_tokens_per_replica // ctx if b.feasible else 0


# ------------------------------------------------------------------------------------------------ stage 2: the knee
DUR, HORIZON, T0 = 300.0, 420.0, 30.0                        # Chapter 25's windows


def simulate_rate(rate: float, seed: int = SEED, cfg: I.EngineConfig | None = None) -> dict:
    """One Chapter 25 run at a constant rate (SIMULATED)."""
    cfg = cfg or I.EngineConfig()
    rq = I.make_workload(lambda t: rate, DUR, seed=seed)
    return I.summarise(I.simulate(rq, cfg, HORIZON), T0, DUR)


def knee_search(grid, seed: int = SEED, attainment: float = 0.99) -> tuple[float | None, dict]:
    """The planning knee: the highest grid rate at which it and every lower grid rate meet `attainment` (SIMULATED)."""
    runs, knee = {}, None
    for r in sorted(grid):
        runs[r] = simulate_rate(r, seed)
        if runs[r]["slo_attainment"] >= attainment:
            knee = r
        else:
            break
    return knee, runs


# ------------------------------------------------------------------------------------------------ stage 3: replicas
def replicas(peak: float, knee: float, f: float, spares: int = 0) -> int:
    """Replicas so that, with every replica up, none runs above f x knee at the peak; plus `spares` for failure domains."""
    if knee <= 0 or not 0 < f <= 1: raise ValueError("knee > 0 and 0 < f <= 1")
    return max(1, math.ceil(peak / (knee * f) - 1e-12)) + spares


def interruptions_per_replica_day(per_gpu_day: float, tp: int) -> float:
    """A GPU fault takes out the whole tensor-parallel group: the replica is the failure domain."""
    return per_gpu_day * tp


# Chapter 25's Llama 3 training snapshot (Meta, 2024): 148 faulty-GPU and 72 HBM3 interruptions in 54 days on about 16K GPUs.
LLAMA3_GPU_FAULTS, LLAMA3_DAYS, LLAMA3_GPUS = 148 + 72, 54, 16_384
PER_GPU_DAY = LLAMA3_GPU_FAULTS / (LLAMA3_DAYS * LLAMA3_GPUS)   # an assumption carried from training to inference


# ------------------------------------------------------------------------------------------------ stage 4: a day's plan
KESTREL_PROFILE = [4, 3, 3, 3, 3, 4, 6, 10, 18, 26, 30, 30, 28, 27, 28, 29, 27, 22, 16, 12, 9, 7, 6, 5]   # HYPOTHETICAL req/s by hour


@dataclass
class Plan:
    name: str
    replicas_by_hour: list
    gpus_per_replica: int
    knee: float

    @property
    def replica_hours(self) -> int: return sum(self.replicas_by_hour)

    @property
    def gpu_hours(self) -> int: return self.replica_hours * self.gpus_per_replica

    def average_load(self, profile) -> float:
        """Served requests as a share of what the provisioned replicas could serve at the knee."""
        return sum(profile) / (self.replica_hours * self.knee)


def plan_static(profile, knee, f, spares=1, tp=1) -> Plan:
    n = replicas(max(profile), knee, f, spares)
    return Plan("static", [n] * len(profile), tp, knee)


def plan_hourly(profile, knee, f, spares=1, tp=1, floor=2) -> Plan:
    """Each hour sized for the larger of that hour and the next (a replica takes minutes to start), never below `floor`."""
    h = len(profile)
    return Plan("hourly", [max(floor, replicas(max(profile[i], profile[(i + 1) % h]), knee, f, spares)) for i in range(h)], tp, knee)


def ideal_replica_hours(profile, knee, f) -> int:
    return sum(math.ceil(r / (knee * f) - 1e-12) for r in profile)


# ------------------------------------------------------------------------------------------------ stage 5: money, energy, break-even
def cost_per_m_tokens(price_gpu_hour: float, gpus: int, tokens_per_s: float, load: float = 1.0, overhead: float = 1.0) -> float:
    """Chapter 25's identity: price x GPUs / (tokens per second x 3600 / 1e6), divided by the average load, times the overhead."""
    return price_gpu_hour * gpus * overhead / (tokens_per_s * 3600 / 1e6) / load


def plan_cost(plan: Plan, profile, price_gpu_hour: float, mean_out_tokens: float, overhead: float = 1.0) -> dict:
    tokens = sum(profile) * 3600 * mean_out_tokens
    dollars = plan.gpu_hours * price_gpu_hour * overhead
    return dict(gpu_hours=plan.gpu_hours, dollars_per_day=dollars, out_tokens_per_day=tokens, requests_per_day=sum(profile) * 3600,
                cost_per_m_out_tokens=dollars / tokens * 1e6, cost_per_k_requests=dollars / (sum(profile) * 3600) * 1e3,
                average_load=plan.average_load(profile))


def energy_kwh_per_m_tokens(watts: float, gpus: int, tokens_per_s: float) -> float:
    """At the datasheet maximum power: an upper bound on the GPUs' own energy, excluding host, network and cooling."""
    return watts * gpus / tokens_per_s / 3.6e6 * 1e6


def break_even_load(cost_at_knee: float, hosted_price: float, overhead: float = 1.0) -> float:
    """Average load at which self-hosting costs the same per million output tokens as the hosted price."""
    return cost_at_knee * overhead / hosted_price


def price_ratio_for_parity(tok_s_other: float, tok_s_ref: float) -> float:
    """The other GPU matches the reference's cost per token when its hourly price is at most this fraction of the reference's."""
    return tok_s_other / tok_s_ref


# ------------------------------------------------------------------------------------------------ stage 6: cold-start headroom
def f_max(ramp_per_min: float, detect_s: float, start_s: float, n: int, knee: float) -> float:
    """Largest planning fraction at which a linear ramp is absorbed until a new replica is ready."""
    return 1 - ramp_per_min * (detect_s + start_s) / 60 / (n * knee)


def fluid_peak_ratio(f: float, ramp_per_min: float, detect_s: float, start_s: float, n: int, knee: float) -> float:
    """Second by second from the ramp's start until the new replica is ready: the highest demand / (n x knee)."""
    worst = 0.0
    for t in range(int(detect_s + start_s) + 1):
        demand = f * n * knee + ramp_per_min / 60 * t
        worst = max(worst, demand / (n * knee))
    return worst


def load_seconds(weight_bytes: float, read_bytes_per_s: float) -> float:
    return I.load_seconds(weight_bytes, read_bytes_per_s)
