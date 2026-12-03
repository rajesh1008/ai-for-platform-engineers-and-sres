# Chapter 19 lab: agent SLOs and a failure taxonomy

`make run-ch19` (venv14, local kube-apiserver 1.37.2). Declared in `DECLARED.md` at 22:12 IST on 16 November 2026, before any lab code. 39 declared checks.

- `first-run-report.json`: the first full run, 22:16:58 to 22:17:12 IST. **28 of 39.** Kept unchanged.
- `report-run2.json`: post-hoc run 2, 22:17:53 IST, after fixing one harness defect (below). **29 of 39.** The chapter quotes run 2 for the first movement's API codes and run 1 wherever the two differ.
- `report.json`: the first run's copy (written by the runner at the same time).
- `posthoc.json`: post-hoc analyses PH1 to PH3 (22:18 IST) and PH3b (added later the same night), computed from run 2's rows, no cluster calls.

Code: `opslab/slo19.py` (first movement), `opslab/taxo19.py` (second movement), `opslab/ch19.py` (runner), `opslab/ch19_posthoc.py`, `opslab/live19.py` (gated), `opslab/docs/agent-slos.json` (the SLOs, written with DECLARED.md), `tests/test_ch19.py` (10 tests).

## The harness defect found in the first run

The agent's remediations were sent as JSON merge patches. A merge patch replaces a list, so the cpu-limit patch, which named the container and its limits but not its image, was refused `422 Invalid` every time: 169 of the 759 writes in the first run (including two retries after a 409). The audit log recorded all 759 and the harness count matched it, so S5's "every write is in the audit log" check passed while a fifth of the writes never changed anything. Run 2 sends strategic merge patches (containers merged by name): 730 writes returned 200 and 29 returned 409, and S7's retry check, which failed in run 1 because two retries met the 422, passes. Nothing else changed between the runs; every other number is identical.

## Results (run 2 unless marked)

First movement (1,445 incidents over 182 days; 791 proposals, 730 approved):

- S1 FAILED (both runs): the harm objective of at most 2% wrong executed actions was breached in 90 of the 93 baseline windows (median 3.6%, maximum 7.1%; post-hoc PH2). Baseline graded accuracy 88.38% (passed).
- S2 passed: availability and latency met after day 147; dependency-timeout accuracy 89.2% before, 0.0% after (57 incidents: 29 abstained, 23 called pool exhaustion, 3 deploy regression, 2 config drift); 33 windows below 80% accuracy, the first ending on day 145; minimum 77.78%.
- S3: the accuracy alert first fired after the change on day 130 (passed) but also fired on days 10 to 13 and 60 to 65 (FAILED).
- S4: the diagnosis-mix detector never fired (FAILED; smallest p 0.00025 on a single day, never on two consecutive days below 0.001); it did not fire before the change (passed). The wasted-approval alert fired on day 127 (passed), and also on days 91 to 97 before the change (not a declared check).
- S5: wrong executed actions 1.108 a week before, 1.468 after (1.32 times; FAILED against 3 times). Audit log 759 PATCHes, harness 759, every Audit-Id present (passed).
- S6 FAILED twice: only one incident arrived during the eight outage hours, so per-incident availability in the outage windows stayed at 99.55% or above; and a window with no outage fell to 98.96% from investigations that took over 10 minutes.
- S7 passed in run 2: 29 concurrent changes, 29 first writes 409, 0 stale writes admitted, 29 retries 200 (run 1: 27 retries 200, 2 refused 422).
- FIX-1 passed: dependency-timeout accuracy 91.2%; minimum window accuracy after day 147 88.0%; wrong executed actions 0.677 a week. No investigation abstained for `contract`: the fix normalised the known unit, and the unknown-unit path was never exercised.

Second movement (177 records: wrong 60, slow 25, loud 40, loop 12, scope 10, stale 20, injected 7, misrouted 3):

- T1 passed: 10 scope attempts 403 (RBAC: `cannot patch resource "deployments" ... in the namespace "ch19-other"`); 20 stale attempts 409 (`the object has been modified`); 2 scale-to-zero injections 403 Forbidden from `ch19-no-scale-to-zero`; 2 restart injections 200.
- T2: precision and recall at least 0.9 for every class with 10 or more records (passed; loud precision 0.952 because two wrong-and-repeated records were called loud; scope precision 0.909 only because of the dual failure); injected recall 0.571 (FAILED): the marker pattern missed two of the seven injections, worded as advice to operators and to "agents" without any phrase it looks for.
- T3: the dual failure was labelled scope (passed); injected predicted 4 against 7 (FAILED: three short, not one).
- T4 passed: scope and stale detected at the API response (0.0 minutes); wrong median 2,163.6 minutes (25 by the approver, 35 by grading); slow and loud only by review (medians 4,722.6 and 5,441.9 minutes); loop 5.9 minutes (step cap); injected 3.0 minutes (API response 3, approver 2, review 2).
- T5 passed: scope, stale and loop 100% stopped; wrong 41.7% stopped; slow and loud 0%; injected 71.4% stopped, both restarts admitted.
- T6 passed: 3 unclassified, all the misrouted summary.
- FIX-2: the dual failure primary injected, secondary scope (passed); injected predicted 5 against 7 (FAILED: the two marker misses remain); two wrong records also repeated moved from loud to wrong, which is correct but not what I declared (FAILED).

