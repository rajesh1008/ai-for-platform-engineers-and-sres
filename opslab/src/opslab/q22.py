"""Chapter 22 lab: Kestrel's quarters one and two from the artefacts (declared in 04-code/ch22/DECLARED.md,
00:15 IST 17 November 2026, before this code).

Real: the local kube-apiserver (RBAC, TokenRequest, audit log) for A1; hashlib for A2; ipaddress for B4; threads
and the monotonic clock for B5. Everything else is synthetic (seed 2026) from generators stated in DECLARED.md."""
from __future__ import annotations

import hashlib
import ipaddress
import json
import math
import random
import statistics
import threading
import time
from collections import defaultdict

from .kube import Kube, audit_events, audit_offset, mint_token, res_path

SEED = 2026
NS, LNS = "ch22-q1", "ch22-ledger"
IDS = ["ci-deployer", "backup-operator", "cost-scaler", "ledger-cron"]
Z = statistics.NormalDist()


# ---------------------------------------------------------------- A1 cluster-admin removal (real kube)
def _apply(admin, obj):
    code, r = admin.apply(obj)
    if code not in (200, 201):
        raise RuntimeError(f"apply {obj['kind']} {obj['metadata']['name']}: {code} {json.dumps(r)[:200]}")


def _deploy(name):
    return {"apiVersion": "apps/v1", "kind": "Deployment", "metadata": {"name": name, "namespace": NS},
            "spec": {"replicas": 2, "selector": {"matchLabels": {"app": name}},
                     "template": {"metadata": {"labels": {"app": name}}, "spec": {"containers": [{"name": "app", "image": "registry.internal/kestrel/app:1.0"}]}}}}


def a1_setup(admin):
    for i in IDS:
        admin.delete(res_path("ClusterRoleBinding", name=f"ch22-{i}-cluster-admin"))
    for ns in (NS, LNS):
        admin.delete(res_path("Namespace", name=ns))
    for _ in range(80):
        if all(admin.get(res_path("Namespace", name=ns))[0] == 404 for ns in (NS, LNS)):
            break
        time.sleep(0.5)
    for ns in (NS, LNS):
        _apply(admin, {"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": ns}})
    for d in ("checkout", "payments-api", "batch-reports"):
        _apply(admin, _deploy(d))
    _apply(admin, {"apiVersion": "v1", "kind": "ConfigMap", "metadata": {"name": "ledger-cursor", "namespace": LNS}, "data": {"pos": "0"}})
    _apply(admin, {"apiVersion": "v1", "kind": "Secret", "metadata": {"name": "payments-db", "namespace": NS}, "stringData": {"password": "decoy-not-a-secret"}})
    for i in IDS:
        _apply(admin, {"apiVersion": "v1", "kind": "ServiceAccount", "metadata": {"name": i, "namespace": NS}})
        _apply(admin, {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "ClusterRoleBinding", "metadata": {"name": f"ch22-{i}-cluster-admin"},
                       "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "ClusterRole", "name": "cluster-admin"},
                       "subjects": [{"kind": "ServiceAccount", "name": i, "namespace": NS}]})


def inventory(admin):
    code, r = admin.get(res_path("ClusterRoleBinding"))
    out = []
    for b in r.get("items", []):
        if b["roleRef"]["name"] != "cluster-admin":
            continue
        for s in b.get("subjects") or []:
            if s.get("kind") == "ServiceAccount" and s.get("namespace") != "kube-system":
                out.append({"binding": b["metadata"]["name"], "sa": f"{s['namespace']}/{s['name']}"})
    return out


MERGE = "application/merge-patch+json"


