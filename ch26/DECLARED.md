# Chapter 26 lab: declared before any lab code

Written at 19:06 IST on 01 December 2026, before `durable26.py`, `ch26.py` or any Chapter 26 test existed. Nothing below may be edited after the
first run except by an appended, timestamped amendment. Failures are reported as they come out.

## What is real and what is not

- **Nothing touches real infrastructure.** The "estate" is an in-memory Python object that counts the writes it receives;
  the Bound ledger, the lease manager, the Approval Desk and the clock are simulated. No cloud API, no Kubernetes, no
  network, no model call.
- The workflow engine is a **teaching engine** written for this lab (about 600 lines, Python 3.13 standard library,
  history in SQLite through the stdlib `sqlite3` module). It copies the *ideas* of durable-execution systems (an
  append-only event history, deterministic replay, activities run at least once, durable timers and signals, version
  markers) but it is **not Temporal, Restate, DBOS or AWS Step Functions**, and nothing in it measures them.
- "Crash" means the lab raises an exception at a named point and throws away the worker object and everything in its
  memory; a fresh worker then resumes from the history store. It does not model torn disk writes or a store that loses
  committed data; the history store is assumed durable, which is the assumption every real engine also asks you to buy.
- Seed 2026 for every random choice. CPU only. No pass/fail threshold is a performance number.

## The action under test

A governed remediation from the book's running example: `shift_traffic` for `payments-authoriser`, which is **two
writes** (scale the canary pool out by 2 replicas, then set the gateway weight to 50% on it), with a compensation for
each (weight back to 0, scale back in). Bound: a reservation of 2 replica-units from a pool budget before any write.
The durable workflow is: persist Proposal (with outbox card) -> wait for approval (durable timer, expiry) -> check the
approval is still valid (Proposal digest, state version, expiry) -> reserve budget -> acquire lease (fencing token) ->
execute write 1 -> execute write 2 -> verify by re-reading the estate -> commit budget; on failed verification,
compensate in reverse order and release the budget.

## Declared checks (27)

### A. What an intent record does and does not do (the Appendix R correction)
- A1 Under an intent-then-write runner with no durable history (the Chapter 13 shape), a crash after a write but before
  its result line leaves an intent line with no result **and** a changed estate: the Record alone cannot say whether the
  write applied (at least one such "unknown" in the crash sweep).
- A2 Under the same runner, a crash between the two writes of `shift_traffic` leaves the estate **half changed**
  (pool scaled, weight unchanged): at least one half-made final state in the crash sweep.
- A3 Under the durable workflow, the same crash sweep ends with **zero** half-made final states: every run ends either
  fully applied and verified, or fully compensated, or with no write at all.

### B. A crash at every step
- B1 For every crash point in the sweep (before scheduling, after the side effect but before completion is recorded,
  and after completion is recorded, for every activity), recovery by a fresh worker reaches a terminal state.
- B2 Each write is applied to the estate **exactly once** per workflow at every crash point, although the execute
  activity is *invoked* more than once at one or more crash points (at-least-once invocation, effectively-once effect).
- B3 The budget is reserved exactly once per workflow and the ledger balances at the end of every run (consumed on
  completion, released on compensation, never both, never leaked).
- B4 Replaying the complete history of a finished workflow with the same code makes **zero** activity calls.
- B5 The Action Record derived from the history has an outcome line for every intent line after recovery: zero
  "unknown" outcomes remain.
- B6 A naive baseline that retries the whole script from the start on a crash, without history or idempotency keys,
  produces at least one duplicate write or one leaked reservation in the same sweep.

### C. Verify and compensate
- C1 When verification fails (the estate does not show the weight the workflow set), compensation runs in reverse
  order, the budget is released and the estate's final state equals its state before the workflow.
- C2 A crash during compensation is recovered and every compensating write is applied exactly once.
- C3 A step whose Authority Matrix line says `compensable: false` runs only after every compensable step has succeeded
  (the pivot), and a failed verification after it produces an escalation Proposal, not a compensating write.