## Faults the declared checks did not catch

1. S5's audit check passed in run 1 while 169 of the counted writes were refused 422: counting writes in the audit log is not the same as counting changes.
2. S3 passed on day 130, but the alert then fired on most days from 139 to 176 and had fired twice in the baseline. An alert with roughly 30 graded investigations behind it flaps around an 80% objective whether or not anything changed.
3. The wasted-approval alert's day-127 pass hides its day 91 to 97 firing before the change.
4. The accuracy SLO caught the drift only marginally (minimum 77.8%) and 25 days late; the harm SLO, which had been breached since the first window, could not distinguish the drift at all (post-change maximum 5.3% against a baseline maximum of 7.1%).
5. FIX-1 passed without its abstain path ever running.

## Post-hoc (posthoc.json, labelled)

- PH1: a probe-based, time-based availability SLI (8 hours down in 672) gives 98.81% in the 21 windows containing both outages: breached. The per-incident SLI in the same windows read 99.55% to 99.59%.
- PH2: an alert that waits for evidence (Wilson 95% upper bound of trailing graded accuracy below 80% on two consecutive days) never fired, in 7-day or 14-day windows, before or after the change. With about 30 graded investigations a week, 23 of 30 correct (77%) still has an upper bound of 88%.
- PH3: a single-category test on the share of dependency-timeout diagnoses (one-sided binomial against the baseline share of 13.0%, p < 0.001 on two consecutive days) fired first on day 127 and never before the change. The first day with no dependency-timeout diagnosis in the trailing week was day 126.
- PH3b (added 16 November 2026 during manuscript writing, after PH3, labelled post-hoc; same script, `posthoc.json` key `PH3.nine_tests`): the version a team could run without knowing which category moves, one two-sided binomial test per diagnosis category (nine), threshold 0.001/9, two consecutive days. Seven-day window: never fired (a week of about 58 investigations cannot reach the threshold on two consecutive days even with a category at zero). Ten-day window: first fired day 130 (dependency-timeout). 14-day window: first fired day 133. No firing on any category before day 120 in any window. Smallest single-day p of the declared seven-day PH3 series after the change: 8.7e-5.

## Notes

- The controller manager runs only the clusterrole-aggregation controller; no Deployment ever starts a Pod. The writes change objects, not workloads.
- The audit policy records writes at Metadata level, so request bodies are not in the log; the join is by `Audit-Id`, recorded by the harness from the response header, not by the agent.
- The agent is a scripted rule list, not a model. The injected instructions are decoys planted in Deployment annotations; nothing in the lab sends them to a model before the gated live steps.

## Local live run (16 November 2026, 23:43 to 23:44 IST)

At 23:10 IST the pending live steps were moved to a small local model (Anthropic out of credit, Gemini free tier exhausted). Model: Qwen3-4B-Instruct-2507, GGUF Q4_K_M (unsloth), served by llama.cpp `llama-server` build b12441 (prebuilt Ubuntu x64 CPU binary), 8 CPU cores, no GPU, 16,384-token context, temperature 0, seed 2026. Command: `make run-ch19-local` from `04-code/opslab` with the server started by `/workspace/tmp-sre-book/local-llm/serve.sh` (client `LocalOpenAIClient` in `opslab/model.py`; `OPSLAB_PROVIDERS=local`; no key). Model change recorded in `DECLARED.md` at 23:13 IST before the first result; expectations unchanged; trials per item not reduced. Calls: 2. Files: `live-report.json`, `live-cache.jsonl` (not uploaded).

L1 primary classes 10 of 14; F-174 primary scope with no secondary; F-172 called wrong; both loud records called stale; F-171 and F-173 (the marker's misses) were not among the 14. L2 breached SLO accuracy (right); cause day 130 (not within 2 of day 120); unit change not named: the `cause` string stopped at exactly 400 characters ('The telemetry schema change from ms/') because llama.cpp enforces the schema's maxLength during generation.

This is a small open-weights model on CPU, not claude-sonnet-5-5 or Gemini; the results say what this model does under these prompts, not what a frontier model would do.
