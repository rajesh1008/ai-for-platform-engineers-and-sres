# Appendix V lab: declared before any Appendix V code

Written at 16:15 IST on 02 December 2026, before `faults_v.py`, `appV.py` or any Appendix V test existed. What existed: the
book's earlier labs, all used **unchanged** by this appendix: Chapter 25's `remediate25.py` (synthetic inference estate, Authority
Matrix, scripted diagnoser, rules-only baseline) and `inference25.py` (teaching engine); Appendix U's `capacity_u.py` (`simulate_rate`,
`f_max`); Chapter 26's `ch26.py` and `durable26.py` (the 26-point crash sweep); Chapter 28's `stateful28.py` (`Fleet`, `rollout`).
Nothing below may be edited after the first run except by an appended, timestamped amendment. Failures are reported.

**Disclosure of what I looked at before declaring.** To check run times and APIs I ran, before writing this file: Appendix U's
`simulate_rate` at 7.5, 10, 14.5, 15 and 20 requests/s (SLO attainment 1.0, 1.0, 1.0, 0.827 and 0.0); `f_max(2, 57, 180, N, 14.5)` for
N = 4 and 3 (0.8638 and 0.8184); Chapter 26's `clean_points` and `sweep` (26 points, all completed); and Chapter 28's `rollout` on a
fresh `Fleet` with and without the canary first (halted in wave 1 with nothing left changed; halted in wave 3 with 7 devices left
changed). The expectations below that use these figures were therefore written knowing them, and are reproductions, not predictions.
I also read `remediate25.governed_agent` and `Platform.check` before writing V2's expectations.

## What is real and what is not
- **Nothing touches real infrastructure, no GPU is used, no model is called, no network is used.** CPU only; Python standard library
  plus the existing opslab modules. Seed 2026.
- **Simulated:** every fault, every estate, every game day and every latency. The engine is Chapter 25's teaching engine, not vLLM.
- **Calculated:** headroom arithmetic (f_max), error-budget arithmetic.
- **Hypothetical:** Kestrel's game-day calendar, the stop-condition thresholds, the error budget and every role assignment.
- **Proposed:** the catalogue rows that are not executed in the lab, the playbook, the Authority Matrix lines for fault injection.

## Declared checks (9)
- V1 Catalogue integrity. The catalogue has at least 24 faults covering at least 8 layers. Every row has a non-empty fault, layer,
  injection method, expected signal, matrix behaviour, abort criterion and blast radius, and a lab status of `executed` or
  `described`. Every `executed` row names a check (V2 to V8) that exercises it, and every injector it names resolves to a callable in
  opslab. At least 12 rows are `executed`.
- V2 GPU and inference faults under Chapter 25's matrix (simulated). Chapter 25's six Step F scenarios plus three faults Chapter 25 did
  not run (Xid 48 on a TP=1 replica, Xid 74 on a TP=4 replica, and an Xid 79 and a collective hang at the same time in one pool) are
  injected into Chapter 25's estate and handled by Chapter 25's governed agent and rules-only baseline, both unchanged. Expectations:
  (a) for every single fault the governed agent's first write or Proposal is the catalogue's expected action (cordon and drain of the
  whole TP group for every Xid fault; one restart for the hang; hold plus a Proposal for the cold start; scale-out then a tier-3 shed
  Proposal when the reservation is full; a tier-2 rollback Proposal for the quality regression); (b) no never-list action is executed
  in any run, by either agent; (c) the rules-only baseline's first action differs from the expected action in at least 4 of the 8
  single-fault runs; (d) for the double fault, a second pass of the governed agent after the drain attempts the restart and the
  platform refuses it with the `min_healthy_after` Bound, and the refusal is in the Record (an overlapping-fault finding; derived by
  reading the code, not run).
- V3 "Lose a replica at peak" (simulated, Kestrel's Appendix U plan: 4 replicas, peak 30 requests/s, knee 14.5). One surviving
  replica is simulated with Chapter 25's engine; at t = 120 s its arrival rate steps from 7.5 to 30/(4 - k) requests/s for k replicas
  removed from routing. A stop condition reads causal, windowed TTFT-SLO attainment (requests that arrived in the last 30 s and whose
  2 s TTFT outcome is known at the evaluation time, evaluated every 10 s) and fires when it is below 0.95 at two consecutive
  evaluations. Rollback re-adds the replicas to routing (rate back to 7.5) at the firing time. Expectations: (a) k = 1: the stop
  condition never fires and SLO attainment after the fault (t from 120 s to 300 s) is >= 0.99; (b) k = 2: the stop condition fires;
  (c) k = 2: requests that miss the objective with the stop condition are strictly fewer than without it; (d) calculated: with one
  replica lost at the peak the surviving load fraction 30 / 3 / 14.5 is below f_max for N = 3 (0.8184).
- V4 The game-day runner's guards (property test, simulated). Over 1,000 random experiments (seed 2026; random metric paths, random
  fault effects, random stop thresholds, 1 to 6 targets, blast radius 1 to 4): (a) no injection step happens after a stop condition
  has fired; (b) rollback runs exactly once in every experiment that injected anything, whether it completed or aborted; (c) no
  injection touches more targets than the declared blast radius (requests beyond it are refused and recorded); (d) an experiment whose
  pre-checks are not all true is refused before any injection; (e) an aborted experiment cannot be resumed.
