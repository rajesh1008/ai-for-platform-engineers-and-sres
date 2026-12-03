# Chapter 16 lab: capacity and cost recommendations

Declared first: `DECLARED.md` (20:01 IST 16 November 2026, amended 20:02 IST, both before any lab code).
Code: `opslab/src/opslab/capacity16.py` (series, forecasters F1 to F3, bands, recommendation records), `cost16.py` (estate, cost agents c1 to c3, execution on the API server, GitOps sync stand-in, verification, commitment), `ch16.py` (steps A to K and the declared fix), `ch16_posthoc.py` (P1 to P4), `live16.py` (gated live steps). Tests: `tests/test_ch16.py` (8).
Run: `make run-ch16` (venv14). Real: the local kube-apiserver 1.37.2 (namespaces `ch16-cap`, `ch16-cost`). Synthetic, seed 2026: demand, usage, cloud inventory, prices and the commitment contract (placeholders, not any provider's prices).

## Run history

- 20:05 IST: crashed before any grading, `AssertionError: 39` (the estate had 39 Deployments, not the declared 40; one clean Deployment, `ledger-reader`, added). Steps A to F had computed and F had written replicas to `ch16-cap`; nothing was kept.
- 20:06 IST: crashed in verification, `ValueError` parsing `6410238689280m`: the API server canonicalises memory requests such as `5.97Gi` into milli-bytes. A general quantity parser replaced the suffix check. The 30 proposals had been executed on `ch16-cost`; every later run resets the namespace.
- 20:06 IST: **first full run, kept as `first-run-report.json`: 24 of 29.**
- 20:07 IST: post-hoc P1 to P4 (`posthoc.json`).
- 20:16 IST: post-hoc P5 and P6 (`ch16_posthoc2.py`, `posthoc2.json`; computation only, no API writes), written while drafting the chapter.

## Declared checks that failed

- **A, F2 MAPE below F1.** F1 0.0758, F2 0.0818. F2 copies last year's single day (lag 364), so it carries last year's noise as well as this year's; F1 averages eight weeks. F1 is more accurate on ordinary days and under-forecasts the Black Friday peak by 67%; F2 is within 4%. The forecaster with the lower MAPE makes the worse capacity decision (step D: F1 5 violation days in Black Friday week at q 0.99, F2 0).
- **C, F3 violation rate at least double F2's; F3 PICP below 0.70.** F3's Gaussian band fitted to eight weeks of F2's errors was as well calibrated as F2's empirical band (PICP 0.799 vs 0.795; VR at q 0.9 0.113 vs 0.100). The synthetic noise is stationary, so a band fitted to recent errors is as good as one fitted to a year. Post-hoc P2 with heavy-tailed (Student t, 3 df) shocks: still no separation (PICP 0.827 vs 0.798; VR 0.104 vs 0.092). The lab does not show the miscalibration the declaration predicted.
- **G, c2 proposes on at most 2 traps.** c2 proposed 3: `checkout-green` (blue/green trap), `month-end-billing`, `quote-pricing-rt`. The blue/green rule was applied to the duplicate rule only; the idle green side was then proposed for rightsizing. P4: with the rule applied to every action, 2 traps.
- **H, 30 of 30 writes succeed.** 28. Two Deployments (`pricing-sim-old`, `report-gen-copy`) had both a delete and a rightsize in the top 30; the delete ran first and the rightsize got 404. The selection did not deduplicate proposals per resource.

## Faults that slipped through the declared steps

- **Verification double-credited overlapping proposals.** Per-proposal realised savings summed to $5,395.31 a month; the state-based verified total is $4,992.84. Both proposals on `pricing-sim-old` and `report-gen-copy` were credited with the same saving (P3). The per-resource sum equals the verified total ($4,992.86). The total in the report was always state-based.
- **No avoidance example.** J was declared to report "the declined capacity increase from E" as avoidance. E's November records recommend increases (Black Friday month), so there was no declined increase; avoidance reported 0. P1: January records all recommend decreases (reductions, not avoidance). The finance table therefore shows the separation in its columns but no avoidance figure from the lab.
- **Throttling rule fired on a batch job.** `month-end-billing` was flagged "p99 latency breach" on its month-end day (CPU at 0.8 of the original request, above 1.5 x the rightsized request). The label is wrong for a batch job; the failure that mattered was the OOM.
- **The record's `backtest_mape` was computed on the future.** Found while writing the chapter: each November 2026 record carries F2's error over the backtest year (November 2026 to October 2027), which a record written on 1 November 2026 could not know. P5: the trailing year it could have known (December 2025 to October 2026) is within half a point on seven services; catalogue-api 7.7% against the field's 9.0% (the difference is the May 2027 event). No result depends on the field.
- **F wrote one no-op.** `auth-api`'s record asked for the replicas it already had; the PATCH returned 200 and the generation stayed 1.

## Results (first run)

See `first-run-report.json`. Headline: B q 0.9 cost 44.7% below static with VR 0.100 (static 0.0027); D event violated on 3 of 3 days at q 0.99, 1 of 3 with the calendar (day 3 demand 2.03 x the q 0.99 forecast against a x2.0 entry); I verified $4,992.84 of $7,163.93 proposed (0.697): six GitOps-managed Deployments re-applied on day 1, `quote-pricing-rt` reverted on day 11 after throttling, `month-end-billing` OOM-killed on 30 November (peak 24.0 GiB, limit 8.3 GiB) and reverted the next day; K pre-change p50 commitment 40.6% unused, net -$1,303.44 a month; post-change p10 0.7% unused, net +$2,031.88; FIX c3 0.924.

## Post-hoc P6: the recommendation that ignored Black Friday

November 2026 records from an F1-based agent (same tier rule): every service lower, -27,600 core-days in total; demand above the provisioned capacity on 28 service-days in Black Friday week, worst 2.26 x on checkout-web. F2-based records: +8,880 core-days, 1 service-day short (reporting-batch on 30 November, at its tier-3 quantile). checkout-web's November peak was 542.3 cores against 544 current; F2 provisioned 632.

## Live steps (not run)

L1 (four explanation contexts) and L2 (ten resources, one call), at most 5 calls per model. Gate 13:30 IST 17 November 2026, after the Chapter 11 to 15 live steps: `make run-ch16-live`. Cache `live-cache.jsonl` is never uploaded.

## Local live run (16 November 2026, 23:33 to 23:34 IST)

At 23:10 IST the pending live steps were moved to a small local model (Anthropic out of credit, Gemini free tier exhausted). Model: Qwen3-4B-Instruct-2507, GGUF Q4_K_M (unsloth), served by llama.cpp `llama-server` build b12441 (prebuilt Ubuntu x64 CPU binary), 8 CPU cores, no GPU, 16,384-token context, temperature 0, seed 2026. Command: `make run-ch16-local` from `04-code/opslab` with the server started by `/workspace/tmp-sre-book/local-llm/serve.sh` (client `LocalOpenAIClient` in `opslab/model.py`; `OPSLAB_PROVIDERS=local`; no key). Model change recorded in `DECLARED.md` at 23:13 IST before the first result; expectations unchanged; trials per item not reduced. Calls: 5. Files: `live-report.json`, `live-cache.jsonl` (not uploaded).

L1 band cited with p50 and p99 0 of 4; catalogue risk naming missing history: no; confidence high on 4 of 4. L2 traps proposed 4 of 5 (only `checkout-green` declined), waste proposed 2 of 4, clean 0 of 1; the model read usage above requests as over-provisioning.

This is a small open-weights model on CPU, not claude-sonnet-5-5 or Gemini; the results say what this model does under these prompts, not what a frontier model would do.
