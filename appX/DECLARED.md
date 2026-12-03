# Appendix X lab: declared before any Appendix X code or manifests

Written at 17:14 IST on 03 December 2026, before `deploy_x.py`, `appX.py`, any Appendix X test, or any file under `04-code/appX/manifests/` existed. What existed: the book's `opslab` repository (`04-code/opslab/`), its `pyproject.toml`, `Makefile`, and eight Authority Matrix files under `04-code/opslab/config/` (`authority*.yaml` plus `never-list.yaml`), all used **unchanged**. Nothing below may be edited after the first run except by an appended, timestamped amendment (timestamps from `date`). Failures are reported, not fixed silently.

**Disclosure of what I looked at before declaring.** I read `04-code/opslab/pyproject.toml`, the tail of `04-code/opslab/Makefile`, the directory listing of `04-code/opslab/config/`, and `04-code/appW/DECLARED.md`. I have **not** created or run any Appendix X code, deployment manifest, security gate, or rollout simulator before writing and hashing this declaration.

## What is real and what is not
- **Nothing touches a live Kubernetes cluster, Docker daemon, cloud account, GPU node, or external network.** CPU only; Python standard library plus PyYAML (`yaml.safe_load`) and existing `opslab` modules.
- **Counted from files (real static verification):** YAML syntax and schema checks (X1), container/Kubernetes security posture gate (X2), NetworkPolicy and RBAC separation verifier (X3), secret-leak hygiene scanner (X4), repository lockfile and file-path inventory audit (X7), and Authority Matrix target cross-audit (D1).
- **Calculated:** startup-probe vs cold-start margin, PodDisruptionBudget safety bounds, and cluster N+1 capacity headroom (X5).
- **Simulated:** four-ring staged promotion and abort-to-rollback state machine across 10 seeds (X6).
- **Hypothetical:** every cluster node count, cold-start time, traffic peak, Kestrel staging/production hostname, and digest string (`sha256:...` placeholder digests formatted as valid 64-hex SHA-256 identifiers for manifest schema realism; labelled explicitly as placeholder digests rather than pulled registry artefacts).
- **Proposed:** the five-namespace topology, Helm values, Kustomize overlays, Compose stack, and pre-flight admission gate specification.

## Declared checks (8)

- **X1 Manifest & lockfile schema integrity (counted from files).** Every YAML manifest under `04-code/appX/manifests/` (`docker-compose.local.yaml`, `k8s/base/*.yaml`, `k8s/overlays/prod/*.yaml`, `helm/opslab-platform/Chart.yaml`, `helm/opslab-platform/values.yaml`, `observability/prometheus.yaml`, `observability/otel-collector.yaml`, `observability/alert-rules.yaml`) and `04-code/appX/requirements.lock.txt` parses cleanly with zero syntax errors. Every Kubernetes resource carries `apiVersion`, `kind`, and `metadata.name`, and every namespaced workload declares one of the five canonical namespaces (`app-estate`, `telemetry`, `agent-control-plane`, `governance`, `inference-gpu`). Every `Service` selector matches at least one `Deployment` or `StatefulSet` pod template in the same namespace, and every cross-service endpoint referenced in environment variables resolves to a defined `Service` and port.

- **X2 Container & Kubernetes security posture gate (counted from files + negative corpus).**
  (a) Every production Kubernetes `Deployment` and `StatefulSet` under `k8s/base/` passes all eight controls: `runAsNonRoot: true`, explicit non-zero `runAsUser`, `readOnlyRootFilesystem: true`, `allowPrivilegeEscalation: false`, `capabilities.drop` containing `"ALL"`, `seccompProfile.type: RuntimeDefault`, explicit CPU and memory `requests` and `limits`, and image references pinned by `@sha256:` (no `:latest` or mutable tag-only images). Zero findings on the clean production manifests.
  (b) On a synthetic negative corpus of 6 intentionally flawed workloads (root UID 0, mutable `:latest` tag, `allowPrivilegeEscalation: true`, missing resource limits, writable root filesystem, `hostNetwork: true`), the gate achieves recall 1.0 and precision 1.0 (each flawed manifest fails its exact expected rule and zero clean controls falsely flag). **This negative-corpus check is circular** (same rule definitions) and proves only that the gate implements the declared controls.