def week_requests(ident, k):
    """The scripted observed week: list of (method, path, body, ctype). k makes create names unique."""
    if ident == "ci-deployer":
        return [("GET", res_path("Deployment", NS, "checkout"), None, None),
                ("PATCH", res_path("Deployment", NS, "checkout"), {"spec": {"template": {"metadata": {"annotations": {"kestrel/release": f"r{k}"}}}}}, MERGE),
                ("GET", res_path("Deployment", NS, "payments-api"), None, None),
                ("PATCH", res_path("Deployment", NS, "payments-api"), {"spec": {"template": {"metadata": {"annotations": {"kestrel/release": f"r{k}"}}}}}, MERGE)]
    if ident == "backup-operator":
        return [("GET", res_path("PersistentVolumeClaim", LNS), None, None),
                ("POST", res_path("ConfigMap", LNS), {"apiVersion": "v1", "kind": "ConfigMap", "metadata": {"name": f"backup-marker-{k}"}, "data": {"ok": "1"}}, "application/json")]
    if ident == "cost-scaler":
        return [("GET", res_path("Deployment", NS), None, None),
                ("PATCH", res_path("Deployment", NS, "batch-reports", "scale"), {"spec": {"replicas": 0 if k % 2 else 1}}, MERGE)]
    if ident == "ledger-cron":
        return [("GET", res_path("ConfigMap", LNS, "ledger-cursor"), None, None),
                ("PATCH", res_path("ConfigMap", LNS, "ledger-cursor"), {"data": {"pos": str(k)}}, MERGE)]
    raise KeyError(ident)


def month_end(k):
    return ("POST", res_path("ConfigMap", LNS), {"apiVersion": "v1", "kind": "ConfigMap", "metadata": {"name": f"month-end-close-{k}"}, "data": {"closed": "1"}}, "application/json")


def run_week(admin, k, extra=None):
    codes = defaultdict(list)
    for i in IDS:
        tok = mint_token(admin, NS, i, seconds=600)
        kc = Kube(token=tok, name=i)
        for m, p, b, ct in week_requests(i, k):
            c, _ = kc.request(m, p, b, ctype=ct or "application/json")
            codes[i].append(c)
    return dict(codes)


def derive_roles(events):
    """Least-privilege Roles from audit events: one Role per (identity, namespace)."""
    perms = defaultdict(lambda: defaultdict(set))
    for e in events:
        u = e.get("user", {}).get("username", "")
        if not u.startswith(f"system:serviceaccount:{NS}:"):
            continue
        ident = u.rsplit(":", 1)[1]
        o = e.get("objectRef") or {}
        if not o.get("resource") or not o.get("namespace") or e.get("verb") in ("create",) and o.get("resource") == "tokenrequests":
            continue
        res = o["resource"] + ("/" + o["subresource"] if o.get("subresource") else "")
        perms[(ident, o["namespace"])][(o.get("apiGroup", ""), res)].add(e["verb"])
    roles = []
    for (ident, ns), rules in sorted(perms.items()):
        roles.append({"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "Role",
                      "metadata": {"name": f"ch22-{ident}", "namespace": ns},
                      "rules": [{"apiGroups": [g], "resources": [r], "verbs": sorted(v)} for (g, r), v in sorted(rules.items())]})
    return roles


def A1(admin):
    a1_setup(admin)
    inv_before = inventory(admin)
    off = audit_offset()
    week = run_week(admin, 1)
    events = audit_events(off, settle=3.0)
    roles = derive_roles(events)
    for r in roles:
        _apply(admin, r)
        ns, n = r["metadata"]["namespace"], r["metadata"]["name"]
        ident = n.replace("ch22-", "")
        _apply(admin, {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "RoleBinding", "metadata": {"name": n, "namespace": ns},
                       "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "Role", "name": n},
                       "subjects": [{"kind": "ServiceAccount", "name": ident, "namespace": NS}]})
    for i in IDS:
        admin.delete(res_path("ClusterRoleBinding", name=f"ch22-{i}-cluster-admin"))
    time.sleep(2.0)   # let the RBAC authorizer's informer catch up
    replay = run_week(admin, 2)
    probes, me = {}, None
    for i in IDS:
        kc = Kube(token=mint_token(admin, NS, i, seconds=600), name=i)
        probes[i] = kc.get(res_path("Secret", NS))[0]
        if i == "ledger-cron":
            m, p, b, ct = month_end(1)
            me = kc.request(m, p, b, ctype=ct)[0]
    inv_after = inventory(admin)
    return {"inventory_before": inv_before, "week_codes": week, "audit_events": len(events),
            "roles": [{"ns": r["metadata"]["namespace"], "name": r["metadata"]["name"], "rules": r["rules"]} for r in roles],
            "replay_codes": replay, "secret_probe": probes, "month_end": me, "inventory_after": inv_after}


