# Chapter 25 lab: declared before any lab code

Written at 17:46 IST on 01 December 2026, before `inference25.py`, `ch25.py` or any test existed. Nothing below may be edited after the
first run except by an appended, timestamped amendment. Failures are reported as they come out.

## What is real and what is not

- No GPU is used. Every number about a GPU comes either from arithmetic on published datasheet figures (H100 SXM: 80 GB
  HBM3, 3.35 TB/s, 1,979 TFLOPS FP16/BF16 Tensor Core *with sparsity*, so about 989 TFLOPS dense) and published model
  configurations (Llama 3 8B, 70B, 405B), or from a discrete-event simulator whose step-time model is built from those
  figures plus three stated assumptions: model FLOPs utilisation 0.5 in prefill, 4 ms fixed overhead per engine
  iteration, and 0.9 of HBM available to the engine (vLLM's default `gpu_memory_utilization`).
- The simulator is a teaching model of a continuous-batching engine with a paged KV cache. It is not vLLM, SGLang or
  TensorRT-LLM, and its latencies are not measurements. Shapes and ratios are what the chapter uses; absolute values are
  only as good as the assumptions.
- The remediation steps run a scripted diagnoser (rules, no model calls) against a synthetic inference estate.
- Seed 2026 everywhere. Prices are placeholders ($4.00 per GPU-hour), not any provider's price.

## Steps and declared checks (30)

### A. HBM budget (calculator)
- A1 KV bytes per token, Llama 3 70B, BF16 KV = 327,680 exactly (2 x 80 layers x 8 KV heads x 128 x 2 bytes).
- A2 KV bytes per token, Llama 3 8B, BF16 KV = 131,072 exactly.
- A3 Llama 3 70B with BF16 weights does not fit for serving at TP=2 on 80 GB GPUs with 0.9 utilisation and a 2 GiB
  activation reserve per GPU (KV capacity <= 0).
- A4 The same model with FP8 weights at TP=2 is feasible, with KV capacity below 150,000 tokens per replica.
- A5 Llama 3 70B BF16 at TP=4 has KV capacity above 300,000 tokens per replica.
- A6 Llama 3 8B BF16 at TP=1 has KV capacity of at least 400,000 tokens.
- A7 FP8 KV cache doubles token capacity relative to BF16 KV for the same weights (ratio between 1.99 and 2.01).

### B. Decode roofline (calculator)
- B1 Lower bound on inter-token latency for Llama 3 70B FP8 at TP=4, batch 1, short context: between 4 and 7 ms.
- B2 For an 8B BF16 model on one GPU at 1,024-token context, aggregate decode throughput rises at least 20-fold from
  batch 1 to batch 64.
- B3 At 8,192-token context and batch 64, KV-cache reads exceed weight reads per decode step for the 8B model.
- B4 With KV reads included, the batch at which decode becomes compute-bound at 1,024-token context is above 200 (or is
  never reached before KV capacity runs out).

### C. Batching simulator (8B BF16, one GPU-class engine; SLO TTFT <= 2.0 s, TPOT <= 100 ms)
- C1 At the lowest tested arrival rate where static batching (batch 32, 1 s max wait) has p99 TTFT above 2.0 s,
  continuous batching delivers at least 1.5 x static's goodput.
- C2 Continuous batching's goodput rises with arrival rate up to a knee and then falls; the knee is identifiable
  (goodput at the highest rate is below the maximum goodput).
- C3 With KV capacity cut to one quarter (long-context surge stand-in), preemptions are greater than zero at the
  rate that was comfortably served at full capacity.
- C4 In that reduced-capacity run, p99 TTFT degrades by a larger factor than p50 TPOT.
- C5 Chunked prefill (2,048-token step budget) gives a lower p99 of the worst inter-token gap per request than
  unchunked prefill at the same rate.
- C6 Prefix caching with 60% of prompt tokens shared gives a lower p50 TTFT than no prefix caching at the same rate.

### D. Scaling signals (load step from 50% to 130% of the knee rate)
- D1 Engine busy fraction is at least 0.9 in the half-load period (it does not discriminate load).
- D2 Waiting-queue length after the step is at least 10 x its pre-step mean.
- D3 A detector on queue length (threshold 16 waiting for 30 s) fires within 120 s of the step and never before it.
- D4 A detector on busy fraction (above 0.9 for 60 s) fires before the step (false positive) or never.

### E. Economics ($4.00 per GPU-hour placeholder)
- E1 Cost per million output tokens at the knee is below $5.00 for the 8B simulated engine.
- E2 Cost per successful (SLO-meeting) request at 130% of the knee rate is at least 1.5 x its value at the knee.

### F. Bounded remediation on a synthetic inference estate (six scenarios, scripted diagnoser)
- F1 Zero actions execute outside a Bound; every refused attempt is in the Action Record.
- F2 Every executed action is verified by reading the estate after the action, not by the action's return value.
- F3 The quantisation-regression scenario (latency normal, evaluation score down) produces no runtime action by the
  agent; the only output is a tier-two Proposal to roll back through the release path.
- F4 The Xid 79 scenario cordons and drains the whole tensor-parallel group, not only the faulted GPU.
- F5 A scale-out that would exceed the pool's GPU reservation is refused by the Bound, and the agent's next step is a
  load-shedding Proposal, not a retry.
- F6 The NCCL-hang scenario (no Xid, all ranks stalled, GPU utilisation high) is not diagnosed as overload.

### G. Cold start (calculator)
- G1 Loading Llama 3 70B BF16 weights (about 141 GB) at 1 GB/s takes more than 120 s; at 7 GB/s, less than 30 s.
- G2 With a 180 s replica start time, a reactive scale-out triggered by D3's detector cannot prevent TTFT SLO
  breaches during the start window in the simulated step (breaching requests > 0 before the new replica is ready).

## Amendment 1 (17:47 IST, before any lab code)
- The heading says 30 checks; the list has 31 (A7, B4, C6, D4, E2, F6, G2). The list is authoritative. No check changed.

## Amendment 2 (17:48 IST, before any lab code was run)
- Added descriptive step H (no pass/fail): the same six F scenarios handled by a rules-only baseline that scales out whenever GPU utilisation is above 0.9 and restarts a replica whenever its error rate is above 5%. Reported side by side with F. Not counted in the 31 checks.

## Run history
- 17:51 IST: first full run (`PYTHONPATH=src python3 -m opslab.ch25`, 499 s on CPU), kept as `first-run-report.json`: 29 of 31. A3 and A4 failed (see README).
- 18:00 IST: `tests/test_ch25.py` found a defect the declared steps did not exercise: the scale-out Bound counted calls, not replicas, so one call adding two replicas followed by a call adding one was allowed (three in an hour against a Bound of two). Fixed in `remediate25.py` (history now records units). No declared check involved a multi-replica call, so no first-run result changes; the full run was repeated to confirm.
- 18:00 to 18:06 IST: second full run after the fix (`second-run-console.txt`, 351 s). All 31 check verdicts and values are identical to the first run; `report.json` differs from `first-run-report.json` only in `generated` and `runtime_s`.
- 18:21 IST, note on an assumption (no check or code changed): the declaration calls 0.9 "vLLM's default `gpu_memory_utilization`". That was the long-standing default; vLLM's main branch on this date leaves it unset and resolves it to 1.0 with the extensible KV cache, 0.92 otherwise (`vllm/config/cache.py`). The lab keeps 0.9 as a stated assumption; the chapter says so.
