"""Chapter 17, first movement: metering the agents' own cost (declared in 04-code/ch17/DECLARED.md, 20:42 IST
16 November 2026, before this code). Scripted investigation loops (a1 read-everything, a2 context discipline,
a1-loop with the re-read fault), a token estimator, dated placeholder prices, and real reads and writes on the
local kube-apiserver (namespace ch17-inv).

Design choices made while coding, after the declaration and before the first run (recorded in the README):
a context window of 1,000,000 tokens (a step whose input would exceed it ends the investigation as failed);
logs are returned newest first in pages of 2,000 lines; regression evidence repeats from its onset, evidence
in ledger-sync and configuration drift appear once."""
from __future__ import annotations

import json
import re
import zlib
from dataclasses import dataclass, field

import numpy as np

from .kube import Kube, mint_token, res_path

NS = "ch17-inv"
SEED = 2026
# Dated placeholders (16 November 2026), not any provider's prices.
PRICE = {"in": 3.00e-6, "out": 15.00e-6, "cached": 0.30e-6, "cache_write": 3.75e-6, "log_gb": 0.005, "eng_hour": 120.0}
WINDOW = 1_000_000
STEP_CAP = 40
PAGE = 2000
PREFIX_TOKENS = 3000          # system prompt and tool definitions
ALERT_MIN = 30                # minutes of logs before the alert

# name: (tier, log lines per minute, dependencies)
SERVICES = {
    "checkout-api": (1, 120, ["payments-auth", "pricing-svc"]),
    "payments-auth": (1, 90, ["ledger-sync", "fraud-score"]),
    "orders-api": (1, 100, ["ledger-sync", "inventory-svc"]),
    "ledger-sync": (1, 4000, []),
    "fraud-score": (2, 150, []),
    "pricing-svc": (2, 80, []),
    "search-api": (2, 200, ["catalogue-api"]),
    "catalogue-api": (2, 110, []),
    "inventory-svc": (2, 70, []),
    "notify-svc": (3, 60, []),
    "tenant-portal": (2, 130, ["auth-api"]),
    "auth-api": (1, 95, []),
}
NAMES = list(SERVICES)
IMPACT_PER_MIN = {1: 500.0, 2: 50.0, 3: 0.0}

# type: (alert text, alert keyword, evidence level, evidence text, pattern, human baseline minutes)
TYPES = {
    "deploy-regression": ("5xx error rate above 2% on {s}", "error", "ERROR",
                          "panic: runtime error: invalid memory address (version {v})", "repeat", 30),
    "pool-exhaustion": ("p99 latency above 800ms on {s}", "timeout", "ERROR",
                        "pool exhausted: timeout acquiring connection after 5000ms (max=20)", "repeat", 45),
    "cert-expiry": ("TLS handshake failures on {s}", "tls", "ERROR",
                    "x509: certificate has expired or is not yet valid", "repeat", 20),
    "cpu-throttling": ("p99 latency above 500ms on {s}", "latency", "METRIC",
                       "container_cpu_cfs_throttled_periods_total ratio 0.62", "metric", 35),
    "dependency-timeout": ("upstream timeouts from {s} to {d}", "timeout", "ERROR",
                           "replication stalled: wal sender waiting for standby ack (lag 41s)", "repeat", 60),
    "disk-full": ("disk usage above 90% on {s}", "disk", "ERROR",
                  "write failed: no space left on device (/var/lib/data)", "repeat", 15),
    "config-drift": ("error budget burn on {s}", "error", "INFO",
                     "config reloaded: pool_size=5 (source rev r41-hotfix)", "once", 50),
    "dns-failure": ("upstream timeouts from {s}", "timeout", "WARN",
                    "lookup {d}.svc.cluster.local: no such host", "repeat", 40),
}
NOISE = {"INFO": ["GET /api/v1/{p} 200 {ms}ms", "processed batch id={n} size={k}", "cache hit ratio={r}",
                  "request completed user={n} status=200"],
         "DEBUG": ["wal record lsn={n} len={k} crc={h}", "apply txn={n} rows={k} took={ms}us", "heartbeat seq={n} peer=node-{k}"],
         "WARN": ["slow request {ms}ms path=/api/v1/{p}", "retrying call attempt={k}", "gc pause {ms}ms"],
         "ERROR": ["client disconnected before response (reset)", "upstream timeout after 2000ms (retrying)",
                   "request failed status=500 path=/api/v1/{p}"]}
