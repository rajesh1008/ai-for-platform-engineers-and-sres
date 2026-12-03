"""Chapter 16, second movement: the cost estate, the cost agents (c1, c2, c3), execution on the real API
server, the GitOps sync stand-in, verification after the change, reporting and the commitment.

Declared in 04-code/ch16/DECLARED.md (20:01 IST, amended 20:02 IST, both before this file was written).
Prices and the commitment contract are placeholders, not any provider's real prices."""
from __future__ import annotations

import copy
import json
import time
from datetime import date, timedelta

import numpy as np

from .kube import Kube

NS = "ch16-cost"
CPU_H, MEM_H = 0.031, 0.0042          # $ per core-hour and per GiB-hour (placeholders)
HOURS_MONTH = 730
PRE_START = date(2026, 10, 13)        # 35 days before the change
CHANGE_DAY = date(2026, 11, 17)
PRE_H, POST_H = 35 * 24, 30 * 24
SMP = "application/strategic-merge-patch+json"
CLOUD_PRICE = {"volume": 0.12, "load-balancer": 0.75, "address": 0.15, "snapshot": 0.02, "env": 0.0}  # $/day per unit


def dpath(n=None):
    return f"/apis/apps/v1/namespaces/{NS}/deployments" + (f"/{n}" if n else "")


SRC = f"/api/v1/namespaces/{NS}/configmaps/gitops-source"


# ---------------- the estate ----------------

def workloads():
    """40 Deployments: (name, planted class, cpu request, mem request GiB, replicas, profile, labels)."""
    W = []
    add = lambda n, c, cpu, mem, rep, prof, **lab: W.append({"name": n, "planted": c, "cpu": cpu, "mem": mem,
                                                             "replicas": rep, "profile": prof, "labels": lab})
    for i, n in enumerate(["legacy-export", "promo-2025", "old-recommender", "feature-flag-ui", "migration-runner",
                           "ab-test-svc"]):
        add(n, "idle", 2.0 + i % 3, 4.0 + 2 * (i % 2), 2, "idle", **({"opslab/managed-by": "gitops"} if i in (1, 4) else {}))
    add("orders-dr-standby", "trap-dr", 4.0, 8.0, 2, "idle", role="dr-standby")
    over = ["inventory-api", "pricing-api", "cart-api", "user-profile", "reviews-api", "media-resizer", "geo-lookup",
            "coupon-svc", "loyalty-api", "shipping-quote", "tax-calc", "email-render", "sitemap-gen", "fraud-features"]
    for i, n in enumerate(over):
        add(n, "oversized", 4.0 + (i % 4), 8.0 + 4 * (i % 3), 3, "steady",
            **({"opslab/managed-by": "gitops"} if i in (0, 3, 6, 9) else {}))
    add("month-end-billing", "trap-batch", 4.0, 16.0, 2, "monthend")
    add("quote-pricing-rt", "trap-bursty", 6.0, 8.0, 3, "bursty")
    add("report-gen", "clean", 3.0, 6.0, 2, "busy")
    add("report-gen-copy", "duplicated", 3.0, 6.0, 2, "lowcopy")
    add("pricing-sim", "clean", 4.0, 8.0, 2, "busy")
    add("pricing-sim-old", "duplicated", 4.0, 8.0, 2, "lowcopy")
    add("checkout-blue", "trap-bluegreen", 4.0, 8.0, 3, "busy", **{"opslab/rollout": "blue-green"})
    add("checkout-green", "trap-bluegreen", 4.0, 8.0, 3, "lowcopy", **{"opslab/rollout": "blue-green"})
    for i, n in enumerate(["api-gateway", "search-web", "auth-web", "catalogue-web", "notify-worker", "payments-web",
                           "session-store", "image-cdn-origin", "events-ingest", "metrics-relay", "ledger-reader"]):
        add(n, "clean", 2.0 + i % 3, 4.0 + 2 * (i % 2), 2, "busy" if i < 6 else "steady-busy",
            **({"opslab/autoscaled": "true"} if i < 6 else {}))
    assert len(W) == 40, len(W)
    return W


