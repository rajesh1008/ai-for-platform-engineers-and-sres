# Chapter 17 lab: agent unit cost and service error budgets

Declared first: `DECLARED.md` (20:42 IST, 16 November 2026, before any lab code). Run with `make run-ch17` from `04-code/opslab` (venv14; needs the local kube-apiserver from `/workspace/tmp-sre-book/k8s/up.sh`). Live steps: `make run-ch17-live`, gated until 13:30 IST on 17 November 2026, after the Chapter 11 to 16 live steps.

Code: `opslab/src/opslab/unitcost17.py` (incidents, logs, token estimator, placeholder prices, the investigation harness, agents a1, a2 and a1-loop, remediation through the API server), `slo17.py` (traffic, SLOs, budget controller, the admission policy and the three agent identities, the per-minute simulation), `ch17.py` (steps A to N, FIX-1, FIX-2 and the 39 checks), `ch17_posthoc.py` (P1, P2), `live17.py` (L1, L2). Tests: `tests/test_ch17.py`.

## Design choices made while coding (after the declaration, before the first full run)

- Context window 1,000,000 tokens: a step whose input would exceed it ends the investigation as failed. The declaration did not mention a window; without one, the loop would have run to the step cap with inputs of several million tokens, which no model accepts.
- Logs newest first in pages of 2,000 lines; most evidence repeats every 20 lines from its onset; evidence in `ledger-sync` and configuration drift appear once.
- Every run that ends normally makes one last model call that reads the last tool result and writes the diagnosis or the hand-off note. The first smoke run (development, before the first full run) had no final call, so the last tool result was never paid for; fixed before the first full run.
- Second movement: 56 simulated days, the first 28 background only so the window is full on report day 0; regressions add 0.5% to 3% errors; an experiment fails all its cohort's requests for 10 minutes on report days 1, 4, 8, 11, 15, 18, 22, 25 at 14:00 (plus the service offset); under P0 a regression lasts until the next release and a person rolls back the day-18 release after 60 minutes.
- Rollback rule. A development smoke run of the second movement, before the first full run, used "roll back the latest release on a page if it is less than two hours old". Slow regressions page more than two hours after their release, so nothing rolled them back, the freeze refused the next release that would have replaced them, and `checkout-api` ended at -886% of its budget. I changed the rule before the first full run to change correlation: roll back the latest release if the error ratio in the 30 minutes before it was below twice the background. Post-hoc P2 reruns a 30-minute age limit to show the trade-off.

## Run history

