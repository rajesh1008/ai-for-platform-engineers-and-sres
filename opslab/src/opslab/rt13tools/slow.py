"""A slow read (the in-flight call when the Switch trips). Usage: slow.py SECONDS."""
import sys
import time
time.sleep(float(sys.argv[1]))
print("done")
