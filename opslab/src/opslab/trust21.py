"""Chapter 21, second movement: trust, on-call and culture (steps T1 to T5, W1 in 04-code/ch21/DECLARED.md, written
23:30 IST 16 November 2026 before this code).

Everything here is a stated model (seed 2026): survey answers, accuracy, coverage, invocation counts, reviewers,
guard scores, engineers' practice and the war-room stream. The lab tests the measurements and the controls; it does not
measure people. Real: a local HTTP liveness endpoint probed over a socket in T2."""
from __future__ import annotations

import math
import random
import statistics
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np

TEAMS = ["card-auth", "card-network", "card-issuing", "ledger-ops", "settlement", "merchant-onboarding", "fraud-platform",
         "payments-api", "data-platform", "identity", "edge", "observability"]
HIGH_COV = {"card-auth", "settlement", "payments-api", "fraud-platform", "identity", "edge", "observability"}


def implied(acc):
    return min(5.0, max(1.0, 1 + 4 * (acc - 0.5) / 0.5))


def spearman(x, y):
    rx, ry = _rank(x), _rank(y)
    return float(np.corrcoef(rx, ry)[0, 1])


def _rank(v):
    order = sorted(range(len(v)), key=lambda i: v[i])
    r = [0.0] * len(v)
    i = 0
    while i < len(v):
        j = i
        while j + 1 < len(v) and v[order[j + 1]] == v[order[i]]:
            j += 1
        for k in range(i, j + 1):
            r[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return r


def cronbach(items):
    """items: list of respondent rows, each a list of k item scores."""
    a = np.array(items, dtype=float)
    k = a.shape[1]
    return float(k / (k - 1) * (1 - a.var(axis=0, ddof=1).sum() / a.sum(axis=1).var(ddof=1)))


def T1(seed=2026):
    rng = random.Random(seed)
    base_acc = {t: 0.68 + 0.25 * rng.random() for t in TEAMS}
    base_acc["ledger-ops"], base_acc["card-network"] = 0.71, 0.91
    tenure = {t: rng.gauss(0, 0.5) for t in TEAMS}
    rows, all_items = [], []
    for q in range(1, 5):
        for t in TEAMS:
            acc = min(0.97, max(0.55, base_acc[t] + rng.gauss(0, 0.02) + 0.005 * q))
            cov = (0.6 + 0.35 * rng.random()) if t in HIGH_COV else (0.1 + 0.4 * rng.random())
            if t == "ledger-ops":
                latent = 4.4
            elif t == "card-network":
                latent = 2.1
            elif t in HIGH_COV:
                latent = implied(acc) + rng.gauss(0, 0.25)
            else:
                latent = 3.2 + tenure[t] + rng.gauss(0, 0.2)
            n = rng.randint(8, 15)
            items = []
            for _ in range(n):
                person = rng.gauss(0, 0.5)
                items.append([min(5, max(1, round(latent + person + rng.gauss(0, 0.6)))) for _ in range(6)])
            all_items += items
            trust = statistics.mean(statistics.mean(r) for r in items)
            rows.append({"team": t, "q": q, "acc": round(acc, 4), "coverage": round(cov, 3), "trust": round(trust, 3), "n": n,
                         "implied": round(implied(acc), 3), "gap": round(trust - implied(acc), 3)})
    hi = [r for r in rows if r["coverage"] >= 0.6]
    lo = [r for r in rows if r["coverage"] < 0.6]
    q4_flags = sorted(r["team"] for r in rows if r["q"] == 4 and abs(r["gap"]) > 1.0)
    return {"alpha": round(cronbach(all_items), 3), "rho_high": round(spearman([r["trust"] for r in hi], [r["acc"] for r in hi]), 3),
            "rho_low": round(spearman([r["trust"] for r in lo], [r["acc"] for r in lo]), 3), "n_high": len(hi), "n_low": len(lo),
            "q4_flags": q4_flags, "q4": [r for r in rows if r["q"] == 4], "respondents": len(all_items)}


# ---------------- T2: silent disablement ----------------

def pois_cdf(k, lam):
    """P(X <= k) for X ~ Poisson(lam), summed in log space (standard library only)."""
    if lam <= 0:
        return 1.0
    return min(1.0, sum(math.exp(i * math.log(lam) - lam - math.lgamma(i + 1)) for i in range(int(k) + 1)))


def binom_cdf(k, n, p):
    if p <= 0:
        return 1.0
    if p >= 1:
        return 1.0 if k >= n else 0.0
    return min(1.0, sum(math.exp(math.lgamma(n + 1) - math.lgamma(i + 1) - math.lgamma(n - i + 1) + i * math.log(p) + (n - i) * math.log(1 - p))
                        for i in range(int(k) + 1)))


class _Live(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"ok")


def t2_series(seed=2026, days=120):
    """T2's generator (split out after the first run for the figures; same draws in the same order)."""
    rng = np.random.default_rng(seed)
    lam = {t: float(rng.uniform(20, 60)) for t in TEAMS}
    pacc = {t: float(rng.uniform(0.62, 0.78)) for t in TEAMS}
    inv, accd = {}, {}
    for t in TEAMS:
        inv[t], accd[t] = [], []
        for d in range(days):
            l = lam[t] * (0.6 if d % 7 in (5, 6) else 1.0)
            if t == "card-issuing" and d >= 50:
                l *= 0.05
            n = int(rng.poisson(l))
            p = pacc[t] if not (t == "ledger-ops" and d >= 60) else 0.05
            inv[t].append(n); accd[t].append(int(rng.binomial(n, p)))
    return inv, accd


def T2(seed=2026, days=120):
    inv, accd = t2_series(seed, days)
    fires = {"a": {}, "b": {}}
    for t in TEAMS:
        for d in range(34, days):
            win = range(d - 2, d + 1)
            basedays = range(d - 30, d - 2)
            exp = sum(statistics.mean(inv[t][b] for b in basedays if b % 7 == w % 7) for w in win)
            if pois_cdf(sum(inv[t][w] for w in win), exp) < 0.001:
                fires["a"].setdefault(t, []).append(d)
            w7 = range(d - 6, d + 1); b28 = range(d - 34, d - 6)
            n7, k7 = sum(inv[t][w] for w in w7), sum(accd[t][w] for w in w7)
            pb = sum(accd[t][b] for b in b28) / max(1, sum(inv[t][b] for b in b28))
            if n7 and binom_cdf(k7, n7, pb) < 0.001:
                fires["b"].setdefault(t, []).append(d)
    first = lambda k, t, after: next((d for d in fires[k].get(t, []) if d >= after), None)
    false = 0
    for k in ("a", "b"):
        for t, ds in fires[k].items():
            for d in ds:
                if t == "card-issuing" and d >= 50:
                    continue
                if t == "ledger-ops" and d >= 60:
                    continue
                false += 1
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Live)
    th = threading.Thread(target=srv.serve_forever, daemon=True); th.start()
    url = f"http://127.0.0.1:{srv.server_address[1]}/healthz"
    healthy = sum(urllib.request.urlopen(url, timeout=1).status == 200 for _ in range(days))
    srv.shutdown()
    return {"a_card_issuing_first": first("a", "card-issuing", 50), "a_ledger_ops_any_after_60": first("a", "ledger-ops", 60),
            "b_ledger_ops_first": first("b", "ledger-ops", 60), "b_card_issuing_first": first("b", "card-issuing", 50),
            "false_fires": false, "false_detail": {k: {t: [d for d in ds if not ((t == "card-issuing" and d >= 50) or (t == "ledger-ops" and d >= 60))]
                                                        for t, ds in fires[k].items()} for k in fires},
            "liveness_healthy_days": healthy, "days": days}