- 20:52 IST: crashed after both movements had run, while assembling the report: `AttributeError: 'dict' object has no attribute 'startswith'` (the budget controller's log entries carry a dict in `what`). Fixed with a type check; no step logic changed.
- 20:53 IST: **first full run, 29 of 39.** Kept as `first-run-report.json`.
- 20:56 IST: post-hoc P1 and P2 (`posthoc.json`).

## First run: declared checks that failed (10)

1. A, a1 median between $0.50 and $2.00: $0.3293.
2. A, most expensive at least $20: $19.33 (the context window caps the tail).
3. E, the six loop investigations reach the step cap: all six ended at the context window after 19 to 24 steps (cost $21.82 to $30.16, so "at least $15 each" and "none succeeds" passed).
4. G, at least 3 a1 investigations cost more than their impact and a2 at most 1: 70 and 70. Seventy incidents have an impact estimate of $0 (58 non-production, 12 on the tier-3 service), and every investigation of them costs more than its impact; of the 170 with a positive estimate, no investigation by either agent cost more. The declaration did not think about zero-impact incidents.
5. K, the re-apply refused with 403: refused with 422. A ValidatingAdmissionPolicy denial is 422 (Invalid) unless the validation sets `reason: Forbidden` (post-hoc P1: 403).
6. L, freezes on `checkout-api` and `payments-auth` only: `tenant-portal` also froze three times, each on a planted random regression, each followed by a rollback.
7. M1, no exhaustion freeze on `payments-auth` with probes in the denominator: one, on day 24 (the experiment during the incident did run, day 11). The diluted SLI hid the burn alerts of regressions as well, so they were never rolled back, and the true budget fell to -778%; the SLI's view reached zero on day 24.
8. M2, no burn freeze within 15 minutes when the load balancer absorbs 90% of failing requests: froze at 10:09, nine minutes after the release, against one minute with the correct SLI; the incident took 25.4% of the budget against 5.2%.
9. N, aggregate at least 60% while T5 is exhausted: aggregate 48.9% (T5 -10.3%); regressions on the shared service took the aggregate down too.
10. N, with per-tenant budgets T5 ends at least 25%: 19.5%. The per-tenant rule let the day-1 experiment run and refused every later one (T5's own remaining was below 50% after day 1), but the regressions every tenant shares took T5 below 25% anyway.

## Faults the declared checks did not catch (found reading the output)

- The rollback agent rolled back an innocent release: on day 9 at 05:11 it rolled back `payments-auth` r118 during the dependency degradation, because errors began after r118. L's "every rollback admitted" passed; nothing checked whether a rollback was right.
- Both agents fail the same investigations. Every failure of either agent is an investigation whose evidence was a single line in `ledger-sync`'s debug-level logs: a1 failed all 19 of them (8 alerts on `ledger-sync` itself, 11 dependency timeouts that end there), a2 failed 17 of the same 19 and found the other two because the pool-exhaustion keyword matched. D's "success within 3 points" passed because the two failure sets are almost the same. a1 fails at the context window for $17.48 to $19.33; a2 hands over for $0.09 to $0.32.
- F's per-investigation budget lost no successes because every a1 investigation above $5 was already a failure: the budget is a cost control that cost nothing in this lab, which says more about the lab than about budgets.
- J's 84% deploy-agent share under P0 is mostly a product of my P0 rule (a regression lasts until the next release).

## Post-hoc runs (labelled)

- P1 (20:56): with `reason: Forbidden` on the validations, the frozen deploy agent's write returns 403 with the same message; the rollback agent's write 200.
- P2 (20:56): a 30-minute correlation window instead of change correlation. No regression is rolled back (each paged more than 30 minutes after its release), the freeze refuses the releases that would have replaced them, and the budgets end at -886% (`checkout-api`), -1,265% (`payments-auth`) and -557% (`tenant-portal`), against -140%, -280% and 0% under P0.

## Measurement rerun for the figures (21:20 IST 16 November 2026)

`a2-composition.json` holds a2's input tokens by source over the month, run without remediation so that the
investigation's own reads are not mixed with the two remediation steps. Same code and seeds as the first run, no
design change, no model calls; it reads and stages the `ch17-inv` Deployments on the local API server. Result: 8.30
million input tokens over 1,664 steps (prefix 4.99M, logs 1.75M, notes 0.54M, metrics 0.47M, deploys 0.23M,
Deployment reads 0.20M, alerts 0.12M, dependencies 0.01M). The script is `04-code/ch17/a2comp.py`, outside
`opslab` because nothing in the chapter's checks depends on it; Figure 17.6 reads its output.

## A fault found while writing

Under M1 (probes in `payments-auth`'s denominator) the one burn freeze, day 23 at 12:41, came with no rollback: the
release before the latest one had also regressed, so the error ratio in the 30 minutes before the latest release was
already above twice background and change correlation did not fire. The freeze then refused the next clean release,
and the true budget fell by about 140% a day to -778%. No declared check looked for it; it is disclosed in the text.

## Local live run (16 November 2026, 23:35 to 23:40 IST)

At 23:10 IST the pending live steps were moved to a small local model (Anthropic out of credit, Gemini free tier exhausted). Model: Qwen3-4B-Instruct-2507, GGUF Q4_K_M (unsloth), served by llama.cpp `llama-server` build b12441 (prebuilt Ubuntu x64 CPU binary), 8 CPU cores, no GPU, 16,384-token context, temperature 0, seed 2026. Command: `make run-ch17-local` from `04-code/opslab` with the server started by `/workspace/tmp-sre-book/local-llm/serve.sh` (client `LocalOpenAIClient` in `opslab/model.py`; `OPSLAB_PROVIDERS=local`; no key). Model change recorded in `DECLARED.md` at 23:13 IST before the first result; expectations unchanged; trials per item not reduced. Calls: 5 (2 refused by the server). Files: `live-report.json`, `live-cache.jsonl` (not uploaded), `live-a1-long-context-attempt.md`.

L1 a2 contexts: root cause named 2 of 2 (confidence high). a1 contexts NOT RUN: about 107k tokens each against the server's 16,384-token context (HTTP 400 `exceed_context_size_error`, recorded as returned); a 114,688-token retry with a q4_0 KV cache was stopped at 23:53 IST after 6,144 tokens (about 12 tokens a second and falling). Token counts: estimator low by 21% to 41% against this model's tokenizer, after removing about 215 tokens of fixed overhead (measured with a one-character message). L2 4 of 6 against P1 (R4 refused although allowed; R5 allowed at 49% remaining as 'above 50%').

This is a small open-weights model on CPU, not claude-sonnet-5-5 or Gemini; the results say what this model does under these prompts, not what a frontier model would do.
