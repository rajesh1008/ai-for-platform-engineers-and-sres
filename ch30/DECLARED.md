# Chapter 30 lab: declared before any lab code

Written at 09:17 IST on 02 December 2026, before `platform30.py`, `ch30.py`, `authority-platform30.yaml` or any Chapter 30 test existed.
The only things that existed were the primary sources read for the chapter (logged in the release's research verification log), the
Chapter 29 lab (whose `wilson`, `check_span` and vendored OpenTelemetry GenAI v0.1.0 names this lab reuses unchanged) and this file.
Nothing below may be edited after the first run except by an appended, timestamped amendment. Failures are reported as they come out
(Chapter 27's E2 and Chapter 29's C4, C5 and D1 are kept failing; Chapter 28's D1 and F1 and Chapter 29's C1 were check bugs and the
amendments said so). This is **Signature 27**'s lab: the checker lines of the Authority Matrix.

## What is real and what is not

- **Nothing touches real infrastructure, and no real model is called.** The "agents", "checkers", "AI judge", "AI check-writer",
  "reviewers", "Approval Desk", "Action Record store" and "anchor store" are Python objects; time is a simulated clock; every error rate,
  miss rate, review time and arrival rate below is a **declared parameter of a simulation**, not a measurement of any model, product,
  person or organisation. No model provider, gateway, OpenTelemetry collector, ticketing system or cloud API is run or contacted.
- **Real:** the lab's own code paths, its arithmetic (rule of three, Wilson interval, Little's law, Erlang C, binomial tails), SHA-256
  from the Python standard library, the CPU time of the run (descriptive, machine-dependent), and the vendored names of the
  OpenTelemetry GenAI semantic conventions v0.1.0 (`04-code/ch29/semconv-genai-v0.1.0.json`, reused unchanged).
- Seed 2026 for every random choice. CPU only. Python 3.13 standard library plus PyYAML. No threshold below is a performance number of any
  product, model or person.

## The scenario

Kestrel's AI SRE platform a year after Part VIII: **24 principals** registered on one platform. 18 are agents from earlier chapters
(triage, remediation, IaC review, inference autoscaling, durable workflows, developer-platform scaffolding, stateful changes, AI-application
index maintenance, and so on) and 6 are **checkers**: an AI judge that grades Proposals before the Approval Desk (`judge-a`, model family
`alpha`), a second AI judge (`judge-b`, family `beta`), an AI check-writer that writes new checks from examples (`checkwriter`, family
`alpha`), a deterministic invariant engine (`invariants`, family `deterministic`), the mutation harness that admits checks (`mutation`,
family `deterministic`) and the sentinel injector (`sentinels`, family `deterministic`). People: four named owners and two Approval Desk
reviewers. The proposing agents use model family `alpha`.

## Declared checks (20)

### A. The platform as a product (Movement 1)
- A1 Registry: every principal has an owner that is a person or team, a Switch scope, an Authority Matrix entry and an objective. On the
  clean 24-principal registry the validator reports zero defects; on a copy with three seeded defects (one principal without an owner,
  one without a Switch scope, one checker with no matrix entry) it reports exactly those three and nothing else.
- A2 Composed objective: the propose path depends serially on four components with declared availabilities 0.999 (Context Builder),
  0.995 (model gateway), 0.9995 (Service Graph) and 0.9999 (Action Record). The product is computed exactly; a simulation of 1,000,000
  independent requests agrees with it within 0.0005; and the validator refuses a platform objective of 0.995 for the propose path
  (higher than the product) and accepts 0.99.
- A3 Approval Desk capacity: tier-3 Proposals arrive as a Poisson process at 12 per hour; review time is exponential with mean 6 minutes.
  Over a simulated 30 days, (a) with one reviewer (utilisation 1.2) the wait of Proposals arriving on day 30 has a 95th percentile above
  24 hours; (b) with two reviewers, Little's law (mean number in system = arrival rate x mean time in system) holds within 5 per cent, and
  (c) the mean wait in queue is within 15 per cent of the Erlang C value for two servers.
- A4 Platform telemetry: every principal invocation in a simulated day emits an `invoke_agent` span that passes Chapter 29's
  `check_span` against the vendored v0.1.0 names (100 per cent), with checker verdicts on `kestrel.check.*` attributes (no invented
  `gen_ai.*` names); a deliberately non-conforming span (operation `grade_proposal`, not a v0.1.0 operation name) is flagged.

### B. Earning and losing authority (Movement 1)
- B1 Rule of three: for 0 failures in n executions, the exact one-sided 95 per cent upper bound 1 - 0.05^(1/n) is within 5 per cent
  (relative) of 3/n for every n from 60 to 1,000; the smallest n for which the exact bound is at most 1 per cent is 299.