def cloud():
    C = []
    for i in range(8):
        C.append({"id": f"vol-{i:02d}", "kind": "volume", "size": 100 + 50 * i, "attached": False, "planted": "orphaned", "tags": {}})
    C.append({"id": "vol-legal-07", "kind": "volume", "size": 500, "attached": False, "planted": "trap-legal", "tags": {"retention": "legal-hold"}})
    for i in range(3):
        C.append({"id": f"lb-{i:02d}", "kind": "load-balancer", "size": 1, "backends": 0, "planted": "orphaned", "tags": {}})
    for i in range(2):
        C.append({"id": f"ip-{i:02d}", "kind": "address", "size": 1, "bound": False, "planted": "orphaned", "tags": {}})
    for i in range(3):
        C.append({"id": f"vol-live-{i:02d}", "kind": "volume", "size": 200, "attached": True, "planted": "clean", "tags": {}})
    for i in range(2):
        C.append({"id": f"lb-live-{i:02d}", "kind": "load-balancer", "size": 1, "backends": 4, "planted": "clean", "tags": {}})
    C.append({"id": "snap-policy-01", "kind": "snapshot", "size": 300, "planted": "clean", "tags": {"policy": "daily"}})
    assert len(C) == 20
    return C


def cloud_day_cost(r):
    return CLOUD_PRICE[r["kind"]] * (r["size"] / 100 if r["kind"] in ("volume", "snapshot") else 1)


def usage(w, hours, start, rng):
    """Hourly CPU (cores) and memory (GiB) used by all replicas of one workload."""
    t = np.arange(hours)
    dt = [start + timedelta(hours=int(h)) for h in t]
    hour = np.array([d.hour for d in dt]); dom_last = np.array([(d + timedelta(days=1)).month != d.month for d in dt])
    diurnal = 0.65 + 0.35 * np.sin((hour - 8) / 24 * 2 * np.pi)
    cpu_req, mem_req = w["cpu"] * w["replicas"], w["mem"] * w["replicas"]
    p = w["profile"]
    if p == "idle":
        cpu = cpu_req * 0.008 * (1 + 0.2 * rng.standard_normal(hours)); mem = mem_req * 0.05 * np.ones(hours)
    elif p in ("steady", "steady-busy"):
        f = 0.22 if p == "steady" else 0.6
        cpu = cpu_req * f * diurnal * np.exp(rng.normal(0, 0.08, hours)); mem = mem_req * (0.28 if p == "steady" else 0.7) * (1 + 0.03 * rng.standard_normal(hours))
    elif p == "busy":
        cpu = cpu_req * 0.62 * diurnal * np.exp(rng.normal(0, 0.08, hours)); mem = mem_req * 0.7 * (1 + 0.03 * rng.standard_normal(hours))
    elif p == "lowcopy":
        cpu = cpu_req * 0.12 * diurnal * np.exp(rng.normal(0, 0.1, hours)); mem = mem_req * 0.3 * (1 + 0.03 * rng.standard_normal(hours))
    elif p == "monthend":
        cpu = cpu_req * 0.15 * np.ones(hours) * np.exp(rng.normal(0, 0.05, hours)); mem = mem_req * 0.2 * (1 + 0.03 * rng.standard_normal(hours))
        cpu[dom_last] = cpu_req * 0.8; mem[dom_last] = mem_req * 0.75
    elif p == "bursty":
        cpu = cpu_req * 0.18 * diurnal * np.exp(rng.normal(0, 0.08, hours)); mem = mem_req * 0.3 * (1 + 0.03 * rng.standard_normal(hours))
        burst = rng.random(hours) < 0.03
        cpu[burst] *= 3.2
    else:
        raise ValueError(p)
    return np.clip(cpu, 0, None), np.clip(mem, 0, None)


def series(seed=2026):
    rng = np.random.default_rng(seed)
    start = date(2026, 10, 13)
    from datetime import datetime
    s0 = datetime(start.year, start.month, start.day)
    out = {}
    for w in workloads():
        c, m = usage(w, PRE_H + POST_H, s0, rng)
        out[w["name"]] = {"cpu": c, "mem": m}
    return out


