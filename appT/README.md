# Appendix T — PromQL, LogQL and trace cookbook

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
PYTHONPATH=src python3 -m opslab.appT
PYTHONPATH=src pytest -v tests/test_appT.py
```
