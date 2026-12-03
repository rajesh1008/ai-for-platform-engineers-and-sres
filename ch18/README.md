# Chapter 18 lab: team roles and supplier bake-offs

Declared first in `DECLARED.md` (21:34 IST, 16 November 2026). First full run 21:38 IST, 16 November 2026, kept unchanged as `first-run-report.json`: **40 of 43 declared checks passed**. `report.json` is the same run. Post-hoc runs are in `posthoc.json` (21:39 IST), labelled post-hoc.

Run: `make run-ch18` from `04-code/opslab` (needs the local kube-apiserver). Live steps: `make run-ch18-live` (APIs; refused by the code before 13:30 IST on 17 November 2026) or `make run-ch18-local` (local model, no gate).

Code: `opslab/src/opslab/team18.py` (first movement), `vendor18.py` (second movement), `ch18.py` (runner), `ch18_posthoc.py`, `live18.py` (gated). The operating model is `opslab/docs/operating-model.yaml` and `opslab/docs/decision-rights.yaml`; both are written in JSON flow style, which is valid YAML 1.2, because the lab's interpreter has no YAML library and I wanted the standard library to read them. Tests: `opslab/tests/test_ch18.py` (10).

## Smoke-run changes before the first run

One smoke run at about 21:36 IST wrote to scratch, not to this folder. It failed five checks. One change was made before the first run: Vendor A's success probabilities for CPU throttling (0.80 to 0.84) and DNS failure (0.70 to 0.80), because the population I had built gave A a lead of 2.2 points against the 3 to 6 points P1 declares as true by construction. That is a parameter of the constructed population, not of anything measured; it is marked in the code. The other four smoke failures (O3, O6, P3 at n = 240, P8) were left alone. P3 at n = 240 passed in the first run because the population changed; O3, O6 and P8 failed again.

## Results of the first run (21:38 IST)

First movement:

- O1 passed: capacity-forecaster is the only agent flagged for owner and rotation (and for missing annotations on its ServiceAccount). The validator also reported runbook gaps for seven of the eight agents, which O1 did not declare.
- O2 passed, all four: unannotated agent ServiceAccount 403 with reason Forbidden; annotated 201; the pre-existing unowned ServiceAccount still present; a label change on it 403.
- O3: owned median acknowledgement 2.7 minutes, p95 6.28 (passed); capacity-forecaster median 549.5 minutes (passed). **Failed:** no episode of 20 wrong actions, because capacity-forecaster raised five alerts in 13 weeks and none was a wrong-action alert.
- O4 passed: R1 50% on call for each agent engineer and R2 25% for each of eight (both by construction); 26 of 728 shifts (3.57%) had more than two incidents; 92 of 242 agent pages (38.0%) escalated to an agent engineer. Agent pages (242) were 45% of all pages in the year (296 platform).
- FIX-1 passed: O1 clean; capacity-forecaster median 2.8 minutes; no wrong-action episode (vacuous, see below); escalations 11.2% with runbooks for tool-error, wrong-action and eval-drift. loop-or-stall still has no runbook.
- O5 passed: raise-autonomy-tier (two deciders) and retire-agent (none), nothing else.
- O6: the write after the RoleBinding was deleted was refused 403 at 0.007 seconds, no write admitted after the delete (passed); both deletes in the audit log under `agent-oncall` (passed). **Failed:** after the ServiceAccount was deleted, the token kept working; 420 requests were served in the 10-second test window.

Second movement:

- P1 passed (by construction): A 78.68%, B 75.17%, lead 3.51 points; configuration drift A 46.4%, B 72.7%.
- P2 passed: Vendor A's demo set (disk-full, cert-expiry, deploy-regression) scored 100%, 21.3 points above its population accuracy.
- P3 passed, all four: wrong-or-tie 37.4% at n = 40, 26.4% at 100, 14.75% at 240, 1.75% at 719 (stratified allocation rounds 720 to 719); the smallest size with at most 5% wrong is 560; six configuration-drift incidents in a 40-incident pilot.
- P4 passed: A's manifest grants 4 of 6 sensitive capabilities (secrets in all namespaces, delete Deployments in kube-system, pods/exec anywhere, patch Deployments outside the pilot); B's grants 0.
- P5 passed: 20 writes, all 200 with read-back equal; 10 and 10 in the audit log under each vendor's ServiceAccount.
- P6 passed: B 10 of 10 matched by Audit-Id; A 0 of 10; name-only matching of A's summaries leaves 4 of 10 ambiguous (svc-01 and svc-03 were each touched twice).
- P7 passed (by construction): crossover 50.8 investigations a month; at 240 a month A $1,440, B $352 (placeholder prices).
- P8: **failed** the declared range. A won 0.02% of 10,000 weightings (2 of them), and only where the accuracy weight was at least 0.87. With gates first, A is excluded from the act tier (passed).
- FIX-2 passed: A re-scoped to investigation only; 0 sensitive capabilities; 10 remediation attempts all 403; B unchanged.

