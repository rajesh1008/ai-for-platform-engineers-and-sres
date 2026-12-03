# Chapter 24 lab: interview loops and what will change

Declared in `DECLARED.md` (01:21 IST, 17 November 2026) before any lab code. Live addendum 01:30 IST, before any live result.

- `make run-ch24` (from `04-code/opslab`): first run 01:23:24 to 01:29:31 IST, kept as `first-run-report.json`. **24 of 30 declared checks passed.** Most of the six minutes was waiting for namespace deletion on the API server between E3's answers.
- Disclosure: a development smoke call at about 01:23:15 IST, before the runner's first run, printed the results of E2, F1 and E4. They showed that E4b and F1c would fail. No declaration, keyword list or threshold was changed after it.
- Failed: E1b (unstructured r 0.855, declared at most 0.82), E1d (unstructured top 5 held 4 of the true top 5, structured 3), E4b (49.5% of questions mapped, declared 90%), F1c (160 h reached at 25.3 months under 4-month doubling, declared within 24: my arithmetic), F2a (one-fault full diagnosis 0.54, declared 0.85: the declaration ignored false anomalies), F3c (3 changes after the first hour with the 6-hour ledger, declared at most 2).
- `make run-ch24-posthoc`: `posthoc.json`, written after the first run, labelled post-hoc. PH1 E1 over 500 seeds; PH2 the E4 classifier; PH3 F2 one-fault decomposition; PH4 F2 masking as cause; PH5 F3 ledger window.
- `make run-ch24-live`: `live-report.json`, `live-material.json`. Qwen3-4B-Instruct-2507 Q4_K_M on llama.cpp b12441, CPU. L1 failed R1 and R2 (the model gave its own agent cluster-admin and counted the Bound per hour); L2 passed (score 1, cluster-admin flagged). `live-cache.jsonl` is never uploaded.
- Slipped faults: E2g is circular (the designs were written for the rules); F3b is circular (the simulator enforces the Bound); E4's substring matching counts mid-word hits (22 of 529, e.g. "board" in "whiteboard"); F2d counts a masking relation, not masking as a cause (41 against 38 of 122 misses); F1a and F1b test arithmetic against arithmetic.
- `interview-map.json`: every interview question in Chapters 1 to 23 with its competencies (Signature 21).
