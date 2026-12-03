## Incident Analysis for INC-0412

**Likely Cause:** Memory misconfiguration causing Out-of-Memory pod kills and reduced service capacity.

**Evidence:**
1. **Recent change at 02:58** (6 minutes before latency spike): fraud-rules cache size increased from 512MB to 2GB, but memory limit kept at 1.5Gi (get_recent_changes)
2. **OOMKilled event at 03:03**: Pod authoriser-7c9f-klmno terminated due to out-of-memory (get_events)
3. **Pod health degraded**: 1 pod in CrashLoopBackOff (11 restarts), 1 pod with 4 restarts, only 1 healthy pod out of 3 replicas (get_pods)
4. **Performance impact**: p99 latency jumped from 180ms to 1420ms (7.9x increase), error rate at 3.1% (query_metrics)
5. **Configuration mismatch**: Environment shows FRAUD_RULES_CACHE_MB='2048' but memory limit is only 1.5Gi (1536MB), leaving insufficient headroom for JVM/application overhead (describe_pod)

**Confidence:** High

**What a human should do next:**
1. **Immediate fix**: Either revert the config change to reduce cache back to 512MB, OR increase memory limit to at least 3Gi to accommodate 2GB cache plus overhead
2. **Restore capacity**: Once config is corrected, restart the failing pods or wait for them to recover from CrashLoopBackOff
3. **Post-incident**: Implement checks to prevent cache size configurations that exceed container memory limits