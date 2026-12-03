# Appendix V — Fault-injection catalogue and game-day playbook

Companion artefacts, declared checks (`DECLARED.md`), and verification reports.

## Files

- `DECLARED.md`
- `DECLARED.sha256-at-declaration.txt`
- `action-record-appV.jsonl`
- `first-run-console.txt`
- `first-run-report.json`
- `fourth-run-console.txt`
- `report.json`
- `second-run-console.txt`
- `third-run-console.txt`

## Running locally

```bash
cd ../opslab
PYTHONPATH=src python3 -m opslab.appV
PYTHONPATH=src pytest -v tests/test_appV.py
```