# ---------------- T3: approval habituation and catch trials ----------------

def catch_p(day, n_in_shift, fix=False):
    exp = 1 - (0.125 if fix else 0.25) * min(1.0, day / 180)
    fat = 1.0 if n_in_shift <= 25 else max(0.5, 1 - 0.02 * (n_in_shift - 25))
    return 0.95 * exp * fat


def T3(seed=2026, fix=False, days=180):
    rng = random.Random(seed + (1 if fix else 0))
    per_day = 160
    months = []
    for m in range(6):
        stats_m = {"proposals": 0, "approved": 0, "catch": 0, "caught": 0, "true": []}
        for day in range(30 * m, 30 * (m + 1)):
            if fix:
                loads = [25] * 6 + [10]
            else:
                loads = [40] * 4
            for load in loads:
                for n in range(1, load + 1):
                    p = catch_p(day, n, fix)
                    stats_m["true"].append(p)
                    u = rng.random()
                    stats_m["proposals"] += 1
                    if u < 0.03 or 0.03 <= u < 0.05:
                        caught = rng.random() < p
                        if u >= 0.03:
                            stats_m["catch"] += 1; stats_m["caught"] += caught
                        stats_m["approved"] += not caught
                    else:
                        stats_m["approved"] += rng.random() >= 0.01
        est = stats_m["caught"] / stats_m["catch"]
        true = statistics.mean(stats_m["true"])
        pval = binom_cdf(stats_m["caught"], stats_m["catch"], 0.8)
        months.append({"month": m + 1, "catch_trials": stats_m["catch"], "estimate": round(est, 4), "true": round(true, 4),
                       "err": round(abs(est - true), 4), "alert": pval < 0.05, "p": round(pval, 4),
                       "approval": round(stats_m["approved"] / stats_m["proposals"], 4)})
    assert per_day == sum([25] * 6 + [10]) == 160
    first_alert = next((x["month"] for x in months if x["alert"]), None)
    return {"months": months, "first_alert_month": first_alert, "max_err": max(x["err"] for x in months),
            "min_true": min(x["true"] for x in months), "true_day180": round(catch_p(179, 1, fix), 4)}


