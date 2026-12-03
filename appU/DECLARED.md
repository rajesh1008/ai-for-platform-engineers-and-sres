# Appendix U lab: declared before any Appendix U code

Written at 15:09 IST on 02 December 2026, before `capacity_u.py`, `appU.py` or any Appendix U test existed. What existed: the
Chapter 25 calculator and simulator (`opslab/inference25.py`, `opslab/ch25.py`, `04-code/ch25/report.json`, all unchanged by this
appendix) and the primary sources read for the appendix (logged in the C046R008 research verification log). Nothing below may be
edited after the first run except by an appended, timestamped amendment. Failures are reported.

## What is real and what is not
- **Nothing touches real infrastructure, no GPU is used, no model is called, no network is used, no price is fetched.** CPU only.
  Python standard library; the Chapter 25 simulator is reused unchanged. Seed 2026.
- **Calculated:** memory budgets, concurrency, decode roofline bounds, replica counts, GPU-hours, cost and energy identities, break-even
  loads, cold-start headroom. These are arithmetic on stated inputs; they are exact for the inputs and say nothing about a real engine.
- **Simulated:** the knee (the highest arrival rate at which the Chapter 25 simulated engine meets its objective). It is a teaching
  model's knee, not a measurement.
- **Datasheet inputs (sourced):** H100 SXM 80 GB, 3.35 TB/s, 1,979 TFLOPS BF16 with sparsity (989.5 dense), up to 700 W; H200 SXM
  141 GB, 4.8 TB/s, 1,979 TFLOPS BF16 with sparsity; L40S 48 GB GDDR6, 864 GB/s, 362.05 TFLOPS BF16 dense (733 with sparsity). Model
  shapes are Chapter 25's published Llama 3 configurations.
- **Hypothetical:** every price (a $4.00 GPU-hour placeholder, as Chapter 25; hosted per-token prices of $0.10, $0.25, $0.50 and $1.00
  per million output tokens), Kestrel's demand profile, the ramp rate and the fully-loaded cost multiplier. None is any provider's price
  or any organisation's traffic.
- **Datasheet convention:** Chapter 25 treated the H100's 80 GB as 80 GiB. The hardware comparison here uses the datasheet's decimal
  gigabytes for every GPU, so that the three are treated alike; U1 keeps Chapter 25's convention in order to reproduce it.

## Declared checks (8)
- U1 Reproduce Chapter 25 (calculated). With the H100 as Chapter 25 models it (80 GiB, 3.35e12 B/s, 989.5e12 FLOP/s dense BF16, 0.9
  memory utilisation, 2 GiB activation reserve), the calculator's KV tokens per replica equal Table 25.1 for every row (450,911;
  901,823; 28,148; 243,450; 486,900; 702,202; 1,404,404; 378,699; and 405B BF16 at TP=8 does not load), the 8,192-token concurrency
  column equals 55, 110, 3, 29, 59, 85, 171, 46, 0; decode ITL lower bounds for Llama 3 8B BF16 at 1,024-token context round to 4.83,
  5.11, 7.36, 9.92 and 15.05 ms at batches 1, 8, 64, 128 and 256; cost per million output tokens at 3,847.107 tokens/s, $4.00 per
  GPU-hour and one GPU rounds to 0.2888; the 70B BF16 weights load in 141.1 s at 1 GB/s.
- U2 The knee (simulated). On Chapter 25's workload and engine (seed 2026, 300 s, first 30 s discarded), the planning knee is the
  highest rate on the grid 14.00, 14.25, ..., 16.00 requests/s at which it and every lower grid rate have SLO attainment >= 0.99.
  Expectation: the knee is in [14.00, 16.00). At the planning rate 0.8 x knee, SLO attainment is >= 0.99 for seeds 2026, 2027 and 2028.
  The decode roofline's tokens/s at batch 256 and 1,024-token context is at least 2 times the simulated knee's output tokens/s (the
  roofline is not a capacity plan).
