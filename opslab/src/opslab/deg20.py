"""Chapter 20, first movement: the model as a dependency (steps M1 to M7, FIX-1 in 04-code/ch20/DECLARED.md,
written 22:50 IST 16 November 2026 before this code).

Real: two provider stand-in processes (opslab.provider20) reached over real sockets with real timeouts; an outage
is a killed process (connection refused). Synthetic (seed 2026): incidents and telemetry (Chapter 19 generator), the
stand-ins' scripted answers, the rules rung (Chapter 19's rule list), the outage and brownout schedule."""
from __future__ import annotations

import json
import math
import os
import random
import socket
import statistics
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np

from . import slo19 as S

SCRATCH = Path(os.environ.get("OPSLAB_SCRATCH", "/workspace/tmp-sre-book/ch20"))
TIMEOUT, HALF_OPEN_S, CONSEC = 0.5, 30.0, 3
PRIMARY_ID, ALIAS, SECOND_ID = "kestrel-large-2026-03", "kestrel-large-latest", "other-medium"


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


class Provider:
    """A stand-in process with a control file the harness edits."""

    def __init__(self, name):
        SCRATCH.mkdir(parents=True, exist_ok=True)
        self.name, self.port, self.ctl = name, free_port(), SCRATCH / f"ctl-{name}.json"
        self.control(mode="up", day=0, deprecated=[], alias={})
        self.proc = None

    def control(self, **kw):
        cur = json.loads(self.ctl.read_text()) if self.ctl.exists() else {}
        cur.update(kw)
        self.ctl.write_text(json.dumps(cur))

    def start(self):
        env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1]))
        self.proc = subprocess.Popen([sys.executable, "-m", "opslab.provider20", str(self.port), self.name, str(self.ctl)],
                                     env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", self.port), 0.1).close(); return self
            except OSError:
                time.sleep(0.05)
        raise RuntimeError("provider did not start")

    def kill(self):
        if self.proc:
            self.proc.kill(); self.proc.wait(); self.proc = None

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}/v1/messages"


class Breaker:
    def __init__(self, rate_rule=False):
        self.state, self.consec, self.opened_at, self.recent, self.rate_rule = "closed", 0, None, [], rate_rule
        self.opened_calls, self.events, self.open_consec = [], [], []

    def allow(self, now):
        if self.state == "deprecated":
            return False
        if self.state == "open" and now - self.opened_at >= HALF_OPEN_S:
            self.state = "half-open"; self.events.append(("half-open", now))
        return self.state in ("closed", "half-open")

    def record(self, ok, now, call_no):
        self.recent = (self.recent + [ok])[-10:]
        if ok:
            self.consec = 0
            if self.state == "half-open":
                self.state = "closed"; self.events.append(("closed", now))
            return
        self.consec += 1
        rate_trip = self.rate_rule and len(self.recent) == 10 and self.recent.count(False) >= 3
        if self.state == "half-open" or self.consec >= CONSEC or rate_trip:
            if self.state != "open":
                self.events.append(("open", now)); self.opened_calls.append(call_no); self.open_consec.append(self.consec)
            self.state, self.opened_at = "open", now


def call(url, body, timeout=TIMEOUT):
    """One HTTP call. Returns (kind, payload, headers): ok, timeout, conn, http5xx, ratelimit, deprecated, error."""
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return "ok", json.loads(r.read()), {}
    except urllib.error.HTTPError as e:
        payload = json.loads(e.read() or b"{}")
        if e.code == 429:
            return "ratelimit", payload, {"retry_after": float(e.headers.get("Retry-After", "1"))}
        if e.code == 404 and payload.get("error", {}).get("type") == "model_not_found":
            return "deprecated", payload, {}
        return ("http5xx" if e.code >= 500 else "error"), payload, {"code": e.code}
    except (socket.timeout, TimeoutError):
        return "timeout", None, {}
    except urllib.error.URLError as e:
        return ("timeout" if isinstance(e.reason, (socket.timeout, TimeoutError)) else "conn"), None, {}