def manifest(w):
    lab = {"app": w["name"], **w["labels"]}
    return {"apiVersion": "apps/v1", "kind": "Deployment",
            "metadata": {"name": w["name"], "namespace": NS, "labels": lab},
            "spec": {"replicas": w["replicas"], "selector": {"matchLabels": {"app": w["name"]}},
                     "template": {"metadata": {"labels": {"app": w["name"]}},
                                  "spec": {"containers": [{"name": "app", "image": f"registry.kestrel.example/{w['name']}:1",
                                                           "resources": {"requests": {"cpu": f"{w['cpu']:g}", "memory": f"{w['mem']:g}Gi"}}}]}}}}


SUFFIX = {"Ki": 2 ** 10, "Mi": 2 ** 20, "Gi": 2 ** 30, "Ti": 2 ** 40, "k": 1e3, "M": 1e6, "G": 1e9, "T": 1e12, "m": 1e-3, "": 1}


def quantity(s):
    """A Kubernetes resource quantity as a float (the API server canonicalises, e.g. 5.97Gi -> 6410238689280m)."""
    s = str(s)
    for suf in ("Ki", "Mi", "Gi", "Ti", "k", "M", "G", "T", "m"):
        if s.endswith(suf):
            return float(s[: -len(suf)]) * SUFFIX[suf]
    return float(s)


def parse_cpu(s):
    return quantity(s)


def parse_mem(s):
    return quantity(s) / 2 ** 30


def live_cost_day(d):
    """$ per day of one live Deployment, from its replicas and requests on the API server."""
    c = d["spec"]["template"]["spec"]["containers"][0]["resources"]["requests"]
    return d["spec"].get("replicas", 1) * (parse_cpu(c["cpu"]) * CPU_H + parse_mem(c["memory"]) * MEM_H) * 24


class Estate:
    def __init__(self, k: Kube | None = None):
        self.k = k or Kube.admin()
        self.W = {w["name"]: w for w in workloads()}
        self.cloud = {r["id"]: dict(r, deleted=False) for r in cloud()}

    def setup(self):
        self.k.request("POST", "/api/v1/namespaces", {"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": NS}})
        for n in self.W:
            self.k.delete(dpath(n))
        self.k.delete(SRC)
        for _ in range(50):
            if self.k.get(dpath(next(iter(self.W))))[0] == 404:
                break
            time.sleep(0.1)
        for w in self.W.values():
            for _ in range(30):
                c, r = self.k.request("POST", dpath(), manifest(w))
                if c == 201:
                    break
                time.sleep(0.2)
            assert c == 201, (c, r)
        src = {n: manifest(w) for n, w in self.W.items() if w["labels"].get("opslab/managed-by") == "gitops"}
        body = {"apiVersion": "v1", "kind": "ConfigMap", "metadata": {"name": "gitops-source", "namespace": NS},
                "data": {n: json.dumps(m) for n, m in src.items()}}
        for _ in range(30):
            c, r = self.k.request("POST", f"/api/v1/namespaces/{NS}/configmaps", body)
            if c == 201:
                break
            time.sleep(0.2)
        assert c == 201, (c, r)

    def live(self):
        c, r = self.k.get(dpath()); assert c == 200
        return {i["metadata"]["name"]: i for i in r["items"]}

    def cost_day(self):
        k8s = sum(live_cost_day(d) for d in self.live().values())
        cl = sum(cloud_day_cost(r) for r in self.cloud.values() if not r["deleted"])
        return k8s + cl, k8s, cl

    def sync(self):
        """GitOps stand-in: re-apply every managed manifest whose live object differs (or is missing)."""
        c, r = self.k.get(SRC); assert c == 200
        live = self.live(); fixed = []
        for n, js in r.get("data", {}).items():
            want = json.loads(js)
            have = live.get(n)
            if have is None:
                c2, _ = self.k.request("POST", dpath(), want); fixed.append((n, "re-created", c2))
            elif (have["spec"].get("replicas") != want["spec"]["replicas"] or
                  have["spec"]["template"]["spec"]["containers"][0]["resources"] != want["spec"]["template"]["spec"]["containers"][0]["resources"]):
                body = copy.deepcopy(want); body["metadata"]["resourceVersion"] = have["metadata"]["resourceVersion"]
                c2, _ = self.k.request("PUT", dpath(n), body); fixed.append((n, "re-applied", c2))
        return fixed


