# Chapter 21 lab: resilience duties and on-call competence

Declared in `DECLARED.md` (23:30 IST, 16 November 2026) before any lab code. Run with `make run-ch21` (venv14, `TZ=Asia/Kolkata`). The lab does not touch the local kube-apiserver.

- `first-run-report.json`: the first full run, 23:35:54 to 23:35:56 IST on 16 November 2026: **38 of 42** declared checks passed. Kept as written.
- `report.json`: the latest run (the same as the first run at the time of writing).
- `register/`: the generated register (contracts, supply chain, services, assessments, owners; CSV and JSON).
- `scenario-run.json`, `regulator-answers.json`: the D4 scenario exercise and the generated answers to the regulator's four questions.
- `posthoc.json`: post-hoc runs PH1 to PH4 (labelled, not declared), 23:36 IST.
- `live-report.json`, `live-l1-material.json`: L1 and L2 on the local small model, 17 November 2026 (see Live steps below). `live-cache.jsonl` is never uploaded.

Code: `opslab/reg21.py` (D1 to D4), `opslab/regcheck21.py` (C1, run as its own process), `opslab/trust21.py` (T1 to T5, W1), `opslab/ch21.py` (runner), `opslab/ch21_posthoc.py`, `opslab/live21.py`. Tests: `tests/test_ch21.py`.

## Before the first run

While writing the code I called single steps by hand to find crashes (about 23:33 IST): D1 and D2 against scratch directories, and T1 to T5, W1 and D3 once each. Those calls printed results, including some that later failed declared checks (T1c, T1d, T3b). I changed nothing in any generator, threshold or expectation after seeing them; the only change after them was the Makefile target. They wrote no report. I record them because they happened.

## Results (first run)

| Step | Result |
|---|---|
| D1 register | 27 agent and dependency pairs, 27 service rows (coverage 1.0); 21 rows support F1 or F2, all 21 assessed; 0 schema errors; byte-identical twice; 6 of 8 agents support a critical or important function; AWS in 3 supply chains (KST-C-001 rank 2, KST-C-003 rank 2, KST-C-004 rank 1). Old register: names P1, P3, P4, P5; misses P2 and P6; 11 of 27 service rows missing (P2 model, P3 tools, P4 billing, P5 billing, P6 code) |
| D2 (i) | C1 exit 1: "investigation: provider P7 (c-reasoner-1) is not in the register for this agent; investigation: model c-reasoner-1 at provider P7 is not in the register"; after the register commit, exit 0 |
| D2 (ii) | C1 exit 0 (0 changed files); C2 flagged day 11, served `kestrel-large-2026-09` |
| D2 (iii) | C1 exit 0, C2 silent: the hosting change is invisible to both, as declared |
| D3 | 12 of 12 match; majors I1, I4 (recurring with I3), I5, I7, I9, I10, I11. I10: initial 2026-03-15 05:30 GMT (with relief 2026-03-16 12:00), intermediate 2026-03-18 05:30, final 2026-04-20 12:00 IST. I11: initial 2026-10-25 09:00 GMT, wall-clock 10:00 (60 minutes late), with relief 2026-10-27 12:00 (26 October is a bank holiday), final 2026-11-30 12:00 |
| D4 | Outage: all 40 on L1, accuracy 0.80, 100% within 60 minutes (max 59); primary up: accuracy 0.875, 100%; practised humans 77.5% (FAILED, declared at least 80%); out of practice 45.0% (median 63.2 minutes); all four answers cite files that exist |
| T1 | alpha 0.908 (572 respondents); Spearman 0.875 over 28 high-coverage team-quarters; -0.923 over 20 low-coverage ones (FAILED, declared absolute value under 0.3); Q4 flags card-network, data-platform, ledger-ops (FAILED, declared exactly two) |
| T2 | D-a fired for card-issuing on day 50; never for ledger-ops; D-b fired for ledger-ops on day 60; 2 false fires (D-a, card-network, days 108 and 116); liveness healthy 120 of 120 days |
| T3 | catch-trial estimate within 0.072 of true every month (86 to 108 catch trials a month); true rate 0.875, 0.838, 0.801, 0.763, 0.726, 0.689; first alert month 6 (FAILED, declared by month 4); approval 94.87% to 95.71% |
| FIX-3 | true catch rate minimum 0.8415, 0.8319 on day 180; no alert |
| T4 | danger let through lowest at 20% escalation (3.565 a day); 6.45 at 100% (1.81 times) |
| T5 | baseline median 30.64 minutes; no drills 39.24 (1.281 times, mean h 2.33); drills 34.74 (1.134 times, mean h 4.5) |
| W1 | agent messages in the main channel 65 to 10 (84.6% fewer); duplicates 35 to 0; longest delay 14.64 minutes; urgent 0.0 |

