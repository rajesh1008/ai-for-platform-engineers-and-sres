## Analysis Summary

**Likely Cause:** Memory pressure and OOM kills due to misconfigured cache size increase

**Evidence:**
1. **Recent change (query_metrics + get_recent_changes):** At 02:58, fraud-rules cache size was increased from 512MB to 2GB, but the pod memory limit was left unchanged at 1.5Gi
2. **Timing correlation:** First OOMKilled event occurred at 03:03, just 1 minute before the p99 latency breach at 03:04
3. **Pod instability (get_pods):** 
   - 1 pod in CrashLoopBackOff with 11 restarts
   - 1 pod with 4 restarts
   - Only 1 pod running stably
4. **Performance degradation (query_metrics):**
   - p99 latency: 180ms → 1420ms (7.9x increase)
   - Error rate: 3.1%
5. **OOM evidence (get_events):** Direct OOMKilled event for pod authoriser-7c9f-klmno at 03:03

The cache increase to 2GB exceeds the 1.5Gi memory limit when accounting for application overhead, causing OOM kills and reducing available capacity to ~1 stable pod.

**Confidence:** High

**Next Steps for Human:**
1. **Immediate mitigation:** Revert the config change to restore cache size to 512MB OR increase memory limit to at least 2.5-3Gi to accommodate the 2GB cache plus overhead
2. Restart the CrashLoopBackOff pods after config fix
3. Monitor for p99 latency returning to baseline (~180ms) and error rate dropping
4. Review change management process - cache size increases should have triggered memory limit adjustments