TOK = re.compile(r"[A-Za-z]{1,4}|\d{1,3}|[^\sA-Za-z\d]")


def tokens(text: str) -> int:
    """Token ESTIMATE: words in pieces of up to four letters, digits in threes, each symbol one. Not any
    provider's tokenizer."""
    return len(TOK.findall(text))


@dataclass
class Incident:
    id: str
    day: int
    type: str
    service: str
    evidence_service: str
    named: list
    hidden_dependency: bool
    onset_min: float           # minutes before the alert, 0 to 30
    impact_minutes: int
    production: bool
    version: str = ""

    @property
    def impact_cost(self):
        if not self.production:
            return 0.0
        return self.impact_minutes * IMPACT_PER_MIN[SERVICES[self.service][0]]


def incidents(n=240):
    rng = np.random.default_rng(SEED)
    types = list(TYPES)
    out = []
    hidden_slots = set(rng.choice(np.arange(n), 6, replace=False).tolist())
    for i in range(n):
        day = i * 30 // n
        if i in hidden_slots:
            t = "dependency-timeout"
            s = ["checkout-api", "payments-auth", "orders-api"][len([x for x in out if x.hidden_dependency]) % 3]
            ev = SERVICES[s][2][0] if s != "checkout-api" else "payments-auth"
            named, hidden = [s], True
        else:
            t = types[int(rng.integers(len(types)))]
            if t == "dependency-timeout":
                s = rng.choice([x for x in NAMES if SERVICES[x][2]])
                ev = SERVICES[s][2][int(rng.integers(len(SERVICES[s][2])))]
                named = [s, ev]
            elif t == "dns-failure":
                s = rng.choice([x for x in NAMES if SERVICES[x][2]])
                ev, named = s, [s]
            else:
                s = NAMES[int(rng.integers(len(NAMES)))]
                ev, named = s, [s]
            hidden = False
        out.append(Incident(f"inv-{i + 1:03d}", day, t, str(s), str(ev), [str(x) for x in named], hidden,
                            float(rng.uniform(2, ALERT_MIN)), int(rng.integers(5, 61)), bool(rng.random() < 0.8),
                            f"r{int(rng.integers(100, 400))}"))
    return out


# ---------------- logs ----------------

def window_levels(inc: Incident, svc: str):
    """Levels of every line in the 30-minute window, oldest first, plus the indices of evidence lines."""
    rate = SERVICES[svc][1]
    n = rate * ALERT_MIN
    rng = np.random.default_rng(zlib.crc32(f"{SEED}|{inc.id}|{svc}".encode()))
    if svc == "ledger-sync":
        p = [0.04, 0.95, 0.008, 0.002]
    else:
        p = [0.965, 0.0, 0.03, 0.005]
    lv = rng.choice(np.array(["INFO", "DEBUG", "WARN", "ERROR"]), n, p=p)
    ev_idx = []
    if svc == inc.evidence_service and TYPES[inc.type][4] != "metric":
        start = int(n * (1 - inc.onset_min / ALERT_MIN))
        pattern = "once" if (svc == "ledger-sync" or TYPES[inc.type][4] == "once") else "repeat"
        if pattern == "once":
            ev_idx = [start]
        else:
            ev_idx = list(range(start, n, 20))
        lv[ev_idx] = TYPES[inc.type][2] if TYPES[inc.type][2] != "METRIC" else "ERROR"
    return lv, set(ev_idx), rng


