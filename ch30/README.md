# Chapter 30 lab: building and operating a production AI SRE platform, and who checks the checker

Run (CPU only, about 50 seconds on the machine that wrote it; the runner executes everything twice for F4):

    cd 04-code/opslab
    PYTHONPATH=src python3 -m opslab.ch30      # writes ../ch30/report.json and action-record-ch30.jsonl
    python3 -m pytest -q tests/test_ch30.py    # 44 tests

Pinned environment of the recorded runs: Python 3.13.5, PyYAML 6.0.3, pytest 9.2.0. No GPU, no network, no model, no real service.
Reuses Chapter 29's `aiapp29.wilson`, `aiapp29.Tracer` and `aiapp29.check_span` and its vendored names of the OpenTelemetry GenAI
semantic conventions v0.1.0 (`04-code/ch29/semconv-genai-v0.1.0.json`; status Development). Seed 2026.

Modules: `opslab/platform30.py` (the Signature 27 matrix loader and validators for the registry, separation of duties, roots of trust,
release plans and composed objectives; the matrix engine's decision for checker tuning; the Approval Desk queue and Erlang C; platform
spans; rule of three and promotion; the tier policy with demotion and the platform error budget; a self-preferring judge; correlated
checkers; Wilson-interval calibration; sentinels and the execution layer that drops them; Proposals, six mutation operators, the human
suite, a scripted "AI check-writer" and the admission rule; the hash-chained Action Record with anchors; the record validator);
`opslab/ch30.py` (runner for the 20 declared checks and S1 to S4); `config/authority-platform30.yaml` (Signature 27, proposed).

**Simulated throughout.** The "judges" and the "check-writer" are scripted stand-ins with declared behaviour, not models; every rate is a
declared parameter, not a measurement of any model, product, person or organisation.

## Order of events (IST, 2 Dec 2026)
- 09:17: `DECLARED.md` written before any Chapter 30 lab code (SHA-256 at that moment in `DECLARED.sha256-at-declaration.txt`; the
  file has since grown only by the appended Amendment 1).
- 09:22: while building the B3 simulation, before the runner existed, the compensation-failure probability was set from 0.05 to 0.01:
  at 0.05 every promoted class was demoted before the budget could be exhausted (29 of 39 used). **A construction of the scenario**, not a
  finding (Amendment 1).
- 09:24: first complete run (`first-run-console.txt`, `first-run-report.json`): **19 of 20; D3 failed** (false alarms 0.048 per day
  against 0.02).
- 09:25: Amendment 1: D3 kept failing as a real failure of the declared design (24 overlapping hourly tests a day at a 1 per cent level);
  B3's one-line description corrected (it said "in the bad week"; exhaustion came on day 28); no check logic changed.
- 09:27: `tests/test_ch30.py` (44 tests) passed, including the assertion that D3 still fails.
- 09:31: the audit team's accountable person renamed from `tomas.kerr` (a placeholder) to `sinead.murphy`, Kestrel's head of operational resilience in earlier chapters; names only, no value or check changed. Third run (`third-run-console.txt`) after it.
- Second run (`second-run-console.txt`, `second-run-report.json`): 19 of 20, D3 failing, same values. Its result hash differs from the
  first run's only because B3's description string changed; within each run the two executions hash identically (F4).

## Files
`DECLARED.md`, `DECLARED.sha256-at-declaration.txt`, `first-run-console.txt`, `first-run-report.json`, `second-run-console.txt`,
`second-run-report.json`, `report.json` (latest), `action-record-ch30.jsonl` (100 E2 decisions and the 9-step capstone replay).
