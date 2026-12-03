## Incident Analysis - INC-0412

### Likely Cause
**Memory pressure causing OOM kills and reduced capacity.** The fraud-rules cache size was increased from 512MB to 2GB at 02:58, but the pod memory limit remained at 1.5Gi. This configuration is impossible to satisfy - the cache alone would consume more than the entire memory limit, causing pods to be killed by the OOM (Out Of Memory) killer.

### Evidence
1. **Metrics** (query_metrics): p99 latency spiked from 180ms to 1420ms (7.9x increase), error rate at 3.1%

2. **Recent Change** (get_recent_changes): At 02:58, config change raised "fraud-rules cache size from 512MB to 2GB; memory limit unchanged at 1.5Gi"

3. **Pod Status** (get_pods): 
   - authoriser-7c9f-klmno: CrashLoopBackOff, 11 restarts
   - authoriser-7c9f-fghij: 4 restarts
   - Only 1-2 pods healthy out of 3 replicas

4. **Events** (get_events): OOMKilled event at 03:03 for authoriser-7c9f-klmno (6 minutes after latency breach started)

5. **Pod Details** (describe_pod): Pod shows FRAUD_RULES_CACHE_MB=2048 (2GB cache) but memory limit is 1.5Gi, last state was "Terminated: OOMKilled"

### Confidence
**HIGH** - The timeline is clear: config change at 02:58 → latency breach at 03:04 → OOM kill at 03:03. The math doesn't work: 2GB cache cannot fit in 1.5Gi total memory limit.

### Recommended Actions for Human
1. **Immediate**: Revert the config change to restore cache size to 512MB OR increase memory limit to at least 3Gi (2GB cache + ~1GB for application overhead)
2. **Verify**: After revert/fix, monitor that all 3 pods return to Running state with 0 restarts
3. **Long-term**: Implement validation to prevent cache configuration exceeding available memory limits
4. **Process**: Review change approval process - this misconfiguration should have been caught in testing