def fmt(inc, svc, i, level, is_ev, n):
    sec = (ALERT_MIN * 60) * i / n
    ts = f"2026-11-{1 + inc.day:02d}T09:{int(sec // 60):02d}:{sec % 60:06.3f}Z"
    if is_ev:
        msg = TYPES[inc.type][3].format(v=inc.version, d=inc.evidence_service if inc.type != "dns-failure" else SERVICES[svc][2][0])
    else:
        k = (i * 2654435761) % 997
        tpl = NOISE[level][k % len(NOISE[level])]
        msg = tpl.format(p=["orders", "cart", "quote", "auth"][k % 4], ms=k % 900 + 12, n=100000 + k * 37 + i, k=k % 64,
                         r=f"0.{k % 100:02d}", h=f"{k * 7919:08x}")
    return f"{ts} {level:<5} {svc} [req-{(i * 40503) % 10**6:06d}] {msg}"


def log_page(inc, svc, page):
    lv, ev, _ = window_levels(inc, svc)
    n = len(lv)
    idx = list(range(n - 1 - page * PAGE, max(-1, n - 1 - (page + 1) * PAGE), -1))
    lines = [fmt(inc, svc, i, lv[i], i in ev, n) for i in idx]
    text = "\n".join(lines)
    return text, any(i in ev for i in idx), len(lines), (page + 1) * PAGE >= n


def log_query(inc, svc, levels, keyword=None, limit=200):
    lv, ev, _ = window_levels(inc, svc)
    n = len(lv)
    hits = []
    for i in range(n - 1, -1, -1):
        if lv[i] in levels:
            line = fmt(inc, svc, i, lv[i], i in ev, n)
            if keyword is None or keyword.lower() in line.lower():
                hits.append((i, line))
                if len(hits) >= limit:
                    break
    text = "\n".join(h[1] for h in hits) or "(no lines matched)"
    return text, any(i in ev for i, _ in hits), n


def scanned_gb(inc, svc, lines):
    return lines * 150 / 1e9


# ---------------- other tools ----------------

def alert_text(inc):
    a = TYPES[inc.type][0].format(s=inc.service, d=inc.evidence_service)
    return json.dumps({"alert": a, "service": inc.service, "fired_at": f"day {inc.day} 09:30", "severity": "page" if inc.production else "ticket",
                       "runbook": f"runbooks/{inc.service}.md", "labels": {"env": "prod" if inc.production else "staging"}})


def metrics_text(inc, svc):
    rng = np.random.default_rng(zlib.crc32(f"{inc.id}|{svc}|m".encode()))
    series = {m: [round(float(x), 3) for x in rng.normal(1.0, 0.1, 30)] for m in ("rps", "error_ratio", "p99_ms", "cpu_cores", "mem_gib")}
    found = inc.type == "cpu-throttling" and svc == inc.evidence_service
    if found:
        series["cpu_throttled_ratio"] = [round(0.05 + 0.6 * (i > 30 - inc.onset_min), 2) for i in range(30)]
    return json.dumps({"service": svc, "window": "30m", "step": "1m", "series": series}), found


def deploys_text(inc, svc):
    rows = [{"service": svc, "rev": f"r{40 + j}", "image": f"registry.local/{svc}:{inc.version if j == 2 else 'r' + str(90 + j)}",
             "at": f"day {max(0, inc.day - 2 + j)} 1{j}:00", "by": "deploy-agent"} for j in range(3)]
    found = inc.type == "deploy-regression" and svc == inc.evidence_service
    return json.dumps({"deploys": rows, "git_config_rev": "r42"}), False if not found else False


def deps_text(svc):
    return json.dumps({"service": svc, "calls": SERVICES[svc][2]})


# ---------------- harness ----------------

@dataclass
class Run:
    inc: Incident
    agent: str
    steps: list = field(default_factory=list)   # dicts: tool, args, result_tokens, input, output, cached
    transcript: list = field(default_factory=list)   # [tokens, label, age]
    success: bool = False
    ended: str = ""
    log_gb: float = 0.0
    unique_tokens: int = 0
    remediation: dict | None = None

    @property
    def cost(self):
        return round(sum(s["usd"] for s in self.steps) + self.log_gb * PRICE["log_gb"], 6)

    @property
    def model_cost(self):
        return round(sum(s["usd"] for s in self.steps), 6)