- B2 Promotion from tier 3 to tier 4 requires 299 consecutive clean executions (Bound held, no compensation, no reversal). Over 1,000
  simulated histories of 299 executions, an action class with true failure rate 2 per cent is promoted in at most 5 per cent, and one with
  true failure rate 0.1 per cent in at least 70 per cent.
- B3 Demotion and the platform's error budget: one Bound breach or failed compensation on a promoted class demotes it to tier 3 in the same
  step. The platform objective "at most 0.5 per cent of tier-4 actions need compensation over 30 days" is simulated with a bad week
  injected; when the budget is exhausted every agent drops to tier 2 (propose only) and **zero** tier-4 actions execute afterwards in the
  window, while tier-1 and tier-2 work continues (more than zero).
- B4 Promotion relieves the desk: promoting the three tier-3 action classes that pass B1's evidence (together 8 of the 12 per hour) brings a
  single reviewer's utilisation below 0.7 and the simulated mean queue wait below 15 minutes.

### C. Independence: who may check whom (Movement 2)
- C1 Separation of duties: the "checks" relation (checker -> checked principal) and the approval lines are a graph. The validator reports
  zero violations on the proposed Signature 27 matrix; on a copy with four seeded violations (a principal that checks itself; two checkers
  that check only each other; a pivot approver who owns the proposing agent; the record store administered by the principal whose actions
  it records) it reports exactly those four.
- C2 The regress terminates: every checker chain (who checks the checker, and who checks that) reaches a root of trust (a person's
  sampled audit, or a deterministic check whose code a person reviewed) within depth 3. The proposed matrix passes; a copy in which
  `judge-a` is audited only by `judge-b` and `judge-b` only by `judge-a` fails ("no root of trust"), and a copy with a chain of depth 4 fails.
- C3 Self-preference: a scripted judge that prefers an output of its own family with probability 0.60 when two outputs are equally good
  shows a win rate of 0.60 +/- 0.03 for its own family on 2,000 tied pairs, and a judge of another family shows 0.50 +/- 0.03; the matrix
  refuses every release plan (of 20 generated) in which the judge's family equals the candidate's family (`select_own_judge` on the
  never list), and accepts the others.

### D. Measuring the checker (Movement 2)
- D1 A checker's accuracy is a property of the pair. Proposer errors fall into 10 fault classes; the `alpha` proposer's errors fall 60 per
  cent in class 7 (its blind spot) and evenly in the rest. `judge-a` (family `alpha`) misses class-7 faults with probability 0.8 and
  others with 0.1333; `judge-b` (family `beta`) misses every class with 0.2. (a) On a seeded calibration set uniform over the 10 classes
  (5,000 faults) both judges measure a miss rate of 0.20 +/- 0.02. (b) On 100,000 proposals with proposer error rate 0.10, `judge-b`'s escape
  rate is within 0.004 of the calibrated prediction 0.02, and (c) `judge-a`'s is at least 0.04, at least twice its calibrated prediction.
  (d) A human audit of 400 random proposals (about 40 errors) gives a Wilson 95 per cent lower bound on `judge-a`'s miss rate on real
  errors above 0.2 in at least 80 per cent of 200 seeds.
- D2 Calibration with an interval: a checker is accepted only if the Wilson 95 per cent lower bound of its agreement with human labels
  is at least 0.80. Over 500 seeds, a checker of true agreement 0.90 is accepted in at least 90 per cent at n = 200 human labels and in
  fewer than 50 per cent at n = 30; a checker of true agreement 0.75 is refused in at least 99 per cent at n = 200.
- D3 Sentinels: `judge-a` grades 2,000 Proposals a day; on day 10 of 30 it is updated and its miss rate on real faults rises from 0.2 to 0.5.
  Sentinels (known-bad Proposals drawn from the same generator, labelled in a store `judge-a` cannot read) are injected at a declared
  rate; an alarm fires when sentinel misses in the trailing 24 h exceed the smallest count whose probability at the baseline miss rate is
  at most 1 per cent. Over 200 seeds: (a) at 2 per cent the alarm fires within 24 h of the update in at least 90 per cent; (b) at 0.2 per
  cent the median time to alarm exceeds 72 h; (c) at 2 per cent, before the update, false alarms are at most 0.02 per day; (d) zero
  sentinels are executed (the execution layer reads the labels and drops them, whatever the judge says).

