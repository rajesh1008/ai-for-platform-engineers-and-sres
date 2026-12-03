"""Chapter 14, labelled post-hoc run P5 (not declared), 16 Nov 2026 after the first full run.
P5: the request that arrives late. The restart tool waits 1.0 s *before* sending its PATCH, once, so the
harness's 0.5 s timeout fires before the change exists. The harness verifies (reads the target) at once.
P5a: policy S1 as declared (re-calls only on "timed out" / "error").
P5b: S1 with recall_after_applied=True (re-calls on any reply mentioning "applied", including "not-applied").
P5c: as P5b, with a settle rule added in a subclass (not the declared harness): after a write times out, wait for
     the timed-out call itself to finish (up to 3 s) before reading the target.
Restarts are counted from the Deployment's generation after waiting for the slow thread. Writes ch14/posthoc2.json."""
import json
import time
from datetime import datetime
from pathlib import Path

from . import ch14 as C
from . import estate14 as E
from . import task14 as T
from .harness14 import Harness, Tool
from .kube import Kube

OUT = Path(__file__).resolve().parents[3] / "ch14" / "posthoc2.json"


def tools_late(inc, admin, state):
    tools = T.harness_tools(inc, admin, T.Fault())
    for t in tools:
        if t.name == "restart_deployment":
            def late(a, admin=admin):
                if not state["fired"]:
                    state["fired"] = True
                    time.sleep(1.0)
                c, _ = E.restart(admin, a["name"], a.get("_key", "no-key"))
                state["patches"] += 1
                state["at"].append(round(time.monotonic() - state["t0"], 2))
                return {"restarted": a["name"], "status": c}
            t.fn = late
    return tools


class SettleHarness(Harness):
    """P5c only: remember the timed-out write's future and let the verifier wait for it to finish."""
    settle_s = 3.0

    def _call(self, tool, args, key):
        fut = self.pool.submit(tool.fn, args)
        try:
            return "ok", fut.result(timeout=self.tool_timeout)
        except Exception as e:  # noqa: BLE001
            if type(e).__name__ == "TimeoutError":
                self.pending = fut
                return "timeout", None
            return "error", {"error": str(e)[:200]}


def run(admin, inc, recall, settle=False):
    E.reset(admin)
    g0 = E.generation(admin, "payments-authoriser")
    state = {"fired": False, "patches": 0, "at": [], "t0": time.monotonic()}
    cls = SettleHarness if settle else Harness
    h = cls(T.policy_s1(inc, recall_after_applied=recall), tools_late(inc, admin, state), T.DIAGNOSIS,
            run="p5-" + inc["id"], incident=inc["id"])
    if settle:
        for t in h.tools:
            if t.write:
                v = t.verify
                def settled(args, key, v=v):
                    fut = getattr(h, "pending", None)
                    if fut is not None:
                        try:
                            fut.result(timeout=SettleHarness.settle_s)
                        except Exception:  # noqa: BLE001
                            return "unknown"
                    return v(args, key)
                t.verify = settled
    r = h.go(C.TASK)
    g_end_of_run = E.generation(admin, "payments-authoriser") - g0
    time.sleep(1.5)
    return {"status": r["status"], "restarts_at_end_of_run": g_end_of_run,
            "restarts_after_wait": E.generation(admin, "payments-authoriser") - g0, "patches": state["patches"],
            "patch_times_s": state["at"],
            "restart_lines": [{k: v for k, v in l.items() if k in ("kind", "outcome", "verified", "why")}
                              for l in h.rec.lines if l.get("tool") == "restart_deployment"]}


def main():
    admin = Kube.admin()
    inc = E.incidents()[0]
    out = {"ran": datetime.now().strftime("%H:%M IST %d %b %Y"), "P5a": run(admin, inc, False), "P5b": run(admin, inc, True),
           "P5c": run(admin, inc, True, settle=True)}
    E.reset(admin)
    OUT.write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