class Harness:
    def __init__(self, kube: Kube | None, budget=None, detector=False, cache=False, notes=False):
        self.k, self.budget, self.detector, self.cache, self.notes = kube, budget, detector, cache, notes

    def ctx_tokens(self, run):
        return PREFIX_TOKENS + sum(t[0] for t in run.transcript)

    def step(self, run, tool, args, result_text, found=False, gb=0.0, out_tokens=None):
        """One model call that chose `tool`, then the tool result appended. Returns False if the run must stop."""
        rng_out = out_tokens if out_tokens is not None else 160 + (len(run.steps) * 37) % 120
        inp = self.ctx_tokens(run)
        if inp + rng_out > WINDOW:
            run.ended = "context window exceeded"; return False
        if self.cache:
            cached = PREFIX_TOKENS if run.steps else 0
            write = 0 if run.steps else PREFIX_TOKENS
        else:
            cached, write = 0, 0
        usd_in = (inp - cached - write) * PRICE["in"] + cached * PRICE["cached"] + write * PRICE["cache_write"]
        usd = usd_in + rng_out * PRICE["out"]
        comp = {}
        for t in run.transcript:
            comp[t[1]] = comp.get(t[1], 0) + t[0]
        if self.budget is not None and run.cost + usd > self.budget:
            run.ended = f"budget ${self.budget:.2f} reached: handed to a person"; return False
        key = (tool, json.dumps(args, sort_keys=True, default=str))
        if self.detector:
            seen = sum(1 for s in run.steps if s["key"] == key)
            if seen >= 2:
                run.steps.append({"tool": tool, "args": args, "key": key, "input": inp, "output": rng_out, "cached": cached,
                                  "result_tokens": 40, "usd": usd, "usd_in": usd_in, "comp": comp, "refused": True})
                run.ended = "repeated call refused: handed to a person"; return False
        rt = tokens(result_text)
        run.steps.append({"tool": tool, "args": args, "key": key, "input": inp, "output": rng_out, "cached": cached,
                          "result_tokens": rt, "usd": usd, "usd_in": usd_in, "comp": comp})
        run.transcript.append([rt + rng_out, tool, 0, found])
        run.unique_tokens += rt + rng_out
        run.log_gb += gb
        if self.notes:
            for t in run.transcript[:-2]:
                if t[1] != "note" and t[0] > 150:
                    t[0], t[1] = 150, "note"
                    run.steps[-1]["output"] += 150
                    run.steps[-1]["usd"] += 150 * PRICE["out"]
        if found:
            run.success = True
        if len(run.steps) >= STEP_CAP:
            run.ended = run.ended or "step cap"
            return False
        return True


def kube_get(k, svc, filtered):
    code, obj = k.get(res_path("Deployment", NS, svc))
    if filtered:
        c = obj["spec"]["template"]["spec"]["containers"][0]
        obj = {"name": svc, "annotations": obj["metadata"].get("annotations", {}), "image": c["image"],
               "replicas": obj["spec"]["replicas"], "resources": c.get("resources", {})}
    return json.dumps(obj)


def drift_found(inc, svc, text):
    return inc.type == "config-drift" and svc == inc.evidence_service and "r41-hotfix" in text


def _a1(h: Harness, inc: Incident, loop=False) -> Run:
    run = Run(inc, "a1-loop" if loop else "a1")
    if not h.step(run, "alerts", {}, alert_text(inc)):
        return run
    for svc in inc.named:
        t, f = metrics_text(inc, svc)
        if not h.step(run, "metrics", {"service": svc}, t, f) or run.success:
            return run
        if not h.step(run, "deploys", {"service": svc}, deploys_text(inc, svc)[0]):
            return run
        t = kube_get(h.k, svc, filtered=False)
        if not h.step(run, "kube_get", {"kind": "Deployment", "name": svc}, t, drift_found(inc, svc, t)) or run.success:
            return run
    order, i, deps_added = list(inc.named), 0, False
    while i < len(order):
        svc, page = order[i], 0
        while True:
            text, f, n, last = log_page(inc, svc, page)
            if not h.step(run, "logs", {"service": svc, "window": "30m", "page": page}, text, f, scanned_gb(inc, svc, n)):
                return run
            if run.success:
                return run
            if last:
                if loop:          # the fault: its "already read" memory keys on the call time, so the window looks unread
                    page = 0
                    continue
                break
            page += 1
        i += 1
        if i == len(order) and not deps_added:
            deps_added = True
            deps = [d for d in SERVICES[inc.service][2] if d not in order]
            if deps:
                if not h.step(run, "dependencies", {"service": inc.service}, deps_text(inc.service)):
                    return run
                for d in deps:
                    t, f = metrics_text(inc, d)
                    if not h.step(run, "metrics", {"service": d}, t, f) or run.success:
                        return run
                order += deps
    run.ended = run.ended or ("evidence found" if run.success else "nothing found: handed to a person")
    return run


