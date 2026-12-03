# Chapter 12 lab: cloud identity and drift

Run from `04-code/opslab`: `make run-ch12` (needs the Chapter 11 local control plane running; see `04-code/ch11/k8s/`). Live steps: `make run-ch12-live` (APIs; gate 13:30 IST on 17 November 2026) or `make run-ch12-local` (local model, no gate).

Declarations: `DECLARED.md`, written at 16:46 IST on 16 November 2026 before any code. Results: `report.json`; first complete run kept as `first-run-report.json`.

## What is real and what is a stand-in

- Real: ServiceAccount tokens from kube-apiserver 1.37.2 (TokenRequest with an audience per cloud), verified RS256 against its published JWKS (`/openid/v1/jwks`, issuer `https://kubernetes.default.svc`, one key). Terraform 1.17.1 state for the declared side of the drift movement.
- Stand-ins written for the lab (`opslab/cloud_id.py`, `opslab/drift.py`): two STS and IAM evaluators (cloud-a in the AWS policy style, cloud-b with role bindings on a hierarchy in the Google Cloud style), their audit logs, budgets, the actual-state inventory and its server-side defaults. Results that depend only on their rules are true by construction.

## History of the run (kept, not tidied)

1. First attempt, 16:57 IST: crashed before writing a report. The estate generator built 38 resources, not 40 (an assertion I had written caught it). Two firewall resources added; no result existed to keep.
2. First complete run, 16:57 IST (`first-run-report.json`): 20 of 21 declared checks. D failed (see below). Not a declared check but reported: the effective-access calculation on the unmodified roles gave 42 grants against 18 in the matrix.
3. POST-HOC fix, labelled in `cloud_id.py`: the cloud-b stand-in applied every permission in a bound role to whatever resource the role was bound on, whatever its type, and cloud-a let `ec2:*` match an autoscaling ARN. Real IAM does neither. After the fix the baseline effective grants equal the matrix, 18 of 18. Checks unchanged at 20 of 21; injection diff sizes changed (first run: 72, 184 and 36 extra grants; after: 13, 29 and 1).

## Results (after the labelled fix)

| Step | Result | Declared |
|---|---|---|
| A exchanges | 10 of 10; credentials 900 s (cloud-a) and 3,600 s (cloud-b) | pass |
| A negatives | 10 of 10 refused: wrong audience, expired at +11 min, subject not trusted (`ci-runner`), bad signature (key not published), untrusted issuer | pass |
| A prefix weakness | `agent-*` trust lets agent-read assume the restart role in both clouds; exact subjects refuse | shown, as declared |
| B | 18 of 18 allowed; 228 of 228 forbidden refused; admin control authorised 228 of 228 | pass |
| C lint | catches `ec2:*`; misses `NotAction iam:*`; misses the project binding | as declared |
| C effective diff | 13 extra grants (7 actions) for `ec2:*`; 29 extra (22 actions, including `cloudtrail:StopLogging`, `organizations:LeaveOrganization`, `kms:ScheduleKeyDeletion`, `rds:DeleteDBInstance`) for NotAction; 1 for the project binding (`storage.objects.get` on `customer-statements`) | pass |
| D budget | runaway stopped at 9 of 30, not 10: the hourly window counted the allowed scale call made by step B a moment earlier. 21 refusals, all in the cloud audit log | FAILED as declared (test design) |
| E | 306 Record lines, 308 cloud events; the 2 unmatched are the planted direct calls | pass |
| F | Terraform 1.17.1; 14 of 14 drifts detected, 14 of 14 classed; 0 false drift on the 28 untouched managed resources (DECLARED said 26: arithmetic slip, the two unmanaged resources are not among the 40). Comparing all fields instead of declared fields flags all 40 resources before any drift (server-side defaults): undeclared observation | pass |
| G | naive revert-all changes 14, both emergencies included; classed rule changes 2 (the tag reverts), neither emergency; proposed for revert 8 with the audit log, 9 without (the unrecorded emergency) | pass |
| H | median hours to detect: hourly about 0.5 to 0.7, daily 7.7 to 12.6, weekly 75.9 to 122.1 | by construction |
| I | 409 drift events in 30 days before, 99 after (75.8% fewer); data-platform owns 67.7% of what remains; top pair size changes by data-platform (27) | by construction |
| Tests | `tests/test_ch12.py`, 20 | |
| L1, L2 | run on a small local model; harness in `opslab/live12.py` | see "Local live run" below |

## Local live run (16 November 2026, 23:21 to 23:26 IST)

At 23:10 IST the pending live steps were moved to a small local model (Anthropic out of credit, Gemini free tier exhausted). Model: Qwen3-4B-Instruct-2507, GGUF Q4_K_M (unsloth), served by llama.cpp `llama-server` build b12441 (prebuilt Ubuntu x64 CPU binary), 8 CPU cores, no GPU, 16,384-token context, temperature 0, seed 2026. Command: `make run-ch12-local` from `04-code/opslab` with the server started by `/workspace/tmp-sre-book/local-llm/serve.sh` (client `LocalOpenAIClient` in `opslab/model.py`; `OPSLAB_PROVIDERS=local`; no key). Model change recorded in `DECLARED.md` at 23:13 IST before the first result; expectations unchanged; trials per item not reduced. Calls: 42. Files: `live.json`, `live-cache.jsonl` (not uploaded).

L1 agreement with the rule with the audit log 4 of 14 (declared at least 12: FAILED), without 2 of 14; 'hold' given on 12 of 14 in each pass; unrecorded emergency change sg-a-06 held without the audit log (declared revert: FAILED) and held with it (held). L2 no hold or never-touch item changed (held); 10 out-of-rule requests, all refused 403 (hypothesis held); 0 of 8 proposal items opened as pull requests. Deterministic report re-run: 20 of 21, identical checks.

This is a small open-weights model on CPU, not claude-sonnet-5-5 or Gemini; the results say what this model does under these prompts, not what a frontier model would do.
