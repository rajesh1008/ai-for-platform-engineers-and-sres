## Incident Analysis for INC-0412

### Likely Cause
**Memory exhaustion due to configuration mismatch.** A configuration change increased the fraud-rules cache size from 512MB to 2GB, but the pod memory limit remained at 1.5GiB. This causes Out Of Memory (OOM) kills, reducing available capacity and causing elevated latency.

### Evidence
1. **Config change timing matches incident onset**: At 02:58, fraud-rules cache was raised to 2GB while memory limit stayed at 1.5Gi (from `get_recent_changes`)
2. **OOM kills observed**: Pod `authoriser-7c9f-klmno` was OOMKilled at 03:03, just after incident start time of 03:04 (from `get_events`)
3. **Pod instability**: 1/3 pods in CrashLoopBackOff with 11 restarts, another pod with 4 restarts (from `get_pods`)
4. **Severe latency degradation**: P99 latency jumped from 180ms to 1420ms (~7.9x increase) (from `query_metrics`)
5. **Elevated error rate**: 3.1% errors, consistent with reduced capacity (from `query_metrics`)
6. **Pod configuration confirms**: Environment shows `FRAUD_RULES_CACHE_MB: 2048` but memory limit is only 1.5Gi (from `describe_pod`)

### Confidence
**High** - The timeline, configuration mismatch, OOM kills, and symptoms all form a clear causal chain.

### Recommended Human Actions
1. **Immediate**: Roll back the fraud-rules cache configuration from 2GB to 512MB to restore stability
2. **Alternative**: Increase pod memory limits to at least 2.5-3GiB to accommodate the 2GB cache plus application overhead
3. **Verify**: After remediation, confirm p99 latency returns to ~180ms and pods stabilize
4. **Process improvement**: Establish validation that cache size configurations are aligned with resource limits before deployment