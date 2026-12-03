# Chapter 29 lab: reliability engineering for AI applications

Run (CPU only, about 20 to 45 seconds on the machine that wrote it):

    cd 04-code/opslab
    PYTHONPATH=src python3 -m opslab.ch29      # writes ../ch29/report.json, action-record-ch29.jsonl, spans-sample.json
    python3 -m pytest -q tests/test_ch29.py    # 57 tests

Pinned environment of the recorded runs: Python 3.13.5, PyYAML 6.0.3, pytest 9.2.0; optional `opentelemetry-sdk` 1.45.2 and
`opentelemetry-semantic-conventions` 0.66b2 (F7 and S2 report "skipped" without them). Seed 2026.

Modules: `opslab/aiapp29.py` (synthetic knowledge base of 1,200 articles in 12 topics; two feature-hashing "embedding models", v1 and
v2, where v2 replaces digits with `#`; an exact inverted-list index with a version tag per vector, an IVF approximate index, an index alias;
ingestion with freshness, completeness and contract checks; a scripted extractive answerer and the declared grounding gate; a claim-level
check; Wilson interval and two-proportion test; a judge with position bias; gateway formatting, fallback and post-charged token budgets;
a memory store with provenance, quarantine, tenant scoping and erasure; tool-output validation; a span recorder following the
OpenTelemetry GenAI semantic conventions v0.1.0, content capture gated by `OTEL_INSTRUMENTATION_GENAI_CAPTURE_CONTENT`, redaction;
the 72-hour simulated service and a multiwindow burn-rate alert); `opslab/ch29.py` (runner for the 31 declared checks and
descriptive steps S1 to S7); `config/authority-aiapp29.yaml` (Signature 26, proposed); `semconv-genai-v0.1.0.json` (names extracted
from tag v0.1.0, commit d0e74ba6c48bcc4ded473b1828a8212f06b23753, of open-telemetry/semantic-conventions-genai).

## Order of events (IST, 1 Dec 2026)
- 22:14: `DECLARED.md` written before any Chapter 29 lab code (its SHA-256 at that moment is in `DECLARED.sha256-at-declaration.txt`;
  the file has since grown only by the appended Amendment 1).
- While building the corpus generator, before the runner existed, the query-alteration probability (`ALTER`) was set from 0.13 to 0.10
  after measuring hit@5 (v1 0.845 at 0.13, 0.875 at 0.10; v2 0.91). **This is a construction of the scenario** (v1 just above the 0.85
  floor, v2 better on average), not a finding; A4 and B3 confirm the construction, they say nothing about real embedding models.
- 22:23 and 22:24: two invocations of the runner crashed with Python errors before producing any result (`NameError` in E3, `IndexError`
  in F2). Fixed; no check changed.
- 22:24: first complete run (`first-run-console.txt`, `first-run-report.json`): **27 of 31; C1, C4, C5 and D1 failed.**
- 22:25: Amendment 1 (in `DECLARED.md`): C1 was a check bug (floating-point ties at rank 10); C5's second clause was mis-specified;
  C5's third clause, C4 and D1 are real failures, kept failing; descriptive S5, S6 and S7 added.
- 22:25: second complete run (`second-run-console.txt`, `report.json`): **28 of 31; C4, C5 and D1 fail and are kept.**
- Unit tests (57) found one defect, in a test (an integer key read as a string); no lab defect.

## What is real and what is not
Everything runs in one Python process. The corpus, encoders, indexes, answerer, judge, gateway, memory store and tools are teaching copies
written for this chapter; the rates, shares, slips and prices are numbers I chose. The OpenTelemetry SDK, where installed, is real and is
used only with an in-memory exporter. No model, vector database, gateway product, MCP server or collector is run or measured.

## Third run (after a correction to the proposed matrix file)

While writing the chapter text (about 22:38 IST, 1 December 2026) I found that `opslab/config/authority-aiapp29.yaml`
declared `erase_subject` as `compensable: true` with `compensation: none`, which contradicts the chapter's own rule that an
erasure is a pivot. I changed the line to `compensable: false, requires: [approval_digest]` and re-ran the lab
(`third-run-console.txt`). The validator (F5) still reports no errors. Every result in `report.json` is identical to the second
run (`second-run-report.json`) except S3, the machine-dependent CPU timing (exact 1.128 ms and IVF 0.602 ms per query, against
0.74 ms and 0.39 ms before). Still 28 of 31 declared checks passed, with C4, C5 and D1 kept failing. This was a fix to a
proposed design file, not to a check, and no declared check changed.