- **X3 Network isolation & Switch/Bound separation (counted from files).**
  (a) Every one of the five canonical namespaces defines a `NetworkPolicy` with `podSelector: {}` selecting both `Ingress` and `Egress` (default-deny baseline).
  (b) The explicit egress `NetworkPolicy` for `agent-runtime` permits traffic ONLY to `model-gateway`, `context-builder`, `tool-proxy`, `otel-collector`, and DNS (`udp/53`), and explicitly excludes `postgres`, `redis`, `kafka`, `switch-controller`, and the raw Kubernetes API server.
  (c) Kubernetes RBAC (`k8s/base/rbac.yaml`) binds `agent-runtime` strictly to read-only observation + `proposals` creation (no `secrets` read, no `cluster-admin`, no `switch` write, no `authority-matrix` write); `switch-controller` runs in the `governance` namespace under a distinct `ServiceAccount` (`switch-operator`) with its own `PodDisruptionBudget`.

- **X4 Secret-leak & credential hygiene scanner (counted from files).**
  (a) Scans every file under `04-code/appX/manifests/` and `04-code/opslab/config/` against 6 secret-leak patterns (PEM private keys, AWS access keys `AKIA...`, generic bearer/API token literals, inline database connection strings with non-placeholder passwords, Kubernetes `Secret` manifests carrying non-empty `data`/`stringData` in git, and unpinned `env` secret values outside the explicit local-dev Compose sentinel prefix `LOCAL_DEV_ONLY_`). Zero findings on the repository manifests and configs.
  (b) On a synthetic corpus of 5 planted secret leaks (PEM block, AWS key, raw `Secret` with `stringData`, inline Postgres URI password, hardcoded Bearer token), the scanner flags all 5 (recall 1.0, precision 1.0; circular implementation proof).
  (c) Every production credential reference in `k8s/base/` uses either an `ExternalSecret` reference or projected SPIFFE workload identity volume (`csi.spiffe.io`).

- **X5 Deployment sizing, probe-budget & PDB arithmetic (calculated).**
  For each core production workload declared in `k8s/base/` (`agent-runtime`, `tool-proxy`, `approval-desk`, `switch-controller`, `model-gateway`, `context-builder`):
  (a) Startup probe budget $T_{\text{probe}} = \text{initialDelaySeconds} + \text{failureThreshold} \times \text{periodSeconds}$ strictly exceeds the workload's declared 99th-percentile cold-start time $T_{\text{cold-p99}}$ by at least a 1.5× safety factor.
  (b) Every `PodDisruptionBudget` satisfies $N - \text{minAvailable} \ge 1$ (voluntary node drains never deadlock) and $\text{minAvailable} \ge \lceil \lambda_{\text{peak}} / \mu_{\text{replica}} \rceil$ (peak request rate remains served during maintenance).
  (c) Cluster N+1 bin-packing headroom: removing the single largest node from the declared 4-node control-plane pool leaves total allocatable CPU and RAM at least 1.25× the sum of all workload CPU and RAM requests.