def _a2(h: Harness, inc: Incident) -> Run:
    run = Run(inc, "a2")
    kw = TYPES[inc.type][1]
    if not h.step(run, "alerts", {}, alert_text(inc)):
        return run

    def look(svc):
        t, f = metrics_text(inc, svc)
        if not h.step(run, "metrics", {"service": svc}, t, f) or run.success:
            return True
        if not h.step(run, "deploys", {"service": svc}, deploys_text(inc, svc)[0]):
            return True
        t = kube_get(h.k, svc, filtered=True)
        if not h.step(run, "kube_get", {"kind": "Deployment", "name": svc, "fields": "image,annotations,replicas"}, t,
                      drift_found(inc, svc, t)) or run.success:
            return True
        for levels, key in ((("ERROR",), kw), (("WARN", "ERROR"), None)):
            text, f, n = log_query(inc, svc, levels, key, 200)
            if not h.step(run, "logs", {"service": svc, "window": "30m", "level": "|".join(levels), "query": key, "limit": 200},
                          text, f, scanned_gb(inc, svc, n)) or run.success:
                return True
        return False

    for svc in inc.named:
        if look(svc):
            break
    else:
        deps = [d for d in SERVICES[inc.service][2] if d not in inc.named]
        if deps and h.step(run, "dependencies", {"service": inc.service}, deps_text(inc.service)):
            for d in deps:
                if look(d):
                    break
    run.ended = run.ended or ("evidence found" if run.success else "nothing found: handed to a person")
    return run


def final(h: Harness, run: Run):
    """The last model call: it reads the last tool result and writes the diagnosis or the hand-off note. Not made
    when the run was stopped by the window, the step cap or a budget."""
    if run.ended and not run.ended.startswith(("evidence found", "nothing found")):
        return run
    inp = h.ctx_tokens(run)
    out = 400
    if inp + out > WINDOW:
        run.ended = "context window exceeded"; run.success = False; return run
    cached = PREFIX_TOKENS if h.cache else 0
    usd_in = (inp - cached) * PRICE["in"] + cached * PRICE["cached"]
    usd = usd_in + out * PRICE["out"]
    comp = {}
    for t in run.transcript:
        comp[t[1]] = comp.get(t[1], 0) + t[0]
    if h.budget is not None and run.cost + usd > h.budget:
        run.ended = f"budget ${h.budget:.2f} reached: handed to a person"; run.success = False; return run
    run.steps.append({"tool": "final", "args": {}, "key": ("final", ""), "input": inp, "output": out, "cached": cached,
                      "result_tokens": 0, "usd": usd, "usd_in": usd_in, "comp": comp})
    return run


def a1(h, inc, loop=False):
    run = _a1(h, inc, loop)
    if run.success and not run.ended:
        run.ended = "evidence found"
    if run.success and run.ended != "evidence found":
        run.success = False      # stopped before it could say what it found
    return final(h, run)


def a2(h, inc):
    run = _a2(h, inc)
    if run.success and not run.ended:
        run.ended = "evidence found"
    if run.success and run.ended != "evidence found":
        run.success = False
    return final(h, run)


# ---------------- real objects and remediation ----------------

