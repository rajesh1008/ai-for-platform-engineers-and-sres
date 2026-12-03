# Appendix Z — Research evidence and reproducibility register

Companion artefacts, declared checks (`DECLARED.md`), and verification reports.

## Files

- `DECLARED.md`
- `DECLARED.sha256-at-declaration.txt`
- `action-record-appZ.jsonl`
- `first-run-console.txt`
- `first-run-report.json`
- `report.json`

## Running locally

```bash
cd ../opslab
PYTHONPATH=src python3 -m opslab.appZ
PYTHONPATH=src pytest -v tests/test_appZ.py
```
