# Chapter 6 lab: change context and telemetry quality

Run from `04-code/opslab`: `make run-ch06` (about 12 s). Deterministic, synthetic, no model calls. Expectations, pass conditions and negative cases were declared in `DECLARED.md` before the first run; two declared conditions failed on first run and both failures are kept (`first-run-step-a.json`, `first-run-step-g.json`) with dated notes.

Outputs: `run-output.txt` (human-readable), `report.json` (every number in the chapter), `record-inc-0471.json` (the change-context step of the Record for the 02:00 flag incident: feed digest, sources checked, sources without history, candidates and scores), `make-test.txt` (full suite, 859 passed).

Steps: A four rankers and a corroboration rule over 120 replayed incidents (77 caused by a change), with a floor sweep; B the unrecorded change injected (cause record stripped from all 77); C reconciliation against rollout history, flag audit log, configuration revisions and the cloud audit log, with abstentions that name sources holding no history; D INC-0471, the flag that flipped at 02:00; E the coverage audit, nine checks over 60 services, ten designed defects; F a 48,000-series read against the 240-series query budget; G attribution of a latency incident at 100%, 10%, 5% and 1% sampling, with and without tail retention, first version kept; H an example abstention with its unconfirmed hypothesis; I clock skew and ordering; J a 30-day telemetry-quality SLI with two seeded regressions; K generator sensitivity (deploy lag 12 to 45 minutes).

Known limits, stated in the chapter: lines changed are drawn from the same distribution for cause and decoy, so the lab cannot show that volume is a weak signal (see arXiv 2607.06766 for evidence that it is); the clock offset is constant and network delay near-constant, so the offset estimate is exact here and will not be in production; the generator's lag distributions are the author's assumptions, and step K shows the ranker's deploy accuracy depends on them.

Code: `changes.py`, `tel_audit.py`, `ch06.py`. Tests: `tests/test_ch06.py` (20).
