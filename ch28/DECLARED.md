# Chapter 28 lab: declared before any lab code

Written at 21:07 IST on 01 December 2026, before `stateful28.py`, `ch28.py`, `authority-stateful28.yaml` or any Chapter 28
test existed. Nothing below may be edited after the first run except by an appended, timestamped amendment. Failures are
reported as they come out (Chapter 27's E2 is the precedent).

## What is real and what is not

- **Nothing touches real infrastructure.** The "databases" are in-memory SQLite (`sqlite3`, standard library, version
  recorded in the report) or small Python models of a primary and replicas (log sequence numbers, replay positions, a lock
  queue); the "network" is a graph in a Python object; time is a simulated clock. No PostgreSQL, MySQL, Patroni, Vitess,
  gh-ost, router, BGP session, Envoy or Istio instance is run or contacted, and **nothing here measures any of them**. The
  agents are scripted planners; the lab tests the governance around them.
- Where the lab is **modelled on** documented behaviour (PostgreSQL `ACCESS EXCLUSIVE` locks and `lock_timeout`; Patroni's
  `maximum_lag_on_failover` and synchronous mode; Junos `commit confirmed`; BGP route-flap damping constants from RFC 7196
  Table 1), the model is a teaching copy and says so.
- Durability reuses Chapter 26's idea (a step journal, idempotent steps, keys of the form `<plan id>:<step>`), implemented here
  as a small SQLite journal, not by importing `durable26`.
- Seed 2026 for every random choice. CPU only. Python standard library plus PyYAML. No threshold below is a performance number.

## The scenario

Kestrel's `customers` table (10,000 rows, seeded) stores `full_name`; the change splits it into `given_name` and `family_name`
and then removes `full_name`. **Plan (9 steps):** 1 add nullable columns; 2 deploy dual-write; 3 backfill in batches; 4 verify
equivalence; 5 switch reads to the new columns; 6 soak (observe reads of the old column); 7 rename the old column to a
tombstone (`full_name__tomb`); 8 soak again (observe errors); 9 **drop the column (the pivot)**. Steps 1 to 8 are compensable;
step 9 is not.
Readers of the old column: 12 registered readers with periods in hours (two continuous, one hourly, two daily, three weekly,
two monthly of 720, one quarterly of 2,160, one annual of 8,760) and **one unregistered reader** (a quarterly regulator
extract of 2,160 hours that nobody listed).
The fleet variant has 12 shards; 3 shards run an unregistered reporting job; waves are 1, 3, 8 shards.
The replica model: one primary, two replicas, asynchronous unless stated. The network model: 2 spines, 4 leaves, 8 servers,
links of capacity 100, 12 flows.

## Declared checks (28)

### A. Expand and contract on SQLite
- A1 After each of steps 1 to 8, a v1 application (reads and writes `full_name`) and a v3 application (reads and writes the new
  columns, where they exist) both complete 200 reads and 200 writes with zero errors.
- A2 A one-shot migration (drop and add in one step while v1 applications run) produces at least one v1 error.
- A3 `validate_plan` rejects a plan in which a compensable step follows a non-compensable one, and rejects a plan with two
  pivots unless one is marked `declared_second_pivot`.
- A4 After backfill, for all 10,000 rows `given_name || ' ' || family_name` equals `full_name`, and running the backfill a second
  time changes no row (hash unchanged).
- A5 Compensating steps 8 down to 1 in reverse order returns schema and data to a hash identical to the pre-migration hash.

### B. The soak and the pivot
- B1 The contract gate refuses the pivot when the observed soak is shorter than the longest period of any *registered* reader,
  and the refusal names that reader; zero writes.
- B2 During the tombstone soak, the unregistered reader fails loudly (an error the observer records); renaming back restores a
  schema and data hash identical to the pre-rename hash.
- B3 The same unregistered reader against a direct drop (no tombstone, no archive) also fails, and the dropped column's values
  cannot be restored from the database.
- B4 With an archive taken before the pivot: after the drop, restore reproduces the original column (hash equal) if no writes to the old
  column occurred since the archive, and refuses (hash mismatch, escalation, zero writes) if one did.
- B5 Over the 13 readers with uniformly random phase, a soak of S hours detects a reader of period P with probability
  `min(1, S/P)`. For S in {24, 72, 168, 720, 2160} the lab's 2,000-trial simulated detection fraction per reader class is within
  0.05 of that formula.

### C. Replication lag and locks
- C1 A backfill that pauses when simulated replica lag exceeds the Bound (5 s) never shows lag above the Bound plus one batch's
  worth of replay time.
- C2 The same backfill without the pause shows a peak lag above the Bound.
- C3 A DDL that needs an exclusive table lock behind a 30 s long-running reader, with 100 arrivals per second: without a lock
  timeout the queue reaches the arrival rate times the blocker's remaining duration; with a 2 s timeout the DDL aborts and the queue never
  exceeds the arrival rate times 2 s (plus one).

### D. Replica promotion
- D1 Over 200 seeded failures, the governed promotion picks the replica with the highest replayed position, and the number of
  acknowledged transactions it says will be lost equals the number actually lost in every case.
- D2 A naive promotion (first replica listed) loses at least as many acknowledged transactions as the governed one on every seed
  and strictly more on at least one.
- D3 When the best replica's lag exceeds the Bound, the promotion is refused, a tier-three escalation is written, and the number
  of writes to the cluster is zero.
- D4 After promotion, a returning old primary accepts zero writes when epoch fencing is on, and accepts at least one when it is off.
- D5 With a synchronous standby, acknowledged-transaction loss is zero on all 200 seeds; in strict mode, with no synchronous
  standby available, writes are refused (availability traded for durability).

### E. Network changes
- E1 The what-if model refuses a link drain that would leave any link above 100 per cent utilisation or partition any flow, and
  accepts a drain that does neither.
- E2 With a hidden fault the model does not know (a static route override on one device), the what-if passes, the waved rollout
  (waves of 1, 3 and 8 of 12 devices) detects probe loss on the canary, halts, and changes no further device.
- E3 A change that cuts the management path: naive application leaves at least one device unreachable; `commit confirmed` with a timer
  ends with zero devices lost and every affected device back on its pre-change configuration hash.
- E4 With RFC 7196 Table 1 Juniper constants (1,000 per withdrawal, 1,000 per re-advertisement, suppress 3,000, half-life 15 min, reuse 750),
  the lab's damping function suppresses a prefix at the flap count and decays to reuse in the time the arithmetic in the chapter gives.

### F. Coordination
- F1 A crash at every point of the plan (before and after each step's effect, nine steps, plus a crash between the drop and its journal
  entry) followed by resume ends with a final hash identical to the uninterrupted run and each effect applied exactly once.
- F2 A Switch engaged between steps stops the plan before the next step starts, writes zero compensating writes, and
  the plan resumes after release; a Switch never starts or aborts the pivot mid-step.
- F3 Fleet campaign over 12 shards with a stratified canary containing a shard with the reporting job: the tombstone soak detects it,
  the campaign halts, and **zero shards have the column dropped**. Naive fan-out (all shards at once) drops it on at least 3 shards that break.
- F4 Every agent action in every lab run has an intent line and exactly one outcome line in the Action Record, and the pivot's lines
  carry a person's approval digest.
- F5 The Authority Matrix validator accepts `authority-stateful28.yaml` and rejects a variant in which an agent holds a pivot at
  tier four; every write line has a `compensable` field.

### Descriptive (not pass/fail)
- S1 Random (unstratified) canary of one shard over 50 seeds: how often the first wave misses the reporting-job shards.
- S2 Elapsed simulated time of the plan with the two soaks (24 h observe, 2,160 h tombstone) against a direct plan with a 24 h soak.

## Amendment 1 (21:12 IST, 01 December 2026, after the first run)

First run (`first-run-console.txt`, `first-run-report.json`): **25 of 27 declared checks passed; D1 and F1 failed.** The
declaration above is not changed. Two corrections to the *declaration itself*, and two to the *check code*:

1. **The heading said 28 checks; the list has 27** (A5, B5, C3, D5, E4, F5 = 5+5+3+5+4+5 = 27). The count was wrong, not a check removed.
2. **D1 failed on 3 of 200 seeds because the check was wrong, not the promotion.** The check compared the picked replica's *name* with the
   first replica holding the maximum position; where both replicas had equal position (a tie), the governed promotion legitimately picked
   the other. The corrected check compares positions: the picked replica's replayed position equals the maximum.
3. **F1 failed because the check counted the read-only `verify` step as an "effect".** After a crash following `verify`, the resumed plan
   ran `verify` a second time; it is read-only and `applied()` cannot probe a read. The corrected check counts effects of the eight steps
   that write. The finding is kept as a note in the chapter: a step whose completion cannot be probed from state is re-run on resume, which
   is harmless only for reads.
4. **Added, descriptive, not a check: S3**, the stated loss when the controller knows only a periodic heartbeat of the primary's position
   rather than an exact count of acknowledged commits (D1 assumes an exact count, as a proxy counting acknowledgements would give).

## Amendment 2 (21:16 IST, 01 December 2026, after the third run, before the manuscript)

Added, **descriptive, not a check: S4**, the smallest flap spacing (half-minute grid) that never suppresses a prefix, at the Juniper default
suppress threshold (3,000) and at the two RFC 7196 recommendations (6,000 and 12,000), beside the analytic value `-15·log2(1 − 2000/threshold)`
minutes (the steady-state penalty just after a flap is `2000/(1 − 2^(−T/15))`). No declared check is changed.