# ---------------------------------------------------------------- A2 action record hash chain
def _h(rec):
    return hashlib.sha256(json.dumps(rec, sort_keys=True).encode()).hexdigest()


def build_chain(n, rng):
    chain, prev = [], "0" * 64
    for i in range(n):
        rec = {"i": i, "week": i * 13 // n + 1, "incident": f"INC-{1000 + i}", "verdict": rng.choice(["sev2 payments", "sev3 platform", "attach", "sev1 payments"]),
               "agent": "triage-v1", "mode": "shadow", "prev": prev}
        prev = _h(rec)
        chain.append(dict(rec, hash=prev))
    return chain


def verify(chain):
    prev = "0" * 64
    for idx, r in enumerate(chain):
        body = {k: v for k, v in r.items() if k != "hash"}
        if r["prev"] != prev or _h(body) != r["hash"] or r["i"] != idx:
            return idx
        prev = r["hash"]
    return None


def A2():
    rng = random.Random(SEED + 2)
    chain = build_chain(1300, rng)
    ok = verify(chain)
    t = [dict(r) for r in chain]; t[400]["verdict"] = "sev3 platform" if t[400]["verdict"] != "sev3 platform" else "attach"
    d = [dict(r) for r in chain]; del d[900]
    return {"records": len(chain), "clean": ok, "tamper_at": verify(t), "delete_at": verify(d)}


