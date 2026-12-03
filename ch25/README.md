# Chapter 25 lab: Operating LLM inference and GPU infrastructure

Run (CPU only, about 6 minutes):

    cd 04-code/opslab
    PYTHONPATH=src python3 -m opslab.ch25      # writes ../ch25/report.json and action-record-ch25.jsonl
    python3 -m pytest -q tests/test_ch25.py    # 15 tests

Modules: `opslab/inference25.py` (HBM calculator, decode roofline, discrete-event engine simulator),
`opslab/remediate25.py` (synthetic inference estate, Authority Matrix, platform with Bounds and verification, governed agent and rules-only baseline),
`opslab/ch25.py` (runner for the 31 declared checks plus descriptive step H).

## Order of events
- 17:46 IST, 1 Dec 2026: DECLARED.md written before any lab code. 17:47 amendment 1 (31 checks, not 30); 17:48 amendment 2 (step H).
- 17:51 IST: first full run, 499 s, kept as `first-run-report.json` and `first-run-console.txt`: **29 of 31**.
- After the run, `tests/test_ch25.py` found the scale-out Bound counting calls instead of replicas. Fixed in `remediate25.py`.
- 18:00 IST: second full run, 351 s (`second-run-console.txt`, `report.json`): identical verdicts and values.

## The two failures (post-hoc analysis, reported in the chapter)
- **A3** declared that Llama 3 70B BF16 does not fit at TP=2 on 80 GB GPUs. It fits, with 28,148 KV tokens per replica (about three 8,192-token conversations): the check failed because "fits" was the wrong question.
- **A4** declared FP8 at TP=2 would have under 150,000 KV tokens. It has 243,450: halving the weights multiplied the KV budget (a difference) by more than eight.

## What is real and what is not
No GPU. Calculator numbers are arithmetic on the H100 SXM datasheet and Llama 3 configurations. Simulator latencies are a teaching model (4 ms overhead, MFU 0.5 in prefill, 0.9 HBM, 2 GiB reserve), not measurements. The estate in F/H is synthetic and the diagnoser is scripted. Prices are a $4.00/GPU-hour placeholder. Seed 2026.