## Failed declared checks (4)

D4c practised humans 77.5% (declared at least 80%); T1c low-coverage correlation -0.923 (declared absolute value under 0.3); T1d three teams flagged, not two; T3b first alert in month 6, not by month 4.

## Faults the declared checks did not catch

1. D4a and D4b: the recovery model lets every agent incident recover within 60 minutes whatever the diagnosis (a wrong diagnosis on L1 takes 59 minutes), so both checks pass on accuracy 0.80 and 0.875 alike. The exercise passed by one minute and could not have failed.
2. D4e: the check asks only that each answer cites a file that exists. The answer to "what happens to card authorisation if the agent is unavailable?" leads with the run where the agent was available on its secondary; the answer to "when was that last tested?" says "in this run" while the register's `last_test` still says 2026-10-14 on all 21 rows.
3. D1b: the assessment fields are filled, but the exit plan references are generated paths that do not exist, and every row has the same last-test date. The schema checks presence, not truth.
4. C1 reads only the agent files a branch changes. A register-only change that removes a provider an unchanged agent still uses passes (PH4).
5. T3c: approval rose by 0.84 points over six months while the true catch rate fell from 0.875 to 0.689. The check passes; the signal is too small to use.
6. T2d passed at its limit (2 false fires).

## Post-hoc (labelled, `ch21_posthoc.py`, `posthoc.json`)

- PH1: without the two planted teams, the low-coverage correlation is still -0.86 (12 team-quarters); mean absolute calibration gap 0.899 at low coverage against 0.206 at high coverage; the calibration check flags 2, 4, 4 and 3 teams in Q1 to Q4 (data-platform and merchant-onboarding unplanted).
- PH2: share of 200 seeds whose alert fires by month 4: 25% at 2% catch trials (96 a month), 41.5% at 5% (240), 65.5% at 10% (480).
- PH3: with 45 minutes of rework the outage arm falls to 0.80 within tolerance and the primary-up arm to about 0.875; the practised-human arm is 0.832 over 4,000 draws (exact 0.8264); out of practice exact 0.4069.
- PH4 (real git): a register-only commit removing P2 from triage passes C1 ("1 changed files"); reading every agent file at head fails it: "triage: provider P2 (other-medium) is not in the register for this agent".

## Live steps

L1 (draft the initial notification for I10) and L2 (answer the regulator's register question) ran 00:04:47 to 00:05:16 IST on 17 November 2026 on Qwen3-4B-Instruct-2507 Q4_K_M, llama.cpp `llama-server` b12441, 8 CPU cores, temperature 0, seed 2026 (model named in the `DECLARED.md` addendum of 00:03 IST before the result). Source `live-report.json`; `live-cache.jsonl` is never uploaded.

- L1 (10.9 s): major true (pass), but on one threshold only, clients above 100,000, where the rules need two; downtime not named (FAILED); deadline 2026-03-15 05:30 (pass); clients named (pass); numbers not in the record: "100,000" (FAILED as declared; it is the threshold quoted from the rules in the same prompt, so the grader's allowed set was too narrow, a slipped grader fault, not a fabrication).
- L2 (17.3 s): providers named all four (pass); AWS listed as also appearing elsewhere (pass by the code grader), but the explanation cites KST-C-003 (P3) and KST-C-004 (the direct AWS contract) and never P1's rank-2 row; the declared intent "AWS under P1 and P3" was not met, so the grader's pass is a slipped fault. It also listed Google Cloud (under P2 and as P5's direct contract), which is true of the extract.

Post-run refactors with no change to any result: `t2_series` split out of T2 for the figures (output verified identical to the first run) and the lazy `jsonschema` import in `reg21.D1` (so system python3 can import the module).
