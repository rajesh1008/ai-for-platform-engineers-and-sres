# Appendix W — Reliability patterns and anti-patterns

Companion artefacts, declared checks (`DECLARED.md`), and verification reports.

## Files

- `DECLARED.md`
- `DECLARED.sha256-at-declaration.txt`
- `first-run-console.txt`
- `first-run-report.json`
- `report.json`
- `second-run-console.txt`
- `troubleshooting-rows.json`

## Running locally

```bash
cd ../opslab
PYTHONPATH=src python3 -m opslab.appW
PYTHONPATH=src pytest -v tests/test_appW.py
```
