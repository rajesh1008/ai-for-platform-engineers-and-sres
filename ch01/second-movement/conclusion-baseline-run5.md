## Analysis Summary

**Likely Cause:** Memory pressure causing OOM kills and reduced capacity due to misconfigured cache size increase.

**Evidence:**
1. **Metrics (query_metrics)**: p99 latency jumped from 180ms to 1420ms (7.9x increase), error rate at 3.1%, memory limit is 1.5Gi
2. **Recent Changes (get_recent_changes)**: At 02:58, fraud-rules cache size was raised from 512MB to 2GB, but memory limit remained unchanged at 1.5Gi
3. **Events (get_events)**: OOMKilled event at 03:03 on pod authoriser-7c9f-klmno
4. **Pod Status (get_pods)**: 3 pods total - 1 in CrashLoopBackOff with 11 restarts, 1 with 4 restarts, only 1 healthy
5. **Pod Details (describe_pod)**: Environment variable FRAUD_RULES_CACHE_MB set to 2048MB against 1.5Gi (1536MB) memory limit

**Confidence:** High

**Root Cause:** The cache configuration increased to 2GB exceeds the pod's 1.5Gi memory limit, leaving insufficient headroom for the application and other overhead. This causes OOM kills, reducing available capacity from 3 to effectively 1-2 pods, degrading p99 latency.

**Human Should:**
1. **Immediate:** Either reduce FRAUD_RULES_CACHE_MB back to 512MB OR increase memory limit to at least 3Gi to accommodate the 2GB cache plus application overhead
2. Restart/clear the CrashLoopBackOff pod after fixing the config
3. Monitor metrics to confirm p99 latency returns to <180ms
4. Implement safeguards to prevent cache size configs from exceeding memory limits in future deployments