## Incident Analysis: INC-0412

**Likely Cause:** Memory misconfiguration causing pod OOMKills and reduced capacity

**Evidence:**
1. **Recent change (get_recent_changes)**: At 02:58 (6 minutes before incident), fraud-rules cache size was increased from 512MB to 2GB, but memory limit remained unchanged at 1.5Gi
2. **Metrics (query_metrics)**: P99 latency degraded from 180ms to 1420ms (7.9x increase); error rate at 3.1%
3. **Pod status (get_pods)**: 
   - authoriser-7c9f-klmno: CrashLoopBackOff with 11 restarts
   - authoriser-7c9f-fghij: 4 restarts
   - Only 1 pod appears stable
4. **Events (get_events)**: OOMKilled event at 03:03 (1 minute before SLO breach) for authoriser-7c9f-klmno
5. **Pod details (describe_pod)**: Confirmed memory limit 1.5Gi with FRAUD_RULES_CACHE_MB set to 2048 (2GB) - cache size exceeds available memory before accounting for application overhead

**Confidence:** High

**What a human should do next:**
1. **Immediate remediation**: Either:
   - Roll back the cache configuration to 512MB, OR
   - Increase pod memory limits to at least 2.5-3Gi to accommodate the 2GB cache plus application overhead
2. **Verify fix**: Monitor pod stability and p99 latency returning to baseline (~180ms)
3. **Process improvement**: Ensure capacity planning occurs before cache size increases - memory limits should be adjusted in the same change