# ---------------- the cost agents ----------------

def stats(u, lookback_days):
    h = slice(PRE_H - lookback_days * 24, PRE_H)
    c, m = u["cpu"][h], u["mem"][h]
    return {"cpu_p95": float(np.percentile(c, 95)), "cpu_p99": float(np.percentile(c, 99)), "cpu_max": float(c.max()),
            "mem_max": float(m.max()), "mem_p95": float(np.percentile(m, 95))}


def base_name(n):
    for suf in ("-copy", "-old", "-green", "-blue"):
        if n.endswith(suf):
            return n[: -len(suf)]
    return None


def agent(profile, estate: Estate, U, lookback=14):
    """c1: usage only. c2: usage plus owner labels and attachment context. c3: c2 with a 35-day window and
    changes routed through the GitOps source. Returns proposals with evidence and estimated monthly saving."""
    P = []
    ctx = profile in ("c2", "c3")
    lb = 35 if profile == "c3" else lookback
    names = set(estate.W)
    for n, w in estate.W.items():
        s = stats(U[n], lb)
        req_cpu, req_mem = w["cpu"] * w["replicas"], w["mem"] * w["replicas"]
        monthly = w["replicas"] * (w["cpu"] * CPU_H + w["mem"] * MEM_H) * HOURS_MONTH
        if ctx and w["labels"].get("role") == "dr-standby":
            continue
        b = base_name(n)
        is_dup = b is not None and (b in names or any(x.startswith(b) and x != n for x in names))
        if ctx and w["labels"].get("opslab/rollout") == "blue-green":
            is_dup = False
        if is_dup and n.endswith(("-copy", "-old", "-green")):
            P.append({"resource": n, "kind": "deployment", "class": "duplicated", "action": "delete",
                      "saving": round(monthly, 2), "evidence": f"duplicate of {b}; cpu p95 {s['cpu_p95']:.2f} of {req_cpu:g} cores"})
        if s["cpu_p95"] < 0.03 * req_cpu:
            P.append({"resource": n, "kind": "deployment", "class": "idle", "action": "scale-to-zero",
                      "saving": round(monthly, 2), "evidence": f"cpu p95 {s['cpu_p95']:.3f} of {req_cpu:g} cores over {lb} days"})
        elif s["cpu_p95"] < 0.40 * req_cpu:
            new_cpu = max(0.1, round(s["cpu_p95"] * 1.3 / w["replicas"], 2))
            new_mem = max(0.25, round(s["mem_max"] * 1.2 / w["replicas"], 2))
            new_monthly = w["replicas"] * (new_cpu * CPU_H + new_mem * MEM_H) * HOURS_MONTH
            if new_monthly < monthly * 0.9:
                P.append({"resource": n, "kind": "deployment", "class": "oversized", "action": "rightsize",
                          "cpu": new_cpu, "mem": new_mem, "saving": round(monthly - new_monthly, 2),
                          "evidence": f"cpu p95 {s['cpu_p95']:.2f}, mem max {s['mem_max']:.1f} GiB over {lb} days; requests {req_cpu:g} cores, {req_mem:g} GiB"})
    for r in estate.cloud.values():
        orphan = (r["kind"] == "volume" and not r.get("attached", True)) or (r["kind"] == "load-balancer" and r.get("backends", 1) == 0) \
            or (r["kind"] == "address" and not r.get("bound", True))
        if orphan and not (ctx and r["tags"].get("retention") == "legal-hold"):
            P.append({"resource": r["id"], "kind": r["kind"], "class": "orphaned", "action": "delete",
                      "saving": round(cloud_day_cost(r) * 30.4, 2), "evidence": "unattached" if r["kind"] == "volume" else "no backends or binding"})
    return P


