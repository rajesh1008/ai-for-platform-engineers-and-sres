# Appendix S — Operational-readiness checklist

Companion artefacts, declared checks (`DECLARED.md`), and verification reports.

## Files

- `DECLARED.md`
- `DECLARED.sha256-at-declaration.txt`
- `checklist.json`
- `first-run-console.txt`
- `report.json`
- `second-run-console.txt`

## Running locally

```bash
cd ../opslab
PYTHONPATH=src python3 -m opslab.appS
PYTHONPATH=src pytest -v tests/test_appS.py
```
