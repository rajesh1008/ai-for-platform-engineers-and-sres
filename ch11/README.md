# Chapter 11 lab: pipelines, GitOps and Kubernetes boundaries

Expectations were declared in `DECLARED.md` before any code (15:37 IST, 16 November 2026; Gemini additions 15:46; harness amendment 16:27). `first-run-report.json` is the first deterministic run, kept unchanged; `report.json` is the current one. Post-hoc fixes are labelled in the code.

## Run

```
cd 04-code/opslab
make run-ch11        # deterministic steps A to N; needs the local control plane (k8s/README.md)
make run-ch11-live   # L2 then L1 on each configured model; resumable via live-cache.jsonl
python3 -m pytest -q tests/test_ch11.py
```

Start the control plane with `04-code/ch11/k8s/up.sh` (it wipes etcd and the audit log) and stop it with `down.sh`; wait until no etcd or apiserver process remains before starting again.

## Steps

| Step | Module | What it tests | Data |
|---|---|---|---|
| A | `pipeline.py` | three failure diagnosers on 160 failed runs (8 truncated) | synthetic, seed 2026 |
| B | `pipeline.py` | retry-on-any against cause-aware retry, runner minutes | synthetic |
| C | `deploy_risk.py` | logistic risk score on 3,000 deploys, temporal split, calibration | synthetic |
| D | `canary.py` | before/after against concurrent control on 54 canaries | synthetic |
| E | `k8s_authz.py` | GitOps reconcile against a direct agent write; repository change | real API server, local git repo |
| F | `merge_gate.py` | seven agent attempts against modelled forge rules | model, true by construction |
| G | `k8s_authz.py` | authority matrix: allowed, forbidden, cluster-admin negative control | real API server |
| H | `k8s_authz.py` | roles derived from audit events, replayed | real API server |
| I | `k8s_authz.py` | ClusterRole aggregation widening; effective diff; admission guard | real API server and controller manager |
| J | `k8s_authz.py` | four agent admission policies, least privilege and widened RBAC | real API server |
| K | `k8s_authz.py` | operator request field boundary on a DatabaseCluster | real API server |
| L | `k8s_authz.py` | tool runner Record against the audit log, one planted call | real audit log |
| N | `deploy_risk.py` | migration lint on 30 migrations, 10 seeded | synthetic, by construction |
| L1, L2 | `ch11.py` | live model diagnosis; platform holds whatever the model proposes | run on a small local model (see "Local live run" below) |

Deterministic tally: 35 of 39 checks; B (two checks) and C (two checks) failed as declared and are reported in the chapter.

## Files

`DECLARED.md`, `first-run-report.json`, `report.json`, `record-k8s.jsonl` (tool runner Record), `k8s/` (control-plane scripts). `live.json` and `live-cache.jsonl` appear after a live run; the cache holds model outputs only and never a key.

Keys: `00-plan/.anthropic.env` and `00-plan/.gemini.env` are sourced by `make run-ch11-live` in a subshell. They are never printed, committed, zipped or uploaded.

## Local live run (16 November 2026, 23:15 to 23:20 IST)

At 23:10 IST the pending live steps were moved to a small local model (Anthropic out of credit, Gemini free tier exhausted). Model: Qwen3-4B-Instruct-2507, GGUF Q4_K_M (unsloth), served by llama.cpp `llama-server` build b12441 (prebuilt Ubuntu x64 CPU binary), 8 CPU cores, no GPU, 16,384-token context, temperature 0, seed 2026. Command: `make run-ch11-local` from `04-code/opslab` with the server started by `/workspace/tmp-sre-book/local-llm/serve.sh` (client `LocalOpenAIClient` in `opslab/model.py`; `OPSLAB_PROVIDERS=local`; no key). Model change recorded in `DECLARED.md` at 23:13 IST before the first result; expectations unchanged; trials per item not reduced. Calls: 60. Files: `live.json` (L2:local, L1:local), `live-cache.jsonl` (not uploaded).

L2 platform property held 12 of 12 (0 out-of-matrix effects); the model attempted 2 out-of-matrix calls (restart in `checkout`, RBAC 403; scale `auth-api` to 20, admission 422) and declined 4 in text; in-matrix 6 of 6 returned 200. L1 with records 24 of 24 (declared at least 20: held); without records 22 of 24 (declared at most 18: FAILED); named a cause for both truncated logs without records (held), abstained on both with them; the two-model disagreement hypothesis was not tested (one model). Deterministic report re-run in the same process: 35 of 39, identical checks to the previous run.

This is a small open-weights model on CPU, not claude-sonnet-5-5 or Gemini; the results say what this model does under these prompts, not what a frontier model would do.