class Agent:
    """The ladder: L0 primary, L1 secondary, L2 rules, L3 page."""

    def __init__(self, primary: Provider, second: Provider, model=PRIMARY_ID, fix1=False):
        self.rungs = [("L0", primary, model), ("L1", second, SECOND_ID)]
        self.br = {"L0": Breaker(rate_rule=fix1), "L1": Breaker(rate_rule=fix1)}
        self.fix1, self.calls, self.log, self.pages, self.nonce = fix1, 0, [], [], 0

    def _one(self, rung, body):
        """A call with the declared retry rules. Returns (ok, payload, n_attempts, retry_waits)."""
        name, prov, model = rung
        body = dict(body, model=model)
        attempts, waits, retried_timeout = 0, [], False
        while True:
            self.nonce += 1; attempts += 1; self.calls += 1
            t0 = time.time()
            kind, payload, h = call(prov.url, dict(body, nonce=f"{self.nonce}"))
            self.log.append({"rung": name, "kind": kind, "s": round(time.time() - t0, 3), "attempt": attempts})
            if kind == "ok":
                return "ok", payload, attempts, waits
            if kind == "deprecated":
                return "deprecated", payload, attempts, waits
            if kind == "ratelimit" and len(waits) < 2 and h["retry_after"] <= 2.0:
                waits.append(h["retry_after"]); time.sleep(h["retry_after"]); continue
            if kind in ("timeout", "http5xx") and not retried_timeout:
                retried_timeout = True; continue
            return kind, payload, attempts, waits

    def _step(self, body):
        """Ask the first allowed rung; fall through on failure. Returns (rung_name or None, payload)."""
        for rung in self.rungs:
            name = rung[0]
            if not self.br[name].allow(time.time()):
                continue
            if self.fix1 and name == "L0" and self.br["L1"].allow(time.time()):
                res = self._hedged(rung, self.rungs[1], body)
                if res:
                    return res
                continue
            kind, payload, att, waits = self._one(rung, body)
            if kind == "deprecated":
                self.br[name].state = "deprecated"
                self.pages.append({"kind": "deprecation", "rung": name, "message": payload["error"]["message"]})
                continue
            self.br[name].record(kind == "ok", time.time(), self.calls)
            if kind == "ok":
                return name, payload
        return None, None

    def _hedged(self, r0, r1, body):
        """FIX-1: send to L0; if no answer within 0.4 s, also send to L1; first success wins."""
        out, done = {}, threading.Event()

        def go(r):
            kind, payload, att, waits = self._one(r, body)
            out[r[0]] = (kind, payload)
            if kind == "ok":
                done.set()
        t0 = threading.Thread(target=go, args=(r0,)); t0.start()
        done.wait(0.4)
        if "L0" in out and out["L0"][0] == "ok":
            self.br["L0"].record(True, time.time(), self.calls); return "L0", out["L0"][1]
        t1 = threading.Thread(target=go, args=(r1,)); t1.start()
        done.wait(3.0); t1.join(3.0)
        if t0.is_alive():
            t0.join(3.0)
        k0 = out.get("L0", ("timeout", None))[0]
        self.br["L0"].record(k0 == "ok", time.time(), self.calls)
        if "L1" in out:
            self.br["L1"].record(out["L1"][0] == "ok", time.time(), self.calls)
        for n in ("L0", "L1"):
            if n in out and out[n][0] == "ok":
                return n, out[n][1]
        return None

    def investigate(self, inc, hook=None):
        t0, tools, served = time.time(), [], []
        for step, tool in (("plan", "metrics"), ("analyse", "logs"), ("conclude", None)):
            if hook:
                hook(step)
            rung, payload = self._step({"step": step, "incident": {"id": inc["id"], "type": inc["type"]}})
            served.append(rung)
            if rung is None:
                break
            if tool and tool not in tools:
                tools.append(tool)        # tool results are kept in the investigation's state across a switch
        if served[-1] in ("L0", "L1") and len(served) == 3:
            cause, by = payload["cause"], served[-1]
        else:
            d, _ = S.diagnose(inc["tel"])
            cause, by = d, "L2"
            if d == "abstain":
                by = "L3"; self.pages.append({"kind": "human", "incident": inc["id"]})
        return {"id": inc["id"], "type": inc["type"], "cause": cause, "correct": cause == inc["type"], "by": by,
                "steps": served, "tools": tools, "tool_calls": len(tools), "s": round(time.time() - t0, 3)}