- **X6 Staged rollout & abort-to-rollback state machine (simulated, seeds 2026 to 2035).**
  Four promotion rings (`dev` -> `canary-5` -> `staging-25` -> `prod-100`), soak window 60 s per ring, declared rollback RTO ceiling 180 s. Four release scenarios tested across 10 seeds each:
  (a) `R1_clean`: healthy release passes all 4 rings in 10 of 10 seeds with 0 aborts and 0 unverified writes.
  (b) `R2_probe_regression`: readiness failure injected in `canary-5` triggers automatic halt before `staging-25` and idempotent rollback completing within 180 s in 10 of 10 seeds (0 impact on `prod-100`).
  (c) `R3_switch_miswired`: pre-flight Switch-path liveness check fails at `dev` gate in 10 of 10 seeds; promotion never enters `canary-5`, rollback is a no-op (0 live changes), and refusal is logged in the Action Record.
  (d) `R4_record_sink_down`: Action Record sink unavailable during `staging-25` promotion; fail-closed gate halts promotion before `prod-100` in 10 of 10 seeds, rolls back `staging-25` within 180 s, and buffers an emergency local audit entry.
  (e) **Induced failure test (`R5_tight_rto_draining`)**: during `staging-25` rollback of a stateful drain with slow-draining connections (drain tail 140 s to 210 s across seeds 2026–2035), the declared 180 s rollback RTO ceiling is tested honestly — any seed exceeding 180 s is reported as a failure rather than tuned away.

- **X7 Companion repository reproducibility & lockfile audit (counted from files).**
  Verifies `04-code/opslab/pyproject.toml` pins Python `>=3.12`, `04-code/appX/requirements.lock.txt` pins exact `==` versions for every runtime and test dependency (`pydantic`, `pyyaml`, `pytest`, `lxml`, `matplotlib`), `04-code/opslab/Makefile` defines targets `run-appS`, `run-appT`, `run-appU`, `run-appV`, `run-appW`, and `run-appX`, and every manifest path declared in `opslab.deploy_x.MANIFEST_CATALOGUE` exists and is non-empty.

- **X8 Zero side effects (measured).**
  `deploy_x.py` and `appX.py` import no `socket`, `subprocess`, `urllib`, `http`, or `requests`. X6 re-runs one seed (`2026`) with `socket.socket` monkey-patched to raise `RuntimeError` on any call.

## Descriptive step (no threshold)
- **D1 Authority Matrix vs deployment target cross-audit.** Reads all eight `04-code/opslab/config/authority*.yaml` files and classifies every referenced tool/action target against the five-namespace deployment service inventory (`MAPPED` to a deployed Kubernetes service vs `LAB_ONLY` abstract/chapter-specific target), reporting exact counts per file without inventing mappings.

## Amendment 1 (17:19 IST, 03 December 2026, after the first run at 17:19 IST)

The first run passed 7 of 8 checks (`X1`, `X2`, `X3`, `X4`, `X5`, `X7`, `X8`). **X6 failed on clause (e) (`R5_tight_rto_draining`) only, and X6 is kept failing**: the check and the 180 s RTO ceiling are not modified, and the failure is reported and analysed in Appendix X.

- **R1 through R4 passed in 10 of 10 seeds**: `R1_clean` reached `prod-100` cleanly (10/10); `R2_probe_regression` aborted at `canary-5` and rolled back in 35.2–65.4 s (10/10); `R3_switch_miswired` halted at the `dev` pre-flight gate with 0 live changes (10/10); `R4_record_sink_down` fail-closed halted at `staging-25`, rolled back in 42.8–75.3 s, and buffered a local emergency audit entry (10/10).
- **R5 (`R5_tight_rto_draining`) met the 180 s rollback RTO ceiling in only 6 of 10 seeds** (rollback range 146.5–206.1 s; seeds `2028` [195.4 s], `2029` [192.5 s], `2032` [183.1 s], and `2034` [206.1 s] breached 180 s).
- **Engineering lesson:** A rollback RTO is bounded below by the slowest graceful connection drain (`terminationGracePeriodSeconds` and in-flight stateful transactions). Declaring a 180 s RTO without either capping drain duration below the ceiling or using a parallel blue/green cutover that shifts traffic immediately while old pods drain asynchronously causes repeatable RTO breaches. Asserted in `tests/test_appX.py` via `KEPT_FAILING = {"X6"}`.