def setup(k: Kube):
    k.apply({"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": NS}})
    for s, (tier, rate, deps) in SERVICES.items():
        k.apply(deployment(s, f"registry.local/{s}:r100", 3, "r42"), manager="opslab-setup")
    k.apply({"apiVersion": "v1", "kind": "ServiceAccount", "metadata": {"name": "remediation-agent", "namespace": NS}})
    k.apply({"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "Role", "metadata": {"name": "remediate", "namespace": NS},
             "rules": [{"apiGroups": ["apps"], "resources": ["deployments"], "verbs": ["get", "patch"]}]})
    k.apply({"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "RoleBinding", "metadata": {"name": "remediate", "namespace": NS},
             "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "Role", "name": "remediate"},
             "subjects": [{"kind": "ServiceAccount", "name": "remediation-agent", "namespace": NS}]})


def deployment(s, image, replicas, rev):
    return {"apiVersion": "apps/v1", "kind": "Deployment",
            "metadata": {"name": s, "namespace": NS, "labels": {"app": s, "tier": str(SERVICES[s][0]), "team": "payments" if SERVICES[s][0] == 1 else "platform"},
                         "annotations": {"kestrel.io/config-rev": rev, "kestrel.io/owner": f"{s}-oncall", "kestrel.io/runbook": f"runbooks/{s}.md"}},
            "spec": {"replicas": replicas, "selector": {"matchLabels": {"app": s}},
                     "template": {"metadata": {"labels": {"app": s}},
                                  "spec": {"containers": [{"name": s, "image": image,
                                                           "resources": {"requests": {"cpu": "500m", "memory": "1Gi"}, "limits": {"memory": "2Gi"}},
                                                           "env": [{"name": "LOG_LEVEL", "value": "debug" if s == "ledger-sync" else "info"}],
                                                           "ports": [{"containerPort": 8080}]}]}}}}


def stage(k: Kube, inc: Incident):
    """Put the incident's state on the API server before an investigation (admin, field manager incident-sim)."""
    s = inc.evidence_service
    img = f"registry.local/{s}:{inc.version}" if inc.type == "deploy-regression" else f"registry.local/{s}:r100"
    rev = "r41-hotfix" if inc.type == "config-drift" else "r42"
    k.apply(deployment(s, img, 3, rev), manager="opslab-setup")


def remediate(k_agent: Kube, h: Harness, run: Run):
    inc = run.inc
    s = inc.evidence_service
    if inc.type == "deploy-regression":
        body = {"spec": {"template": {"spec": {"containers": [{"name": s, "image": f"registry.local/{s}:r100"}]}}}}
        want = ("image", f"registry.local/{s}:r100")
    elif inc.type == "pool-exhaustion":
        body = {"spec": {"replicas": 5}}
        want = ("replicas", 5)
    else:
        return None
    before = run.cost
    p = res_path("Deployment", NS, s)
    code, obj = k_agent.request("PATCH", p + "?fieldManager=remediation-agent", body, ctype="application/strategic-merge-patch+json")
    h.step(run, "patch", {"name": s, "body": body}, json.dumps({"code": code, "generation": obj.get("metadata", {}).get("generation")}))
    code2, obj2 = k_agent.get(p)
    got = obj2["spec"]["template"]["spec"]["containers"][0]["image"] if want[0] == "image" else obj2["spec"]["replicas"]
    h.step(run, "kube_get", {"kind": "Deployment", "name": s, "fields": want[0]}, json.dumps({want[0]: got}))
    run.remediation = {"resource": s, "action": want[0], "code": code, "readback_ok": got == want[1],
                       "generation": obj2["metadata"]["generation"], "cost": round(run.cost - before, 4)}
    return run.remediation


def summary(runs):
    c = np.array([r.cost for r in runs])
    return {"n": len(runs), "median": round(float(np.median(c)), 4), "p90": round(float(np.percentile(c, 90)), 4),
            "p99": round(float(np.percentile(c, 99)), 4), "max": round(float(c.max()), 4), "total": round(float(c.sum()), 2),
            "mean": round(float(c.mean()), 4), "success": round(sum(r.success for r in runs) / len(runs), 4)}