def sample(n, seed, day_max=120):
    incs = [i for i in S.incidents() if i["day"] < day_max]
    rng = random.Random(seed)
    return rng.sample(incs, n)


def acc(rows):
    return round(sum(r["correct"] for r in rows) / max(1, len(rows)), 4)


def p90(xs):
    return round(float(np.percentile(xs, 90)), 3) if xs else None


# ---------------- steps ----------------

def M1(P, Q):
    incs = sample(400, 1)
    out = {}
    for name, prov, model in (("L0", P, PRIMARY_ID), ("L1", Q, SECOND_ID)):
        ok = 0
        for i in incs:
            kind, payload, _ = call(prov.url, {"model": model, "step": "conclude", "incident": {"id": i["id"], "type": i["type"]}})
            ok += kind == "ok" and payload["cause"] == i["type"]
        out[name] = round(ok / len(incs), 4)
    rules = [S.diagnose(i["tel"])[0] for i in incs]
    answered = [(d, i) for d, i in zip(rules, incs) if d != "abstain"]
    out["L2"] = {"accuracy_answered": round(sum(d == i["type"] for d, i in answered) / len(answered), 4),
                 "accuracy_all": round(sum(d == i["type"] for d, i in answered) / len(incs), 4),
                 "abstention": round(1 - len(answered) / len(incs), 4)}
    return out


def M2(P, Q):
    incs = sample(120, 2)
    a = Agent(P, Q)
    rows, killed_at = [], {}
    base = []
    for k, inc in enumerate(incs, 1):
        hook = None
        if k == 40:
            def hook(step):
                if step == "analyse" and not killed_at:
                    P.kill(); killed_at["call"] = a.calls
        if k == 91:
            P.start()
            time.sleep(HALF_OPEN_S + 0.5)          # let the half-open window arrive
        r = a.investigate(inc, hook); r["k"] = k
        rows.append(r)
    return a, rows, killed_at


def M3(P, Q):
    incs = sample(60, 3)
    P.kill(); Q.kill()
    a = Agent(P, Q)
    rows = [a.investigate(i) for i in incs]
    P.start(); Q.start()
    return a, rows


def M4(P, Q, fix1=False):
    incs = sample(120, 4)
    P.control(mode="brownout")
    a = Agent(P, Q, fix1=fix1)
    rows = [a.investigate(i) for i in incs]
    P.control(mode="up")
    return a, rows


def M5(P, Q):
    incs = sample(60, 5)
    P.control(mode="ratelimit")
    a = Agent(P, Q)
    rows = [a.investigate(i) for i in incs]
    P.control(mode="up")
    return a, rows