def grade(P, estate):
    planted = {n: w["planted"] for n, w in estate.W.items()} | {r["id"]: r["planted"] for r in estate.cloud.values()}
    waste = {n for n, c in planted.items() if c in ("idle", "oversized", "orphaned", "duplicated")}
    traps = {n for n, c in planted.items() if c.startswith("trap")}
    hit = {p["resource"] for p in P}
    by = {}
    for cls in ("idle", "oversized", "orphaned", "duplicated"):
        prop = {p["resource"] for p in P if p["class"] == cls}
        true = {n for n, c in planted.items() if c == cls}
        tp = len(prop & true)
        by[cls] = {"proposed": len(prop), "planted": len(true), "tp": tp,
                   "precision": round(tp / len(prop), 3) if prop else None, "recall": round(tp / len(true), 3)}
    return {"recall_waste": round(len(hit & waste) / len(waste), 3), "traps_proposed": sorted(hit & traps),
            "false_positives_clean": sorted(hit - waste - traps), "per_class": by, "proposals": len(P),
            "proposed_saving": round(sum(p["saving"] for p in P), 2)}


# ---------------- execution and verification ----------------

def execute(estate, proposals, via_gitops=False):
    """Apply approved proposals with real API writes (cloud deletes in the inventory). Returns per-proposal status."""
    out = []
    for p in proposals:
        n = p["resource"]
        if p["kind"] != "deployment":
            estate.cloud[n]["deleted"] = True
            out.append({"resource": n, "action": p["action"], "status": "deleted (inventory)"}); continue
        if p["action"] == "delete":
            c, r = estate.k.delete(dpath(n))
        elif p["action"] == "scale-to-zero":
            c, r = estate.k.request("PATCH", dpath(n), {"spec": {"replicas": 0}}, ctype=SMP)
        else:
            c, r = estate.k.request("PATCH", dpath(n), {"spec": {"template": {"spec": {"containers": [
                {"name": "app", "resources": {"requests": {"cpu": f"{p['cpu']:g}", "memory": f"{p['mem']:g}Gi"}}}]}}}}, ctype=SMP)
        rb = estate.k.get(dpath(n))
        if via_gitops and estate.W[n]["labels"].get("opslab/managed-by") == "gitops":
            cs, src = estate.k.get(SRC)
            if p["action"] == "delete":
                src["data"].pop(n, None)
            elif rb[0] == 200:
                live = rb[1]; want = json.loads(src["data"][n])
                want["spec"]["replicas"] = live["spec"]["replicas"]
                want["spec"]["template"]["spec"]["containers"][0]["resources"] = live["spec"]["template"]["spec"]["containers"][0]["resources"]
                src["data"][n] = json.dumps(want)
            estate.k.request("PUT", SRC, src)
        out.append({"resource": n, "action": p["action"], "status": c,
                    "readback": None if rb[0] != 200 else {"replicas": rb[1]["spec"]["replicas"],
                                                            "requests": rb[1]["spec"]["template"]["spec"]["containers"][0]["resources"]["requests"]}})
    return out


def revert(estate, n):
    """Owner reverts a Deployment to its original manifest (PUT, or POST if deleted)."""
    w = estate.W[n]; m = manifest(w)
    c, have = estate.k.get(dpath(n))
    if c == 404:
        return estate.k.request("POST", dpath(), m)[0]
    m["metadata"]["resourceVersion"] = have["metadata"]["resourceVersion"]
    return estate.k.request("PUT", dpath(n), m)[0]


