# Chapter 5 lab: the Runbook Library and incident memory

Run from `04-code/opslab`: `make run-ch05` (about 15 s). Deterministic, synthetic, no model calls.

SCRIPTED parts, labelled as such in the text: every tier-three step is approved by "mark.dolan (scripted approver)", which approves everything, and in step O "aoife.byrne (scripted second approver)"; the attacker in step E is a script that edits runbook files; the drafter in step M writes faults from a fixed list of ten kinds; the payloads in step Q are scripts after the attack classes of arXiv 2606.04329.

Outputs: `run-output.txt` (human-readable), `report.json` (every number in the chapter), `record-rb-authoriser-latency.jsonl` (the Record of one runbook-tool run), `make-test.txt` (full suite, 839 passed at 11:20 IST). Run 9 adds `run-output-run9.txt` and `report-run9.json` for steps M to Q.

Steps: A static validation of the twelve as-converted runbooks (seeded defects, `config/runbooks/as-converted/`); B dynamic runs against fixtures (`src/opslab/rb_estate.py`); C the nine-runbook library with positive and negative fixtures, and the history v2 refunds runbook (postcondition cannot fail); D the retired-flag injection and the registry and Graph triggers; E poisoned steps (threat-model row 5); F runbooks as tools; G the stale-fix injection in memory; H memory replayed on 19 dates under four policies, over-invalidation and history; I redaction at write; J shredding; K context cost; L 40 tenants. Run 9 (`ch05b.py`): M 48 scripted drafts judged by static validation, fixtures and a value check (`rb_scale.py`); N the overlap check, with `config/runbooks/drafts/rb-authoriser-cache-flush.v1.yaml` and `.v2.yaml`; O the difference since the last approval and the second approver (`rb_runner.py`); P fixtures drafted from four incident Records; Q eight memory-poisoning payloads against the write path (`mem_poison.py`).

Code: `runbooks.py` (validator), `rb_estate.py`, `rb_runner.py`, `memory.py`, `ch05.py`, `ch05b.py`, `rb_scale.py`, `mem_poison.py`. Tests: `tests/test_ch05_runbooks.py`, `test_ch05_library.py`, `test_ch05_memory.py`, `test_ch05_run9.py`.