### D. Leases and fencing tokens
- D1 With fencing, a worker that pauses while holding a lease (token n), loses it to a second worker (token n+1) that
  writes, and then wakes and writes, has its write **rejected** by the estate; only the newer write is applied.
- D2 Without fencing (control), the same schedule **applies** the stale write.
- D3 Fencing tokens are strictly increasing over 1,000 seeded acquire/expire/steal cycles.
- D4 Two workers racing on the same workflow history: exactly one schedules and executes each write; the other's
  append is rejected by the store's expected-sequence check.

### E. Approvals and timers
- E1 An approval is bound to the Proposal's digest: if the Proposal changes after approval, execution is refused and a
  new approval is required.
- E2 An approval that arrives after its deadline is rejected and the workflow ends `expired` with no write, including
  when the worker crashes during the wait (the timer is in the history, not in the worker's memory).
- E3 If the estate's version moves between approval and execution (precondition drift), the approval is treated as
  stale: no write, and a fresh Proposal is raised.
- E4 An approval signal that arrives while no worker is running is not lost and is consumed exactly once on recovery.

### F. Outbox
- F1 With the Approval Desk card written to an outbox in the same transaction as the Proposal, every crash point ends
  with exactly one card per persisted Proposal and no card without a Proposal.
- F2 With a dual write (store, then call the Desk), at least one crash point loses a card or delivers a card for a
  Proposal that was never persisted.

### G. Versioning workflow code
- G1 Replaying a version-1 history under version-2 code that inserts a step, with no version marker, raises a
  non-determinism error instead of silently diverging.
- G2 With a version marker, version-1 histories replay on the old path and new workflows take the new path; both
  complete.

### H. A distributed control plane
- H1 Two workers sharing one history store run 200 workflows with seeded random crashes: all reach a terminal state,
  zero duplicate writes, and the pool budget is never exceeded (reservations that would exceed it are refused and
  become Proposals).
- H2 Engaging the Switch stops new writes at the next step boundary: zero execute activities start after the Switch is
  engaged; workflows park, and complete after it is released.

## Descriptive step (no pass/fail)
- S1 The same 200-workflow run under the naive baseline, reported side by side with H1 (duplicates, leaks, half-made
  states).

## Amendment 1 (19:11 IST, after the first run; no check changed)
- The heading says 27 checks; the list has 26 (A1-A3, B1-B6, C1-C3, D1-D4, E1-E4, F1-F2, G1-G2, H1-H2). The list is
  authoritative. I made the same counting slip in Chapter 25's declaration.

## Run history
- 19:10 IST: first full run (`PYTHONPATH=src python3 -m opslab.ch26`, 0.31 s on CPU), kept as
  `first-run-report.json` and `first-run-console.txt`: **25 of 26**. H2 failed.
- H2 post-hoc: the direct counter showed zero execute activities while the Switch was engaged and all ten workflows
  parked and later completed, but the second measurement (Scheduled events with a timestamp at or after the Switch)
  counted 20. The simulated clock had not advanced between the last pre-Switch execute and engaging the Switch, so the
  ten workflows that finished *before* it carried the same timestamp. **The defect was in the check's measurement, not
  in the engine**; the fix advances the clock by one second before engaging the Switch. The first-run verdict stays a
  failure in the record.
- 19:11 IST: descriptive step S1's summary was rewritten to report outcomes, duplicate writes, wrong canary sizes
  and extra reservations directly (the first version's "never settled" arithmetic was hard to read). S1 has no
  pass/fail and no declared check uses it.
- 19:11 IST: second full run after the H2 fix (`second-run-console.txt`): 26 of 26.
- 19:11 IST: reading the second run, I saw H1 report 24 crashes where about half of 200 workflows had a planned
  crash. The H1 harness shared one `Faults` object across workflows, and a named point fires once, so a label such as
  `effect:5:execute` fired for the first workflow that reached it and never again. H1 had passed while exercising
  fewer crashes than declared. Fixed (one `Faults` object per workflow); third full run (`third-run-console.txt`,
  `report.json`): **26 of 26**, 86 of 88 planned crashes fired (the other two were planned at steps that workflows
  refused by the Bound never reach), zero duplicate writes, ledger maximum 300 of 300.
