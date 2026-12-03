# The lab's times and live-call gates are IST. The box clock may read UTC after a restart (16 Nov 2026),
# so the zone is set here for every opslab module (gates compare naive datetime.now() with IST times).
import os as _os, time as _time
_os.environ["TZ"] = "Asia/Kolkata"
_time.tzset()
"""opslab: the book's build. Bounded agents for infrastructure operations."""
__version__ = "0.1.0"
