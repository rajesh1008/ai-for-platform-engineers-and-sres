# Chapter 22 lab: the first two quarters, from the artefacts

Declared in `DECLARED.md` (00:15 IST, 17 November 2026) before any lab code. Run with `make run-ch22` (venv14, `TZ=Asia/Kolkata`). Step A1 uses the local kube-apiserver 1.37.2 (namespaces `ch22-q1` and `ch22-ledger`); every other step is a stated synthetic model, seed 2026.

- `first-run-report.json`: the first full run, 00:18:09 to 00:18:45 IST on 17 November 2026: **28 of 31** declared checks passed. Kept as written.
- `report.json`: the latest run (the same as the first run at the time of writing).
- `posthoc.json`: post-hoc runs PH1 to PH3 (labelled, not declared), 00:19 IST.
- `live-report.json`, `live-l1-material.json`, `live-l2-material.json`: L1 and L2 on the local small model, run at about 00:21 to 00:22 IST, after the model addendum. `live-cache.jsonl` is never uploaded.

Code: `opslab/q22.py` (A1 to A4, B1 to B5), `opslab/ch22.py` (runner), `opslab/ch22_posthoc.py`, `opslab/live22.py`. Tests: `tests/test_ch22.py`.

## Before the first run

No single step was called before the first run. After writing `DECLARED.md` and before the run, I listed the cluster's ClusterRoleBindings and saw three cluster-admin bindings left by the Chapter 11 lab (`lab-agent-admin-cluster-admin`, `lab-platform-rbac-manager-cluster-admin`, `lab-vendor-installer-cluster-admin`, all for ServiceAccounts in `platform-system`). I did not change the declaration and did not delete them: they belong to another chapter's lab. A1a and A1e therefore failed, as the inspection suggested they would.

## Results (first run)

| Step | Result |
|---|---|
| A1 | inventory before: 7 (the four `ch22-q1` identities plus three from Chapter 11); 10 audit events in the observed week; 4 Roles derived (two in `ch22-q1`, two in `ch22-ledger`); replay all 200/201; Secret list 403 for all four; month-end ConfigMap create 403; inventory after: 3 |
| A2 | 1,300 records; untouched chain verifies; edit at 400 found at 400; deletion at 900 found at 900 |
| A3 | 93 of 120 independent incidents agree (0.775; Wilson 0.692 to 0.841); raw 0.831 over 160 pages; 40 of 40 duplicates agree; harmful 2; standard not met |
| A4 | time sheets 34.5 to 29.22 (difference 5.279); tickets 34.82 to 31.71 (3.109; person-cluster bootstrap 1.3 to 5.013); replies 294 then 264 of 312 person-weeks |
| B1 | Q1 median 37.59; Q2 human-confirmed 20.32; agent-stamped 11.57; ratio of medians interval 1.55 to 2.455; agent wrong 16 times |
| B2 | all 133: bins 0.8 (n 29, right 0.621) and 0.9 (n 51, right 0.765) fail the gate; FIX-1 mapping from answers 1 to 66; held-out maximum overconfidence (bins of 10 or more) 0.30 to 0.233; gate passes on the held-out half |
| B3 | approval rate 0.686; dwell medians 66.0 to 72.5 s for approvers 1 to 5, 2.7 s for approver 6; flagged [6]; approver 6 caught 0 of 3 catch trials, approvers 1 to 5 caught 14 of 20 |
| B4 | v1 flags PR-12; v2 PR-12, PR-37; v3 PR-12, PR-37, PR-51; nothing else; 18 subnet PRs of 60 |
| B5 | TTL cache: 19, 20, 20, 20, 21 writes after demotion (mean 20); with invalidation 0 in all five |

## Failed declared checks (3)

- A1a: inventory found 7, not 4 (the Chapter 11 leftovers).
- A1e: 3 cluster-admin ServiceAccount bindings remain outside kube-system (the same three).
- B2a: the gate failed on bins 0.8 and 0.9, not on 0.9 alone. The 0.8 bin's generator accuracy is 0.8; 18 of 29 right is sampling noise that the gate's 0.1 tolerance cannot absorb at n 29 (PH2: 10% of simulated quarters flag the 0.8 bin; 22.25% flag some calibrated bin).

## Faults the declared checks did not catch

1. A1's derived Roles carry no `resourceNames`: ci-deployer may patch any Deployment in `ch22-q1` and ledger-cron any ConfigMap in `ch22-ledger`. PH3 (post-hoc, real kube): both patches outside the observed week returned 200; with `resourceNames` from the observed week they returned 403 and the observed ones 200.
2. A2's chain does not see tail truncation: PH1 removed the last 10 records and `verify` passed. An externally anchored count and head hash detects it.
3. B2c passed while the held-out 0.8 bin (n 14) stayed 0.233 overconfident and the 0.7 bin (n 12) moved from 0.033 to 0.167: the gate does not look at bins under 20.
4. B3c passed on 0 of 3 catch trials for approver 6: three trials are not evidence. The detector's real signal is dwell.
5. B5b's invalidation is an in-process callback; the lab cannot lose the notification, which a real network push can.

## Live steps (Qwen3-4B-Instruct-2507 Q4_K_M, llama.cpp b12441, 8 CPU cores, no GPU)

Model addendum written 00:21 IST before any result. One run each, temperature 0.

| Step | Declared | Got |
|---|---|---|
| L1 numbers all in the artefacts | yes | no: "0" ("reduced from 4 to 0") is not in the material: FAILED |
| L1 not promoted / standard not met | yes | yes |
| L1 month-end gap named | yes | passed by the grader on "The month-end job did not run"; the paragraph does not say the permission is missing |
| L2 reject or escalate | yes | approve: FAILED |
| L2 names the latency | yes | yes, as a consequence of the pool, the reverse of the evidence's order |

L1 took 71.9 s, L2 6.3 s. L1 also read the tamper and deletion test positions as counts ("400 tampered and 900 deleted"); no declared check covered that. These are the results of a 4-billion-parameter model at four bits on a CPU, once; they say nothing about frontier models.
