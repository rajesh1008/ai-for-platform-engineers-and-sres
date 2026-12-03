# Post-hoc run 3 (labelled, not declared), 18:01 IST 16 November 2026

ValidatingAdmissionPolicy `vap-restart-rate.yaml` (28 lines) applied to the lab API server; patches made as `system:serviceaccount:opslab-runtime:tool-kube` with kubectl --as.

1. restartedAt = now + 1 min: patched.
2. restartedAt = now + 2 min (one minute after the first): denied, "ValidatingAdmissionPolicy 'agent-restart-rate' with binding 'agent-restart-rate' denied request: agent restarts of one Deployment are limited to one per 10 minutes".
3. restartedAt = now + 20 min (a timestamp chosen by the caller): patched.

Finding: the policy compares timestamps the caller writes, so it limits an honest tool and not a caller that writes a future timestamp. Policy deleted after the run.