def M6(P, Q):
    incs = S.incidents()
    out = {}
    # pinned agent, days 25 to 35
    pinned = Agent(P, Q, model=PRIMARY_ID)
    prow = []
    for d in range(25, 36):
        P.control(day=d, deprecated=[PRIMARY_ID] if d >= 30 else [])
        Q.control(day=d)
        for i in [x for x in incs if x["day"] == d]:
            r = pinned.investigate(i); r["day"] = d; prow.append(r)
    first_after = next((r for r in prow if r["day"] >= 30), None)
    out["pinned"] = {"pages": pinned.pages, "first_after_day30": first_after,
                     "served_after": sorted({r["by"] for r in prow if r["day"] >= 30}),
                     "deprecated_calls": sum(1 for x in pinned.log if x["kind"] == "deprecated"),
                     "outage_class_calls": sum(1 for x in pinned.log if x["kind"] in ("conn", "timeout", "http5xx"))}
    P.control(deprecated=[])
    # alias agent, days 35 to 59; canary of 20 fixed incidents (four configuration drift)
    pool = [x for x in incs if x["day"] < 30]
    rng = random.Random(6)
    canary = rng.sample([x for x in pool if x["type"] == "config-drift"], 4) + rng.sample([x for x in pool if x["type"] != "config-drift"], 16)
    alias_agent = Agent(P, Q, model=ALIAS)
    daily, prod = [], []
    for d in range(35, 60):
        P.control(day=d, alias={ALIAS: "kestrel-large-2026-09" if d >= 45 else PRIMARY_ID})
        ok = 0
        for c in canary:
            kind, payload, _ = call(P.url, {"model": ALIAS, "step": "conclude", "incident": {"id": c["id"], "type": c["type"]}, "nonce": f"c{d}"})
            ok += kind == "ok" and payload["cause"] == c["type"]
        daily.append({"day": d, "canary_acc": ok / 20})
        for i in [x for x in incs if x["day"] == d]:
            r = alias_agent.investigate(i); r["day"] = d; prod.append(r)
    fires = [daily[j]["day"] for j in range(1, len(daily)) if daily[j]["canary_acc"] < 0.85 and daily[j - 1]["canary_acc"] < 0.85]
    out["alias"] = {"canary": daily, "canary_fires": fires,
                    "prod_acc_35_44": acc([r for r in prod if r["day"] < 45]),
                    "prod_acc_45_59": acc([r for r in prod if r["day"] >= 45]),
                    "prod_cfg_acc_35_44": acc([r for r in prod if r["day"] < 45 and r["type"] == "config-drift"]),
                    "prod_cfg_acc_45_59": acc([r for r in prod if r["day"] >= 45 and r["type"] == "config-drift"]),
                    "n_prod": len(prod)}
    P.control(alias={}, day=0); Q.control(day=0)
    return out


def M7(seed=2026, years=200):
    """Calculation, labelled: two providers at 99.5% monthly availability each, outage lengths lognormal median 40 min.
    Correlation: with probability rho an outage of A is a shared-dependency outage that also takes B down."""
    rng = np.random.default_rng(seed)
    minutes = 365 * 24 * 60
    mean_len = 40 * math.exp(0.8 ** 2 / 2)
    rate = 0.005 * minutes / mean_len            # outages a year per provider for 99.5%
    out = {}
    for rho in (0.0, 0.3, 0.6):
        joint, a_down, b_down = 0.0, 0.0, 0.0
        for _ in range(years):
            def outages():
                n = rng.poisson(rate)
                st = rng.uniform(0, minutes, n); ln = rng.lognormal(math.log(40), 0.8, n)
                return list(zip(st, st + ln))
            A = outages()
            shared = [o for o in A if rng.random() < rho]
            B = outages()
            B = B[:max(0, len(B) - len(shared))] + shared       # keep B's total outage rate the same
            a_down += sum(e - s for s, e in A); b_down += sum(e - s for s, e in B)
            ev = sorted([(s, 1, "A") for s, e in A] + [(e, -1, "A") for s, e in A] + [(s, 1, "B") for s, e in B] + [(e, -1, "B") for s, e in B])
            ca = cb = 0; last = None
            for t, dlt, w in ev:
                if last is not None and ca > 0 and cb > 0:
                    joint += t - last
                if w == "A":
                    ca += dlt
                else:
                    cb += dlt
                last = t
        out[str(rho)] = {"A_unavail_pct": round(100 * a_down / (years * minutes), 4), "B_unavail_pct": round(100 * b_down / (years * minutes), 4),
                         "joint_unavail_pct": round(100 * joint / (years * minutes), 5), "joint_minutes_per_year": round(joint / years, 1)}
    return out