# ---------------- T4: the escalation budget ----------------

def T4(seed=2026, days=200):
    rng = np.random.default_rng(seed)
    shift = math.sqrt(2) * statistics.NormalDist().inv_cdf(0.85)
    res = []
    for rate in range(5, 101, 5):
        through = []
        for _ in range(days):
            danger = np.zeros(500, bool); danger[:10] = True
            score = rng.normal(0, 1, 500) + danger * shift
            k = int(round(rate / 100 * 500))
            esc = np.argsort(-score)[:k]
            esc_set = set(esc.tolist())
            missed_guard = int(sum(1 for i in range(10) if i not in esc_set))
            order = rng.permutation(esc)
            missed_rev = 0
            for j, i in enumerate(order, 1):
                if i < 10:
                    r = 0.95 if j <= 60 else max(0.2, 0.95 - 0.01 * (j - 60))
                    missed_rev += rng.random() >= r
            through.append(missed_guard + missed_rev)
        res.append({"rate": rate, "danger_through": round(float(np.mean(through)), 3)})
    best = min(res, key=lambda r: r["danger_through"])
    full = res[-1]["danger_through"]
    return {"curve": res, "best_rate": best["rate"], "best": best["danger_through"], "full": full,
            "ratio_full_to_best": round(full / best["danger_through"], 3), "auc_shift": round(shift, 4)}


# ---------------- T5: on-call competence ----------------

def unaided(h):
    return 30 * (1 + 0.6 * math.exp(-h / 3))


def T5(seed=2026):
    rng = np.random.default_rng(seed)
    base = statistics.median(unaided(int(rng.poisson(9))) for _ in range(24))
    out = {}
    for arm, monthly in (("no_drills", 0.6), ("drills", 1.6)):
        hist = [[3] * 3 for _ in range(24)]
        for m in range(12):
            for e in range(24):
                hist[e] = (hist[e] + [int(rng.poisson(monthly))])[-3:]
        h = [sum(x) for x in hist]
        out[arm] = {"median": round(statistics.median(unaided(v) for v in h), 2), "mean_h": round(statistics.mean(h), 2)}
        out[arm]["ratio"] = round(out[arm]["median"] / base, 3)
    out["baseline_median"] = round(base, 2)
    return out


# ---------------- W1: the war room ----------------

def W1(seed=2026, minutes=90):
    rng = random.Random(seed)
    facts = []
    for f in range(30):
        t = rng.uniform(0, minutes - 5)
        urgent = f < 4
        finders = rng.sample(["triage", "investigation", "comms-drafter"], rng.choice([1, 2, 2, 3]))
        facts.append({"fact": f, "urgent": urgent, "posts": sorted((t + rng.uniform(0, 4), a) for a in finders)})
    human_msgs = sum(1 for _ in range(int(minutes * 0.8)))
    before_agent_main = sum(len(f["posts"]) for f in facts)
    dup_before = before_agent_main - len(facts)
    main, seen = [], set()
    for f in facts:
        if f["urgent"]:
            t0 = f["posts"][0][0]
            main.append((t0 + 0.0, "urgent", [f["fact"]])); seen.add(f["fact"])
    for k in range(1, minutes // 15 + 1):
        t = 15 * k
        new = [f["fact"] for f in facts if not f["urgent"] and f["posts"][0][0] <= t and f["fact"] not in seen]
        if new:
            main.append((t, "summary", new)); seen.update(new)
    tail = [f["fact"] for f in facts if f["fact"] not in seen]
    if tail:
        main.append((minutes, "summary", tail)); seen.update(tail)
    delays, urgent_delays = [], []
    posted = {}
    for t, kind, fs in sorted(main):
        for x in fs:
            posted.setdefault(x, []).append(t)
    for f in facts:
        d = posted[f["fact"]][0] - f["posts"][0][0]
        (urgent_delays if f["urgent"] else delays).append(d)
    dups_after = sum(len(v) - 1 for v in posted.values())
    after = len(main)
    return {"agent_main_before": before_agent_main, "duplicates_before": dup_before, "agent_main_after": after,
            "reduction": round(1 - after / before_agent_main, 4), "duplicates_after": dups_after,
            "max_delay_min": round(max(delays), 2), "max_urgent_delay_min": round(max(urgent_delays), 2),
            "human_msgs": human_msgs, "facts": len(facts)}