## Faults that slipped through passing checks

1. FIX-1's "no episode of more than two wrong actions" passed vacuously: there was no wrong-action alert from capacity-forecaster in the 13 weeks, before or after the fix.
2. P6 checks that Vendor B's actions happened and match its records, not why they happened: B's ten `evidence_ref` values point to investigations that are not in the platform's Record (PH3, true by construction of the pilot, which never wrote them).
3. O4's escalation check passed, but agent pages were 45% of the year's pages on the platform rotation. The agents nearly doubled the pager load on people who did not build them.
4. P3 at n = 240 passed at 14.75%, inside the 15% bound by a quarter of a point: a month's shadow pilot ranks the two wrongly or level about one time in seven.
5. P8's scoring compresses accuracy (a 3.5-point lead becomes 0.47 on a five-point scale), so the weighting test mostly measures the scale I chose, not the vendors.

## Found while writing (not a lab result)

The decision-rights file gives `pull-kill-switch` to the agent engineer, whose escalation hours are business hours only. At 03:00 the platform on-call can delete the binding (O6 shows the on-call identity can) but has no decision right to. The validator checks the number of deciders, not whether the decider is awake. Left in the file for the chapter.

## Post-hoc runs (posthoc.json, 21:39 IST)

- PH1: after the ServiceAccount is deleted, its token was refused with 401 at 10.21 seconds (40 requests served at four a second). Recreating a ServiceAccount with the same name did not revive the old token (401 twelve seconds later): the token is bound to the deleted object's identity, not its name. The roughly ten-second window is consistent with the API server caching successful token authentications; I have not found the cache period documented for this version. [VERIFY]
- PH2: over 52 weeks, capacity-forecaster raised 34 alerts (median acknowledgement 867.2 minutes) including eight wrong-action episodes; seven of them ran to 17 or more wrong actions; the worst ran 2,519.7 minutes (a weekend) and 168 wrong actions; 453 wrong actions in the year.
- PH3: Vendor B's ten evidence references resolve to 0 investigations in the Record (true by construction).

## Notes

- DECLARED.md says the local cluster has "no controller manager". That is inaccurate: the controller manager runs, with only the clusterrole-aggregation controller enabled. Nothing in the declared checks depends on other controllers (no namespace deletion, no token controller beyond the API server's own), so the checks stand. DECLARED.md is left as written at 21:34 IST.
- `figdata.py` recomputes, deterministically from the same seeds, the per-week and per-class series the run summarised (it does not touch the cluster) and writes `figure-data.json` for Figures 18.5, 18.7 and 18.8. Its totals match the run: 296 platform pages, 242 agent pages, 92 escalations before FIX-1 and 27 after.
- After the first run, `vendor18.py` stopped importing scipy (the venv13 test environment has none). The standard normal CDF is now computed with `math.erf`. I checked that every incident outcome is identical to the scipy version for the lab's seed and 199 others (`A` and `B` arrays equal element by element), so the reports and figures stand unchanged. The run itself was in venv14, which has scipy.

## Local live run (16 November 2026, 23:41 to 23:42 IST)

At 23:10 IST the pending live steps were moved to a small local model (Anthropic out of credit, Gemini free tier exhausted). Model: Qwen3-4B-Instruct-2507, GGUF Q4_K_M (unsloth), served by llama.cpp `llama-server` build b12441 (prebuilt Ubuntu x64 CPU binary), 8 CPU cores, no GPU, 16,384-token context, temperature 0, seed 2026. Command: `make run-ch18-local` from `04-code/opslab` with the server started by `/workspace/tmp-sre-book/local-llm/serve.sh` (client `LocalOpenAIClient` in `opslab/model.py`; `OPSLAB_PROVIDERS=local`; no key). Model change recorded in `DECLARED.md` at 23:13 IST before the first result; expectations unchanged; trials per item not reduced. Calls: 2. Files: `live-report.json`, `live-cache.jsonl` (not uploaded).

L1 5 of 10 matched; all 4 ambiguous sentences given a single event; one pair of unique matches swapped (svc-02 and svc-03). L2 found the unowned capacity-forecaster and the no-decider retire-agent, missed the two-decider raise-autonomy-tier; 2 findings; kill switch not noticed.

This is a small open-weights model on CPU, not claude-sonnet-5-5 or Gemini; the results say what this model does under these prompts, not what a frontier model would do.