- U3 Hardware comparison (calculated, decimal datasheet convention). (a) Llama 3 70B FP8 at TP=1 does not load on an H100 (80 GB) and
  loads on an H200 (141 GB) with a positive KV budget. (b) For Llama 3 8B BF16 at TP=1 and batch 1, 1,024-token context, the ratio of
  H100 to H200 ITL lower bounds equals 4.8/3.35 to within 1%. (c) Llama 3 8B BF16 loads on an L40S at TP=1, and its roofline tokens/s
  at batch 64, 1,024-token context, is below 30% of the H100's. The price ratio at which each GPU matches the H100's roofline cost
  per token is reported (no prices are assumed for it).
- U4 Replica sizing (calculated). replicas = ceil(peak / (knee x f)) + spares. Over 5,000 random cases (seed 2026; peak 0.1 to 500,
  knee 0.5 to 50, f 0.5 to 0.95, spares 0 to 3): (a) with every replica up, load per replica at peak <= f x knee; (b) with `spares`
  replicas lost, load per replica <= f x knee; (c) replicas is non-decreasing in peak and non-increasing in knee and in f; (d) replicas
  >= 1 + spares. Also reported: GPU-fault interruptions per replica-day, derived from Chapter 25's Llama 3 training snapshot (148 faulty
  GPU + 72 HBM3 interruptions in 54 days on 16,384 GPUs, an assumption carried from training to inference), scale linearly with the
  tensor-parallel degree.
- U5 Economics (calculated, hypothetical prices). (a) The cost-per-million identity: cost at average load L equals cost at the knee
  divided by L, exactly (ratio 1/0.3 at L = 0.3). (b) Kestrel's declared hypothetical profile (requests/s for hours 0 to 23:
  4, 3, 3, 3, 3, 4, 6, 10, 18, 26, 30, 30, 28, 27, 28, 29, 27, 22, 16, 12, 9, 7, 6, 5) is planned two ways with f = 0.8 and one spare:
  static (peak-sized all day) and hourly (each hour sized for the larger of that hour and the next, never below 2 replicas). Expectation:
  hourly GPU-hours < static GPU-hours, and hourly GPU-hours >= the sum over hours of ceil(rate / (knee x f)). Average load and cost per
  million output tokens are reported for both. (c) Energy at the H100's 700 W maximum (an upper bound, not a measurement): kWh per
  million output tokens = 700 x GPUs / tokens per second / 3.6e6 x 1e6, reported at the knee.
- U6 Break-even against a hosted price (hypothetical). For each hosted price p in {0.10, 0.25, 0.50, 1.00} dollars per million output
  tokens, the break-even average load L* = (cost per million at the knee x overhead multiplier) / p. (a) The self-hosted cost at L*
  equals p to within 1e-9. (b) Over 1,000 random loads in (0, 1], self-hosting is cheaper exactly when L > L*. (c) Prices for which
  L* > the planning fraction 0.8 are reported as "self-hosting cannot win at this price on this engine", for overhead multipliers 1.0
  and 1.5.
- U7 Cold-start headroom (calculated). Chapter 25's timings reproduce: the queue detector fired 57 s after the step at 300 s and a
  replica started in 180 s, so new capacity arrived at 537 s. For a linear ramp of g requests/s per minute, detection delay d and start
  time s, the largest safe planning fraction for N replicas is f_max = 1 - g x (d + s) / 60 / (N x knee). A deterministic
  second-by-second fluid check confirms that a plan at f_max never exceeds N x knee before the new replica is ready, and a plan at
  f_max + 0.05 does (for Kestrel's declared ramp of 2 requests/s per minute, N = 4 and the U2 knee).
- U8 No side effects. The module imports no `socket`, `subprocess`, `urllib`, `http` or `requests`; the calculator runs with `socket`
  disabled; it opens only files under the repository.
