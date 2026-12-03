# Chapter 28 lab: AI for networks, databases and stateful systems

Run (CPU only, about 4 seconds):

    cd 04-code/opslab
    PYTHONPATH=src python3 -m opslab.ch28      # writes ../ch28/report.json and action-record-ch28.jsonl
    python3 -m pytest -q tests/test_ch28.py    # 47 tests

Modules: `opslab/stateful28.py` (in-memory SQLite `customers` table; applications v1 to v4; a nine-step expand/contract plan with a journal,
idempotent resume, a tombstone rename, an archive and a pivot gate bound to a state digest; a soak and reader model; replica-lag and lock-queue
models; a primary-and-replicas promotion model with epoch fencing; a leaf-spine what-if model; a 12-device rollout with `commit confirmed`;
BGP route-flap damping arithmetic); `opslab/ch28.py` (runner for the 27 declared checks and descriptive steps S1 to S3);
`config/authority-stateful28.yaml` (Signature 25, proposed).

## Order of events (IST, 1 Dec 2026)
- 21:07: `DECLARED.md` written before any Chapter 28 lab code.
- 21:11: first full run (re-run unchanged at 21:12 to save it as `first-run-console.txt` and `first-run-report.json`): **25 of 27**. D1 and F1 failed, both because the *check*
  was wrong (a tie between two replicas at the same position; a read-only step counted as an effect). Amendment 1 records this, corrects
  the check code and the heading count (27, not 28), and adds descriptive step S3.
- 21:12: second full run (`second-run-console.txt`): 27 of 27.
- Unit tests then found one real defect in the lab: `compensate()` after the pivot tried to undo earlier steps and crashed; it now refuses
  with "the pivot has run: no automatic compensation; escalate to a person". Third run, 21:13 (`third-run-console.txt`, `report.json`): 27 of 27, every
  number unchanged.

## What is real and what is not
Everything runs in one Python process. SQLite is real (version recorded in `report.json`); the replica, lock, network and BGP models are
teaching copies that I wrote; the lag, rates, reader periods and faults are numbers I chose, seeded with 2026. No PostgreSQL, MySQL, Patroni,
Vitess, gh-ost, router or BGP session is run or measured.