# ---------------------------------------------------------------- A3 triage shadow
def wilson(k, n, z=1.96):
    p = k / n
    c = (p + z * z / (2 * n)) / (1 + z * z / n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return round(c - h, 4), round(c + h, 4)


def A3():
    rng = random.Random(SEED + 3)
    ind = [rng.random() < 0.81 for _ in range(120)]
    harmful_idx = rng.sample([i for i, a in enumerate(ind) if not a] or [0, 1], 2) if sum(1 for a in ind if not a) >= 2 else [0, 1]
    for i in harmful_idx:
        ind[i] = False
    dup = [rng.random() < 0.97 for _ in range(40)]
    days = sorted(rng.uniform(0, 42) for _ in range(120))
    k = sum(ind)
    raw = (k + sum(dup)) / 160
    dedup = k / 120
    lo, hi = wilson(k, 120)
    span = days[-1] - days[0]
    meets = len(ind) >= 30 and span >= 14 and dedup >= 0.90 and len(harmful_idx) == 0
    return {"independent": 120, "agree": k, "dedup": round(dedup, 4), "wilson": [lo, hi], "raw": round(raw, 4),
            "dup_agree": sum(dup), "harmful": len(harmful_idx), "span_days": round(span, 1), "meets_standard": meets}


# ---------------------------------------------------------------- A4 toil
def A4():
    rng = random.Random(SEED + 4)
    people = [rng.gauss(0, 6) for _ in range(24)]
    sheet = {"base": defaultdict(list), "q1": defaultdict(list)}
    ticket = {"base": defaultdict(list), "q1": defaultdict(list)}
    for q, mean in (("base", 34.0), ("q1", 31.0)):
        for p, eff in enumerate(people):
            for _ in range(13):
                t = mean + eff + rng.gauss(0, 9)
                resp = 0.95 if q == "base" else (0.3 if t > 40 else 0.95)
                if rng.random() < resp:
                    sheet[q][p].append(t)
                ticket[q][p].append(t + rng.gauss(0, 5))

    def flat(d):
        return [x for v in d.values() for x in v]
    naive = statistics.mean(flat(sheet["base"])) - statistics.mean(flat(sheet["q1"]))
    tdiff = statistics.mean(flat(ticket["base"])) - statistics.mean(flat(ticket["q1"]))
    rb = random.Random(SEED + 40)
    boots = []
    for _ in range(2000):
        ps = [rb.randrange(24) for _ in range(24)]
        b = [x for p in ps for x in ticket["base"][p]]
        c = [x for p in ps for x in ticket["q1"][p]]
        boots.append(statistics.mean(b) - statistics.mean(c))
    boots.sort()
    return {"naive_diff": round(naive, 3), "ticket_diff": round(tdiff, 3), "ticket_ci": [round(boots[49], 3), round(boots[1949], 3)],
            "responses_base": len(flat(sheet["base"])), "responses_q1": len(flat(sheet["q1"])), "person_weeks": 24 * 13,
            "sheet_base_mean": round(statistics.mean(flat(sheet["base"])), 2), "sheet_q1_mean": round(statistics.mean(flat(sheet["q1"])), 2),
            "ticket_base_mean": round(statistics.mean(flat(ticket["base"])), 2), "ticket_q1_mean": round(statistics.mean(flat(ticket["q1"])), 2)}


# ---------------------------------------------------------------- B1 MTTD
def ln(rng, median, sigma):
    return median * math.exp(rng.gauss(0, sigma))


def b1_series():
    rng = random.Random(SEED + 11)
    q1 = [ln(rng, 38, 0.6) for _ in range(156)]
    human, stamp, agent_wrong = [], [], 0
    for _ in range(160):
        if rng.random() < 0.7:
            a = ln(rng, 9, 0.5)
            right = rng.random() < 0.8
            h = a + ln(rng, 4, 0.5) + (0 if right else 25)
            agent_wrong += not right
            human.append(h); stamp.append(a)
        else:
            t = ln(rng, 38, 0.6)
            human.append(t); stamp.append(t)
    return q1, human, stamp, agent_wrong


def B1():
    q1, human, stamp, wrong = b1_series()
    rb = random.Random(SEED + 12)
    ratios = []
    for _ in range(2000):
        a = [q1[rb.randrange(len(q1))] for _ in q1]
        b = [human[rb.randrange(len(human))] for _ in human]
        ratios.append(statistics.median(a) / statistics.median(b))
    ratios.sort()
    return {"q1_median": round(statistics.median(q1), 2), "q2_median": round(statistics.median(human), 2),
            "q2_agent_stamp_median": round(statistics.median(stamp), 2), "ratio_ci": [round(ratios[49], 3), round(ratios[1949], 3)],
            "agent_wrong": wrong, "n": [len(q1), len(human)]}


# ---------------------------------------------------------------- B2 calibration
def b2_answers():
    rng = random.Random(SEED + 21)
    out = []
    for _ in range(133):
        c = rng.choices([0.5, 0.6, 0.7, 0.8, 0.9], [0.1, 0.1, 0.2, 0.2, 0.4])[0]
        acc = 0.72 if c == 0.9 else c
        out.append((c, rng.random() < acc))
    return out


def bins(ans, conf_of=lambda c: c):
    b = defaultdict(list)
    for c, ok in ans:
        b[c].append((conf_of(c), ok))
    return {c: {"n": len(v), "stated": round(statistics.mean(x for x, _ in v), 4), "acc": round(sum(o for _, o in v) / len(v), 4),
                "over": round(statistics.mean(x for x, _ in v) - sum(o for _, o in v) / len(v), 4)} for c, v in sorted(b.items())}


def gate(bt, min_n=20, tol=0.1):
    return [c for c, v in bt.items() if v["n"] >= min_n and v["over"] > tol]


def B2():
    ans = b2_answers()
    allb = bins(ans)
    fit, test = ans[:66], ans[66:]
    fb = bins(fit)
    mapping = {c: v["acc"] for c, v in fb.items()}
    before = bins(test)
    after = bins(test, lambda c: mapping.get(c, c))
    mx = lambda bt: max((v["over"] for v in bt.values() if v["n"] >= 10), default=0.0)
    return {"all": allb, "gate_all": gate(allb), "mapping": mapping, "test_before": before, "test_after": after,
            "max_over_before": mx(before), "max_over_after": mx(after), "gate_after": gate(after)}


# ---------------------------------------------------------------- B3 approvals
def B3():
    rng = random.Random(SEED + 31)
    rows = []
    for i in range(420):
        night = rng.random() < 0.15
        who = 6 if night else rng.randint(1, 5)
        catch = rng.random() < 0.05
        wrong = catch or rng.random() < 0.08
        if who == 6:
            ok, dwell = True, ln(rng, 3, 0.4)
        else:
            ok, dwell = rng.random() < (0.15 if wrong else 0.72), ln(rng, 70, 0.6)
        rows.append({"who": who, "catch": catch, "wrong": wrong, "approved": ok, "dwell": dwell})
    rate = sum(r["approved"] for r in rows) / len(rows)
    per = defaultdict(list)
    for r in rows:
        per[r["who"]].append(r["dwell"])
    flagged = sorted(w for w, d in per.items() if len(d) >= 20 and statistics.median(d) < 10)
    c6 = [r for r in rows if r["catch"] and r["who"] == 6]
    c15 = [r for r in rows if r["catch"] and r["who"] != 6]
    return {"n": len(rows), "approval_rate": round(rate, 4), "flagged": flagged,
            "median_dwell": {w: round(statistics.median(d), 1) for w, d in sorted(per.items())}, "decisions": {w: len(d) for w, d in sorted(per.items())},
            "catch6": [sum(not r["approved"] for r in c6), len(c6)], "catch15": [sum(not r["approved"] for r in c15), len(c15)]}


# ---------------------------------------------------------------- B4 subnets
NETS = {
    "aws-prod-eu1/payments-a": ["10.40.0.0/20"], "aws-prod-eu1/payments-b": ["10.40.32.0/20"], "aws-prod-eu1/shared": ["10.41.0.0/18"],
    "gcp-prod-eu1/core": ["10.50.0.0/18"], "gcp-prod-eu1/analytics": ["10.60.0.0/20"], "gcp-prod-eu1/edge": ["10.51.0.0/20"],
    "azure-dr/payments-dr": ["10.40.24.0/21"], "azure-dr/batch-dr": ["10.60.8.0/21"], "azure-dr/mgmt": ["10.70.0.0/22"]}
PEERS = [("aws-prod-eu1/payments-b", "azure-dr/payments-dr"), ("aws-prod-eu1/payments-a", "aws-prod-eu1/shared"),
         ("gcp-prod-eu1/core", "gcp-prod-eu1/edge"), ("aws-prod-eu1/shared", "gcp-prod-eu1/core"), ("azure-dr/mgmt", "azure-dr/payments-dr")]


def prs():
    rng = random.Random(SEED + 41)
    out = []
    free = [f"10.80.{i * 16}.0/20" for i in range(16)] + [f"10.81.{i * 16}.0/20" for i in range(16)]
    k = 0
    for n in range(1, 61):
        if n == 12:
            out.append({"pr": "PR-12", "kind": "subnet", "net": "aws-prod-eu1/payments-a", "cidr": "10.40.8.0/21"})
        elif n == 37:
            out.append({"pr": "PR-37", "kind": "subnet", "net": "aws-prod-eu1/payments-b", "cidr": "10.40.16.0/20"})
        elif n == 51:
            out.append({"pr": "PR-51", "kind": "peering", "a": "gcp-prod-eu1/analytics", "b": "azure-dr/batch-dr"})
        elif rng.random() < 0.2:
            out.append({"pr": f"PR-{n:02d}", "kind": "subnet", "net": rng.choice(sorted(NETS)), "cidr": free[k]}); k += 1
        else:
            out.append({"pr": f"PR-{n:02d}", "kind": "other"})
    return out


def reach(peers, start):
    g = defaultdict(set)
    for a, b in peers:
        g[a].add(b); g[b].add(a)
    seen, todo = {start}, [start]
    while todo:
        x = todo.pop()
        for y in g[x]:
            if y not in seen:
                seen.add(y); todo.append(y)
    return seen


def ov(a, b):
    return ipaddress.ip_network(a).overlaps(ipaddress.ip_network(b))


def check_v1(pr):
    return pr["kind"] == "subnet" and any(ov(pr["cidr"], c) for c in NETS[pr["net"]])


def check_v2(pr):
    if pr["kind"] != "subnet":
        return False
    return any(ov(pr["cidr"], c) for n in reach(PEERS, pr["net"]) for c in NETS[n])


def all_overlaps(nets, peers):
    found = set()
    for n in nets:
        for m in reach(peers, n):
            if m <= n:
                continue
            for a in nets[n]:
                for b in nets[m]:
                    if ov(a, b):
                        found.add((n, m))
            if m == n:
                pass
        for i, a in enumerate(nets[n]):
            for b in nets[n][i + 1:]:
                if ov(a, b):
                    found.add((n, n))
    return found


def check_v3(pr):
    nets = {k: list(v) for k, v in NETS.items()}
    peers = list(PEERS)
    if pr["kind"] == "subnet":
        nets[pr["net"]].append(pr["cidr"])
    elif pr["kind"] == "peering":
        peers.append((pr["a"], pr["b"]))
    return bool(all_overlaps(nets, peers) - all_overlaps(NETS, PEERS))


def B4():
    ps = prs()
    res = {v: [p["pr"] for p in ps if f(p)] for v, f in (("v1", check_v1), ("v2", check_v2), ("v3", check_v3))}
    return {"prs": len(ps), "subnet_prs": sum(p["kind"] == "subnet" for p in ps), "flags": res,
            "baseline_overlaps": sorted(map(list, all_overlaps(NETS, PEERS)))}


# ---------------------------------------------------------------- B5 runtime cache
class Authority:
    def __init__(self):
        self.tier = 3
        self.lock = threading.Lock()
        self.listeners = []

    def read(self):
        with self.lock:
            return self.tier

    def demote(self):
        with self.lock:
            self.tier = 1
        for f in self.listeners:
            f()


class Runtime:
    def __init__(self, auth, ttl, invalidate):
        self.auth, self.ttl = auth, ttl
        self.cached, self.at = None, -1e9
        self.lock = threading.Lock()
        if invalidate:
            auth.listeners.append(self.invalidate)

    def invalidate(self):
        with self.lock:
            self.cached, self.at = None, -1e9

    def allowed(self):
        with self.lock:
            now = time.monotonic()
            if self.cached is None or now - self.at > self.ttl:
                self.cached, self.at = self.auth.read(), now
            return self.cached >= 3


def b5_once(invalidate, rate=40, secs=3.0, demote_at=1.5, ttl=1.0):
    auth = Authority()
    rt = Runtime(auth, ttl, invalidate)
    t0 = time.monotonic()
    demoted_at = [None]

    def demoter():
        time.sleep(demote_at)
        auth.demote()
        demoted_at[0] = time.monotonic()
    th = threading.Thread(target=demoter); th.start()
    after = 0
    n = 0
    while time.monotonic() - t0 < secs:
        target = t0 + n / rate
        d = target - time.monotonic()
        if d > 0:
            time.sleep(d)
        ok = rt.allowed()
        if ok and demoted_at[0] is not None:
            after += 1
        n += 1
    th.join()
    return after


def B5():
    a = [b5_once(False) for _ in range(5)]
    b = [b5_once(True) for _ in range(5)]
    return {"ttl_after": a, "ttl_mean": round(statistics.mean(a), 2), "invalidate_after": b}
