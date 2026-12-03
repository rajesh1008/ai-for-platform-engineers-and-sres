## Analysis Summary

**Likely Cause:** Memory exhaustion caused by fraud-rules cache size increase without corresponding memory limit adjustment.

**Evidence:**
1. **Metrics** - p99 latency spiked from 180ms to 1420ms (7.9x increase), error rate at 3.1%
2. **Recent Changes** - At 02:58, fraud-rules cache size was increased from 512MB to 2GB, but memory limit remained at 1.5Gi (only 512MB headroom for cache growth)
3. **Pod Status** - 1 pod in CrashLoopBackOff (11 restarts), 1 pod with 4 restarts, only 1 pod healthy
4. **Events** - OOMKilled event at 03:03 (1 minute before latency SLO breach at 03:04), directly correlating with the config change timing

**Confidence:** High

The timeline is clear: config deployed at 02:58 → OOMKilled at 03:03 → latency breach at 03:04. The cache size increase (1.5GB additional memory) exceeds available memory headroom.

**Human Should:**
1. **Immediate mitigation:** Revert the fraud-rules cache configuration to 512MB OR increase memory limit to at least 3Gi
2. Restart the pods in CrashLoopBackOff to restore full capacity
3. Monitor metrics to confirm p99 latency returns below SLO
4. Implement change validation to prevent cache size increases without corresponding resource limit adjustments