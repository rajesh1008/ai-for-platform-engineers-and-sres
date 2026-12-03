## Incident Analysis: INC-0412

**Likely Cause:** Memory exhaustion due to configuration change increasing cache size beyond available pod memory limits.

**Evidence:**
1. **Timing correlation**: Config change deployed at 02:58, incident started at 03:04 (query_metrics, get_recent_changes)
2. **Configuration mismatch**: fraud-rules cache size increased from 512MB to 2GB, but pod memory limit remained at 1.5Gi (get_recent_changes, query_metrics)
3. **OOM events**: Pod "authoriser-7c9f-klmno" was OOMKilled at 03:03, now in CrashLoopBackOff with 11 restarts (get_events, get_pods)
4. **Degraded capacity**: Only 1 of 3 pods stable; 1 pod has 4 restarts, 1 pod failing (get_pods)
5. **Performance impact**: p99 latency increased from 180ms to 1420ms (7.9x degradation), error rate at 3.1% (query_metrics)

**Confidence:** High

**Recommended Actions:**
1. **Immediate**: Revert the fraud-rules cache configuration back to 512MB to restore service stability
2. **Alternative**: If 2GB cache is required, increase pod memory limit to at least 3Gi (allowing headroom for cache + application overhead)
3. **Monitor**: Watch for pod restarts to cease and p99 latency to return to ~180ms baseline
4. **Post-incident**: Establish process requiring memory limit review when cache sizes are increased

The pods are experiencing OOM conditions because the cache configuration (2GB) plus application overhead exceeds the 1.5Gi memory limit, causing crashes and reduced capacity that manifests as elevated latency and errors.