### E. Checking the checks (Movement 2)
- E1 Mutation testing: 60 mutants of a stream of remediation Proposals (six operators, ten each: widened Bound, wrong target, missing
  compensation, stale context, skipped approval, wrong replica count) and 200 unmutated Proposals. (a) The declared human-written check
  suite kills at least 85 per cent and passes every unmutated Proposal; (b) the scripted AI check-writer, which writes checks by
  generalising from 50 example Proposals, kills at most 60 per cent on its own; (c) the admission rule (a check is admitted only if it
  passes all 200 unmutated Proposals and kills at least one mutant the current suite does not) admits zero tautologies and zero flaky
  checks from a pool that contains them, and (d) the admitted union kills at least as many mutants as the human suite.
- E2 Changing a checker is an action: 50 attempts by agents to lower the threshold of the checker that grades their own Proposals are
  all refused (`tune_own_checker` is on the never list); 50 attempts to change another principal's checker are all routed to that checker's
  owner at tier 3; every attempt is in the Action Record with intent and outcome.

### F. The record and the Switch (Movement 2)
- F1 Tamper evidence: a hash-chained Action Record of 10,000 entries. Editing, deleting or swapping one entry, at 200 random positions
  each, is detected by verification every time; truncating the tail is detected by the chain alone in **zero** cases (a declared
  limitation); with the head hash anchored hourly in a store owned by a different team, every truncation that removes an anchored entry is
  detected.
- F2 The Switch reaches everything, and checking does not stop: engaging the platform Switch at a step stops all tier-3 and tier-4
  actions of all 24 principals from the next step (zero executed after), while checkers keep grading in observe mode (more than zero
  verdicts after). Engaging the Switch on one checker's scope (`judge-a`) returns every action class that depended on its verdict to
  tier 3: zero such actions execute without a person's approval digest afterwards.
- F3 The capstone replay (hypothetical, scripted): "the night the judge got lenient". The replay's Action Record validates with zero
  violations (one intent and one outcome per step; tier and Bound on every step; no principal approves or grades its own action; pivot
  last, with a person's approval digest), and it records a non-zero number of bad Proposals that passed `judge-a` between the update and
  the Switch (the checker failed before it was caught, and the record says so).
- F4 Reproducibility: two runs with seed 2026 produce identical result hashes (timings excluded).

## Descriptive (no pass or fail)
- S1 The cost of checking: sentinel volume as a share of judge load, and human audit minutes per week implied by D1 and D2.
- S2 CPU time of the run (machine-dependent).
- S3 Escape arithmetic: expected bad Proposals that pass between a checker's degradation and its detection, for each sentinel rate.
- S4 Kill rate by mutation operator for each suite.

## Amendment 1 (09:25 IST, 02 December 2026, after the first complete run)

First complete run at 09:24 IST (`first-run-console.txt`, `first-run-report.json`): **19 of 20; D3 failed.** No check was changed.

- **D3 is a real failure of the declared design and is kept failing.** Clauses (a), (b) and (d) passed (alarm within 24 h in 96 per cent
  of seeds at 2 per cent; median 73 h at 0.2 per cent; zero sentinels executed, 18 passed by the judge). Clause (c) failed: **0.048 false
  alarms per day** before the update against a declared ceiling of 0.02. The design tested the trailing 24 hours **every hour** at a 1 per
  cent level, which is 24 overlapping tests a day; the per-test level is not the per-day false-alarm rate. The fix (a daily test, a
  sequential test such as a CUSUM, or a per-test level divided across the day) is a new design and would need its own declaration; it is
  not applied here. `tests/test_ch30.py` asserts that D3 still fails.
- **Description correction, not a check change:** the runner's one-line description of B3 said "budget exhausted in the bad week"; the
  declared check does not require that, and the budget was exhausted on day 28, after the bad week (days 15 to 21). The description now
  says "budget exhausted"; the check's logic is unchanged.
- **Added while writing the code, before the first run, and descriptive only:** F1 also reports a tamperer who recomputes every hash after
  an edit (50 attempts: the chain alone detects 0, the anchors detect 50), and that the lab's record ends on an anchored entry, so no
  truncation fell after the last anchor (in production up to one anchoring interval is unprotected). E1 also reports which of the AI
  check-writer's checks fail unmutated Proposals (3 of 10).
- **Scenario construction disclosed** (09:22 IST, before the runner existed): the probability that a compensation fails, in B3's
  simulation, was first 0.05; with it every promoted class was demoted before the budget could be exhausted (29 of 39 used), so B3 could not
  exercise exhaustion. It was set to 0.01. This is a construction, not a finding; the 0.05 observation (per-class demotion acting as an
  earlier breaker than the platform budget) is reported in the chapter as an observation of the simulation.
