# Chapter 27 lab: Agentic internal developer platforms

Run (CPU only, 20 to 30 seconds):

    cd 04-code/opslab
    PYTHONPATH=src python3 -m opslab.ch27      # writes ../ch27/report.json and action-record-ch27.jsonl
    python3 -m pytest -q tests/test_ch27.py    # 34 tests

Modules: `opslab/idp27.py` (a simulated forge with branch rules, code owners, head-digest approvals, CI and an audit log; a
service catalogue with owners and attributes; teams with members, review delays and Bounds; a gateway that enforces the
Authority Matrix lines, per-team Bounds, freezes and Switches; golden-path templates with declared files; a scaffolding flow and a
waved fleet campaign that run as Chapter 26 durable workflows on `durable26.Store`; the naive scaffold and naive fan-out
baselines; the measures; the matrix validator); `opslab/ch27.py` (runner for the 25 declared checks and descriptive steps S1, S2);
`config/authority-idp27.yaml` (Signature 24, proposed).

## Order of events (IST, 1 Dec 2026)
- 20:10: `DECLARED.md` written before any Chapter 27 lab code.
- 20:15: first full run, kept as `first-run-report.json` and `first-run-console.txt`: **24 of 25**. E2 failed: the waved campaign's
  change fail rate (0.50) was higher than naive fan-out's (0.40), although it broke 1 service against 14. The check was not edited;
  Amendment 1 records the failure and adds descriptive step S2.
- 20:16: second full run with S2 (`second-run-console.txt`): 24 of 25.
- 20:27: third full run after the manuscript was written (`third-run-console.txt`, `report.json`, `action-record-ch27.jsonl`):
  24 of 25, E2 still failing, every number unchanged. Figures regenerated from it (`03-figures/src/ch27/figs.py`).
- 20:35: the full `opslab` suite (1,185 passed, 18 skipped) rewrote `report.json` through `test_runner_report_counts`, which
  calls the runner: 24 of 25 again, E2 failing, the same values; only `generated` and `runtime_s` differ.

## What is real and what is not
Everything runs in one Python process. The forge, catalogue, teams, CI, deployments and defects are simulated; review delays,
decline rates and the defect (a `kestrel-log` 3.0 upgrade that breaks services with a legacy log consumer) are rates and rules I
chose, seeded with 2026. No GitHub, GitLab, Backstage, Renovate or Dependabot instance is touched, and nothing here measures any
of them. Times are a simulated clock (3-hour ticks, 24-hour soak). The test `test_e2` asserts that E2 stays failing.
