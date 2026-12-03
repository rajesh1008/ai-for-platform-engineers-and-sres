# Appendix X — Reference implementation deployment guide

Companion artefacts, declared checks (`DECLARED.md`), and verification reports.

## Files

- `DECLARED.md`
- `DECLARED.sha256-at-declaration.txt`
- `action-record-appX.jsonl`
- `first-run-console.txt`
- `first-run-report.json`
- `manifests/docker-compose.local.yaml`
- `manifests/helm/opslab-platform/Chart.yaml`
- `manifests/helm/opslab-platform/values.yaml`
- `manifests/k8s/base/kustomization.yaml`
- `manifests/k8s/base/namespaces.yaml`
- `manifests/k8s/base/network-policies.yaml`
- `manifests/k8s/base/pdb.yaml`
- `manifests/k8s/base/rbac.yaml`
- `manifests/k8s/base/workloads.yaml`
- `manifests/k8s/overlays/prod/gpu-inference-pool.yaml`
- `manifests/k8s/overlays/prod/kustomization.yaml`
- `manifests/observability/alert-rules.yaml`
- `manifests/observability/otel-collector.yaml`
- `manifests/observability/prometheus.yaml`
- `report.json`
- `requirements.lock.txt`
- `second-run-console.txt`

## Running locally

```bash
cd ../opslab
PYTHONPATH=src python3 -m opslab.appX
PYTHONPATH=src pytest -v tests/test_appX.py
```