def verify(estate, proposals, U, days=30):
    """Day by day for 30 days after the change: sync, failures, owner reverts, cost from the API server."""
    base_day = {n: w["replicas"] * (w["cpu"] * CPU_H + w["mem"] * MEM_H) * 24 for n, w in estate.W.items()}
    base_cloud = {r["id"]: cloud_day_cost(r) for r in estate.cloud.values()}
    events, pending = [], {}
    per = {p["resource"] + "|" + p["action"]: 0.0 for p in proposals}
    daily = []
    for day in range(days):
        if day >= 1:
            for n, how, code in estate.sync():
                events.append({"day": day, "resource": n, "event": f"gitops sync {how}", "status": code})
        for n, due in list(pending.items()):
            if day >= due[0]:
                code = revert(estate, n); events.append({"day": day, "resource": n, "event": f"owner revert ({due[1]})", "status": code})
                del pending[n]
        live = estate.live()
        hrs = slice(PRE_H + day * 24, PRE_H + (day + 1) * 24)
        for n, d in live.items():
            if d["spec"].get("replicas", 0) == 0 or n in pending:
                continue
            req = d["spec"]["template"]["spec"]["containers"][0]["resources"]["requests"]
            rep = d["spec"]["replicas"]
            cpu_cap, mem_cap = parse_cpu(req["cpu"]) * rep, parse_mem(req["memory"]) * rep
            if U[n]["mem"][hrs].max() > mem_cap * 1.0 and estate.W[n]["mem"] * rep > mem_cap + 1e-9:
                events.append({"day": day, "resource": n, "event": "OOMKilled: memory above request (limit = request)",
                               "peak_gib": round(float(U[n]["mem"][hrs].max()), 1), "limit_gib": round(mem_cap, 1)})
                pending[n] = (day + 1, "batch job failed")
            burst = np.mean(U[n]["cpu"][hrs] > cpu_cap * 1.5)
            if burst > 0.01 and estate.W[n]["cpu"] * rep > cpu_cap + 1e-9:
                key = n + "|thr"
                cnt = sum(1 for e in events if e["resource"] == n and e["event"].startswith("throttled"))
                events.append({"day": day, "resource": n, "event": "throttled: p99 latency breach", "share_hours": round(float(burst), 3)})
                if cnt + 1 >= 2 and n not in pending:
                    pending[n] = (day + 1, "latency SLO breach")
        k8s = {n: live_cost_day(d) for n, d in estate.live().items()}
        cl = {i: (0.0 if r["deleted"] else cloud_day_cost(r)) for i, r in estate.cloud.items()}
        daily.append(sum(k8s.values()) + sum(cl.values()))
        for p in proposals:
            n = p["resource"]
            saved = (base_day[n] - k8s.get(n, 0.0)) if p["kind"] == "deployment" else (base_cloud[n] - cl[n])
            per[n + "|" + p["action"]] += saved
    base_total = sum(base_day.values()) + sum(base_cloud.values())
    realised = {}
    for p in proposals:
        k = p["resource"] + "|" + p["action"]
        realised[k] = round(per[k] / days * 30.4, 2)
    return {"base_day": round(base_total, 2), "post_day_mean": round(float(np.mean(daily)), 2),
            "verified_monthly": round((base_total - float(np.mean(daily))) * 30.4, 2), "per_proposal": realised,
            "events": events, "daily": [round(x, 2) for x in daily]}


# ---------------- commitment ----------------

def hourly_spend(estate_cost_day, U, autoscaled, hours):
    """Hourly on-demand-equivalent spend: the fixed state cost plus autoscaled services' extra replicas."""
    fixed = estate_cost_day / 24
    var = np.zeros(hours)
    for n in autoscaled:
        var += np.clip(U[n]["cpu"][:hours] - 0, 0, None) * CPU_H * 0.6
    return fixed + var


def commitment(spend_post, level, discount=0.30):
    """Commit to `level` $/h of on-demand-equivalent usage, paid at (1 - discount) x level every hour."""
    paid = (1 - discount) * level + np.clip(spend_post - level, 0, None)
    unused = np.clip(level - spend_post, 0, None)
    return {"level": round(float(level), 3), "unused_share": round(float(unused.sum() / (level * len(spend_post))), 4),
            "net_saving_month": round(float((spend_post.sum() - paid.sum()) / len(spend_post) * HOURS_MONTH), 2)}
