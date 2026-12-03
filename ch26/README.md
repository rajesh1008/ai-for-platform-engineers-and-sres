# Chapter 26 lab: Durable execution and distributed agent control planes

Run (CPU only, under a second):

    cd 04-code/opslab
    PYTHONPATH=src python3 -m opslab.ch26      # writes ../ch26/report.json and action-record-ch26.jsonl
    python3 -m pytest -q tests/test_ch26.py    # 35 tests

Modules: `opslab/durable26.py` (a small durable-execution engine written for the lab: append-only history in SQLite with an
expected-sequence check, deterministic replay with strict non-determinism detection, activities, durable timers and signals,
version markers, transactional outbox and relay, leases with monotonic fencing tokens, a synthetic estate with idempotency keys
and fencing checks, a Bound ledger, an Approval Desk, the Switch, sagas with compensation and a pivot, plus the intent-then-write
and naive restart-from-start runners used as baselines); `opslab/ch26.py` (runner for the 26 declared checks and descriptive step S1).

## Order of events (IST, 1 Dec 2026)
- 19:06: `DECLARED.md` written before any lab code. Amendment 1 (19:11) corrects the heading count to 26 checks; no check changed.
- 19:10: first full run, kept as `first-run-report.json` and `first-run-console.txt`: **25 of 26**. H2 failed: the Switch timestamp
  equalled the last event's timestamp on an unmoved simulated clock, a measurement defect in the harness. Fixed; the first verdict stands in the record.
- 19:11: second full run (`second-run-console.txt`): 26 of 26.
- Reading the second run, H1 fired far fewer crashes than planned because one fault object was shared by all workflows. Fixed
  (one per workflow); third full run (`third-run-console.txt`, `report.json`): 26 of 26, 86 of 88 planned crashes fired.

## What is real and what is not
Everything runs in one Python process against a synthetic estate; no cloud, cluster or workflow product is touched. The engine is a
teaching model of the mechanisms Temporal, AWS Step Functions, Restate and DBOS document, not any of them, and nothing here measures
their behaviour or performance. Crashes are injected at labelled points; times are a simulated clock. Seeded (2026).
