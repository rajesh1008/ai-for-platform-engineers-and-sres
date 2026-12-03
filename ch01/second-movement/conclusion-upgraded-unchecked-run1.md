## Incident Analysis for INC-0412

**Likely Cause:** Memory misconfiguration causing Out-of-Memory kills and reduced capacity

**Evidence:**
1. **Metrics show severe degradation** (query_metrics): p99 latency jumped from 180ms to 1420ms (7.9x increase), error rate at 3.1%

2. **Recent config change created memory pressure** (get_recent_changes): At 02:58, fraud-rules cache size was increased from 512MB to 2GB, but the memory limit remained unchanged at 1.5Gi

3. **Pods are being OOMKilled** (get_events, describe_pod): 
   - OOMKilled event at 03:03 for pod authoriser-7c9f-klmno (timing aligns with incident start at 03:04)
   - Pod shows last_state: "Terminated: OOMKilled (exit 137) at 03:03"
   - Environment variable FRAUD_RULES_CACHE_MB=2048 confirms the cache configuration

4. **Reduced capacity from pod failures** (get_pods):
   - 1 pod in CrashLoopBackOff with 11 restarts
   - 1 pod with 4 restarts  
   - Only 1 of 3 pods running stably
   - This 67% capacity reduction explains latency spike

**Confidence:** High

**Root Cause:** The cache was configured to use 2GB (2048MB) of the 1.5Gi (1536MB) memory limit, leaving insufficient room for application overhead, JVM/runtime, and other processes. This causes pods to exceed their memory limits and get OOMKilled.

**What a human should do next:**
1. **Immediate mitigation:** Either revert the cache size to 512MB OR increase memory limits to at least 3Gi (to accommodate 2GB cache plus overhead)
2. **Restart the CrashLoopBackOff pod** if config is reverted to restore full capacity
3. **Coordinate the fix:** Cache configuration must be aligned with container memory limits - this appears to be a deployment coordination issue between the config change and resource limits