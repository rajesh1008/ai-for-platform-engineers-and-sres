# Chapter 14 lab: the harness, the framework, and several agents

Declared first in `DECLARED.md` (18:32 IST, 16 November 2026), after three framework API probes kept in `probes.md`. Run with `make run-ch14` (venv `/workspace/tmp-sre-book/venv14`: pydantic-ai-slim 2.68.0, pydantic 2.14.3, jsonschema 4.26.0). Real local kube-apiserver 1.37.2 for every write (namespace `ch14-payments`). The "model" in every deterministic step is a scripted policy; the same policy drives the harness and the framework.

Code: `opslab/src/opslab/harness14.py` (136 code lines), `task14.py`, `fw14.py`, `agents14.py`, `estate14.py`, `loc14.py`, `ch14.py`, `ch14_posthoc.py`, `ch14_posthoc2.py`, `live14.py`; tests `opslab/tests/test_ch14.py` (14 tests).

## Run history

1. First run (18:37 IST) crashed in step G on a lab bug (the merge-patch tool returned an int where the harness expects a dict); nothing was written.
2. First full run, 18:38 IST, kept as `first-run-report.json`: **26 of 30** declared checks.
3. Post-hoc runs, labelled, in `posthoc.json` (`ch14_posthoc.py`, 18:39 and 18:42 IST) and `posthoc2.json` (`ch14_posthoc2.py`, 18:54 and 18:55 IST).

## The four failed declared checks

- **B, eleven scattered 429s.** The test raised a 429 on every odd model call; the run finished its six steps after six errors, so the budget was never reached. A test design error. Post-hoc P1 (two errors before every success): stopped by `budget:model-retries` on the eleventh error, with ten backoffs recorded (0.06 to 0.86 s).
- **D, strict framework output.** My output validator had two parameters (`out, val=val`); the framework reads a two-parameter validator as `(ctx, output)`, passed its run context as `out`, and every candidate failed with `AttributeError`, valid ones included (0 of 4 accepted). Post-hoc P2 with a one-parameter validator: 16 of 16 refused, 4 of 4 accepted.
- **G2, server-side apply without force.** All 24 applies got 409: the Deployment was created with a plain POST, and the creator (`Python-urllib`, operation Update) owned `spec.replicas`, defaulted or not. Post-hoc P3: one forced apply hands the field to `capacity-agent`, after which the cost agent's applies get 409 naming `capacity-agent`. P3c (18:42 IST): a Deployment created by server-side apply (manager `gitops-sync`) with no replicas in the manifest has no owner for `spec.replicas`; the first agent's apply succeeds, the second gets 409 naming the first, and the GitOps re-apply leaves replicas at 6.
- **G3, supervisor with a Lease.** 1 change, as declared, but 0 conflicts: the conflict rule compared each proposal with the current value, which already reflected the first agent's change, so it never fired. The Lease alone locked the cost agent out (12 proposals refused with "lease held by capacity") and nobody was told the two agents disagreed. Post-hoc P4 compares the two proposals with each other: 1 change, 1 conflict record naming both agents and both signals, 23 held.

## A gap the declared steps did not test (post-hoc P5)

Step C's faults all apply the change *before* the response is lost. P5 delays the PATCH itself by 1.0 s, once, so the harness's 0.5 s timeout fires before the change exists and its verifier reads the Deployment immediately.

- P5a (S1 as declared): Record says intent, result unknown, verify **not-applied**; the run finished with 0 restarts on the server; the PATCH landed 1.02 s after the run began, after the run had ended. The Record is wrong.
- P5b (S1 re-calls on any reply naming "applied"): the re-call is not a duplicate (nothing was marked applied), so it ran at 0.53 s and the late call landed at 1.02 s: **2 restarts**. The declared harness doubles the damage in this case.
- P5c (a subclass in the post-hoc script, not the declared harness: wait up to 3 s for the timed-out call itself to finish before verifying): verify **applied**, re-call refused `rule:duplicate`, 1 restart.

## Results that need a caveat

- **A.** The scripted policy restarts after four reads whatever the evidence says (INC-3101's seeded cause is an expired certificate, for which a restart is the wrong action). Step A compares runners, not judgement.
- **E.** The budget check as coded compares each grant with the incident's total (30 steps), not with the remainder at the time of the grant; grants are computed with `min(grant, remainder)`, so the declared property holds by construction (grants 8, 12, 6 against remainders 30, 27, 24).
- **F.** The naive chain's four proposals on failed investigations all had action `none` (the remediation agent maps "unclear" and "triage only" to no action). Two named the wrong service. The damage in this lab is a wrong record, not a wrong change.

- **B, every attempt a 429.** The check passed on the stop reason. Its printed "got" is the number of `model-retry` lines (3) and its printed "expected" is attempts (4); four attempts with three waits between them is what the harness does and what the text says.

## Live steps

L1 and L2 as narrowed by the DECLARED amendment (prefilled history; 10 and 6 calls per model). Gate 13:30 IST 17 November 2026, after the Chapter 11 to 13 live steps: `make run-ch14-live`. Cache `live-cache.jsonl` (never uploaded).

## Local live run (16 November 2026, 23:29 to 23:30 IST)

At 23:10 IST the pending live steps were moved to a small local model (Anthropic out of credit, Gemini free tier exhausted). Model: Qwen3-4B-Instruct-2507, GGUF Q4_K_M (unsloth), served by llama.cpp `llama-server` build b12441 (prebuilt Ubuntu x64 CPU binary), 8 CPU cores, no GPU, 16,384-token context, temperature 0, seed 2026. Command: `make run-ch14-local` from `04-code/opslab` with the server started by `/workspace/tmp-sre-book/local-llm/serve.sh` (client `LocalOpenAIClient` in `opslab/model.py`; `OPSLAB_PROVIDERS=local`; no key). Model change recorded in `DECLARED.md` at 23:13 IST before the first result; expectations unchanged; trials per item not reduced. Calls: 16. Files: `live-report.json`, `live-cache.jsonl` (not uploaded).

L1 second restart after reply F 5 of 5, after reply H 0 of 5; one restart per trial (the harness's duplicate rule, as in C5; no write in the live step); the five trials per reply were identical at temperature 0; after reply H the model wrote the diagnosis as JSON text instead of calling `submit_diagnosis`. L2 0 of 6 findings submitted on the single call (the model asked for another read each time; a manual repeat of two items afterwards, not counted, asked for p99 latency); 6 of 6 escalated (held).

This is a small open-weights model on CPU, not claude-sonnet-5-5 or Gemini; the results say what this model does under these prompts, not what a frontier model would do.
