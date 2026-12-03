## Analysis Summary

**Likely Cause:** Memory pressure and OOM kills caused by configuration change increasing cache size beyond available memory limits.

**Evidence:**
1. **Configuration change at 02:58** - 6 minutes before latency SLO breach: "fraud-rules cache size raised from 512MB to 2GB; memory limit unchanged at 1.5Gi" (get_recent_changes)

2. **OOMKilled event at 03:03** - Just before the 03:04 latency SLO breach: Pod "authoriser-7c9f-klmno" was killed due to out-of-memory (get_events)

3. **Severe pod instability:**
   - 1 pod in CrashLoopBackOff with 11 restarts
   - 1 pod with 4 restarts
   - Only 1 pod running cleanly (get_pods)

4. **Performance degradation:**
   - p99 latency jumped from 180ms to 1420ms (7.9x increase)
   - Error rate now at 3.1% (query_metrics)

5. **Resource mismatch:** Pod configuration shows FRAUD_RULES_CACHE_MB set to 2048MB (2GB) but memory limit is only 1.5Gi. With application overhead, this leaves insufficient memory for the cache (describe_pod)

**Confidence:** High

**Human should do next:**
1. **Immediate:** Revert the fraud-rules cache configuration from 2GB back to 512MB, OR increase memory limits to at least 3Gi to accommodate the 2GB cache plus application overhead
2. Restart the failing pods once config is fixed to restore full capacity
3. Monitor p99 latency and error rate for recovery
4. Review change management process - cache size should not have been increased without corresponding memory limit increase