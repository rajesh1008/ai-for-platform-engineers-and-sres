# Appendix U — GPU capacity and inference economics calculator

Companion artefacts, declared checks (`DECLARED.md`), and verification reports.

## Files

- `DECLARED.md`
- `DECLARED.sha256-at-declaration.txt`
- `first-run-console.txt`
- `first-run-report.json`
- `report.json`
- `second-run-console.txt`

## Running locally

```bash
cd ../opslab
PYTHONPATH=src python3 -m opslab.appU
PYTHONPATH=src pytest -v tests/test_appU.py
```
