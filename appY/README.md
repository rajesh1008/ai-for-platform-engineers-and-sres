# Appendix Y — Principal-level competency and mastery assessment

Companion artefacts, declared checks (`DECLARED.md`), and verification reports.

## Files

- `DECLARED.md`
- `DECLARED.sha256-at-declaration.txt`
- `action-record-appY.jsonl`
- `first-run-console.txt`
- `first-run-report.json`
- `report.json`
- `second-run-console.txt`

## Running locally

```bash
cd ../opslab
PYTHONPATH=src python3 -m opslab.appY
PYTHONPATH=src pytest -v tests/test_appY.py
```
