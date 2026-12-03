## Incident Analysis for INC-0412

**Likely Cause:** Memory pressure and pod failures due to misconfigured cache size increase. The fraud-rules cache was increased from 512MB to 2GB at 02:58, but the pod memory limit remains at 1.5Gi total, causing OOMKills and reduced capacity.

**Evidence:**
1. **Metrics**: p99 latency degraded from 180ms to 1420ms (7.9x increase), error rate at 3.1% (query_metrics)
2. **Recent change**: At 02:58, fraud-rules cache size was raised from 512MB to 2GB, but memory limit unchanged at 1.5Gi (get_recent_changes)
3. **Pod failures**: One pod (authoriser-7c9f-klmno) in CrashLoopBackOff with 11 restarts, another with 4 restarts (get_pods)
4. **OOMKilled event**: Pod authoriser-7c9f-klmno was OOMKilled at 03:03, shortly after latency SLO breach (get_events)
5. **Configuration mismatch**: Pod environment shows FRAUD_RULES_CACHE_MB=2048 (2GB) but memory limit is only 1.5Gi total - insufficient headroom for JVM/application overhead (describe_pod)

**Confidence:** High

**What a human should do next:**
1. **Immediate**: Roll back the config change to restore fraud-rules cache to 512MB, OR increase memory limits to at least 3Gi to accommodate the 2GB cache plus application overhead
2. **Monitor**: After rollback/fix, confirm p99 latency returns to ~180ms and pods stabilize
3. **Follow-up**: If larger cache is needed, properly size memory limits before redeploying (recommend 3-4Gi for 2GB cache)
4. **Process improvement**: Ensure config changes that increase memory usage include corresponding limit adjustments and are tested in staging first