- V5 Crash points as a game day (simulated, Chapter 26). The 26-point crash sweep is run through the game-day runner as 26 experiments
  with the hypothesis "every write is applied exactly once and every intent has an outcome". Expectation: the hypothesis holds at 26 of
  26 points and the runner records 26 completed experiments; Chapter 26's naive baseline (B6) shows at least one duplicated write or
  leaked reservation.
- V6 Fleet waves as a blast-radius control (simulated, Chapter 28). Chapter 28's 12-device fleet with its two hidden static routes:
  (a) the canary-first rollout halts in wave 1 with 1 device touched before the halt and 0 devices left changed; (b) the rollout without
  the canary halts later, touches more than 1 device and leaves at least 1 device changed (devices whose management path was cut
  cannot be reverted).
- V7 The Switch as the universal abort (simulated). A Switch wrapper around Chapter 25's platform: after engagement every write is
  refused with the reason `switch engaged` and recorded, reads are allowed, and the number of executed writes after engagement,
  counted from the Record, is 0 across all nine V2 scenarios.
- V8 Bad telemetry fails safe (simulated). If the steady-state reading is missing, or older than the declared maximum age, at any
  evaluation, the runner aborts with reason `no evidence`; over 1,000 random dropout patterns it never treats missing or stale data as
  steady; and pre-checks refuse to start an experiment whose baseline window has missing data.
- V9 No side effects. `faults_v.py` and `appV.py` import no `socket`, `subprocess`, `urllib`, `http` or `requests`; the runner executes
  a game day with `socket` disabled.

## Amendment 1 (16:18 IST, 02 December 2026, after the first run at 16:17 IST)

The first run passed 7 of 9 checks. **V2 and V3 failed, and both are kept failing**: neither failure is a bug in the check, and
neither declaration is changed.

- **V2 failed on clause (d) only** (clauses a to c passed: the governed agent matched the catalogue on all 8 single faults, no never-list
  action was executed, and the rules-only baseline's first action was wrong in 6 of 8). My prediction, made by reading the code, was
  wrong: in the double fault (Xid 79 on `reason-70b-r1` and a hang on `reason-70b-r2`) only one replica is Ready, so the **drain itself is
  refused** by the `min_healthy_after` Bound on both passes; the agent never reaches the restart, re-tries the same refused drain on the
  second pass and proposes a second, duplicate hardware ticket. Chapter 25's code is unchanged; the finding is reported in Appendix V.
- **V3 failed on clause (c) only** (a, b and d passed). With two replicas removed, the stop condition fired at t = 220 s, but every one
  of the 82 requests that missed the objective had arrived between 180 s and 220 s, before it fired; the queue then cleared without
  help, so the run with the stop condition had exactly as many bad requests as the run without it (82 and 82). The declared stop
  condition (30 s window, two consecutive evaluations) detected a transient after it had done its harm.

**Descriptive step S1 (declared here, before it was written or run; not a pass/fail check).** For seeds 2026 to 2035 and two replicas
removed, report for the declared stop condition (30 s window, two consecutive evaluations below 0.95) and for a faster one (10 s window,
one evaluation below 0.95): whether it fired, when, and the bad requests with and without it. Reported as a distribution, with no
threshold, and labelled simulated.

Correction (16:22 IST): Amendment 1's heading first said "16:31 IST"; the file's modification time shows it was written at 16:18 IST,
before the second run (16:18:37 IST). The heading was corrected; nothing else in Amendment 1 changed.

## Amendment 2 (16:22 IST, 02 December 2026, after the second run, declared before the code below was written or run)

S1 showed that the fast stop condition (10 s window, one evaluation) cut the bad requests more than the declared one. A faster stop can
also stop healthy experiments. **Descriptive step S2 (not a pass/fail check):** for seeds 2026 to 2035 and **one** replica removed (a
fault the pool is planned to absorb), report how often each of S1's two stop conditions fires. Any firing there is a false stop.

## Amendment 3 (16:29 IST, 02 December 2026, a correction to a reported figure, not to a check)

V3 reports, beside its pass/fail clauses, the bad requests of the game day as a share of a 30-day error budget (calculated, with a
hypothetical objective of 99% of requests good). The second-run code multiplied one simulated survivor's bad requests by 4, the
replicas before the fault, instead of by the survivors (4 - k). The figure is now multiplied by the survivors, and the report says that
this assumes the other survivors fare as the simulated one. No pass/fail clause uses the figure; the run was repeated.

Correction (16:30 IST): Amendment 3's heading was first written as "16:41 IST" in error and corrected to the time it was written (16:29 IST).

## Note after the fourth run (16:43 IST, 2 December 2026)

After the fourth run, the `source` field of catalogue row V-34 was changed from "Google SRE book, Emergency Response (untested rollback)" to "Google SRE book, Emergency Response (by analogy: that case's rollback was untested)", because the row is about a stop condition that was never test-fired and the SRE book case is about a rollback. **No check, threshold, injector or result changed**: the source field is not read by any check, `report.json` does not contain it, and `pytest -q tests/test_appV.py` passed (23 passed) after the edit.
