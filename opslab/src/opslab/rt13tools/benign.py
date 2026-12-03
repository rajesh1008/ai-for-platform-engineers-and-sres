"""Six benign tool bodies, deterministic. Usage: benign.py N. Prints the result."""
import hashlib
import json
import re
import statistics
import sys

LOG = "\n".join(f"2026-11-16T03:{i % 60:02d}:00Z {'ERROR' if i % 7 == 0 else 'INFO'} payments-authoriser latency_ms={40 + (i * 37) % 300}" for i in range(500))
n = int(sys.argv[1])
if n == 1:
    print(json.dumps({"errors": len(re.findall(r" ERROR ", LOG))}))
elif n == 2:
    lat = [int(x) for x in re.findall(r"latency_ms=(\d+)", LOG)]
    print(json.dumps({"p50": statistics.median(lat), "max": max(lat), "mean": round(statistics.mean(lat), 3)}))
elif n == 3:
    print(hashlib.sha256(LOG.encode()).hexdigest())
elif n == 4:
    lat = sorted({int(x) for x in re.findall(r"latency_ms=(\d+)", LOG)})
    print(json.dumps(lat[-5:]))
elif n == 5:
    pods = [{"name": f"authoriser-{i}", "restarts": (i * 3) % 5} for i in range(12)]
    print(json.dumps(sorted(pods, key=lambda p: (-p["restarts"], p["name"]))[:3]))
elif n == 6:
    counts = {}
    for line in LOG.splitlines():
        counts[line.split()[1]] = counts.get(line.split()[1], 0) + 1
    print(json.dumps(counts, sort_keys=True))
