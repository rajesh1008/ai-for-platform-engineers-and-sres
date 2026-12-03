"""Appendix S runner: the 8 declared checks (04-code/appS/DECLARED.md). Writes ../appS/report.json. Constructed fixtures and a
simulated Chapter 30 platform throughout; nothing touches real infrastructure."""
from __future__ import annotations

import ast
import copy
import json
import random
import socket
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import platform30 as P
from . import readiness_s as R

OUT = R.HERE.parent / "appS"
RESULTS: dict[str, dict] = {}
FIXED_NOW = datetime(2026, 12, 2, 12, 0, 0, tzinfo=timezone.utc)      # a fixed clock for every check, so runs are reproducible


def check(cid, passed, detail, **vals): RESULTS[cid] = {"passed": bool(passed), "detail": detail, **vals}


def s1():
    ids = [i.id for i in R.CHECKLIST]
    ok = (len(set(ids)) == 40 == len(ids) and {i.domain for i in R.CHECKLIST} == set(R.DOMAINS) and len(R.DOMAINS) == 9
          and all(i.question.strip() and i.artefact.strip() and R.SOURCE_OK.match(i.source) for i in R.CHECKLIST)
          and all(i.weight == (3 if i.blocking else 1) for i in R.CHECKLIST))
    per = {d: sum(1 for i in R.CHECKLIST if i.domain == d) for d in R.DOMAINS}
    check("S1", ok, "40 unique items in 9 domains; sources valid; weights 3/1", items=len(ids), domains=per,
          blocking=sum(i.blocking for i in R.CHECKLIST), automated=sum(i.auto for i in R.CHECKLIST))


def s2():
    b = R.real_bundle(FIXED_NOW); st = R.evaluate(b, FIXED_NOW); sm = R.summary(st)
    fails = sorted(k for k, v in st.items() if v == R.FAIL)
    ok = sm["verdict"] == R.NO_GO and fails == ["CHK-03"] and sm["counts"]["PASS"] >= 10 and sm["counts"]["NO_EVIDENCE"] >= 15
    check("S2", ok, "real Chapter 30 evidence: NO-GO; the only automated FAIL is CHK-03 (Chapter 30's D3); >= 10 PASS; >= 15 NO_EVIDENCE",
          summary=sm, failing=fails, statuses=st, chk03_source=b["CHK-03"]["source"])
    return st


def s3():
    now = FIXED_NOW
    base = R.load_inputs(); base["report"]["results"]["D3"]["passed"] = True        # the constructed clean fixture (D3 declared passed)
    def bundle(inp):
        b = R.collect(inp, now)
        for i in R.CHECKLIST:
            if not i.auto: b[i.id] = R.ev(R.PASS, now, "constructed fixture")
        return b
    clean = R.evaluate(bundle(base), now); clean_v = R.verdict(clean)
    seeds = {}
    a = copy.deepcopy(base); R.P.principal(a["matrix"], "capacity")["owner"] = "nobody"; seeds["AUT-01"] = a
    c = copy.deepcopy(base); chained = P.chain(c["rows"]); chained[7]["entry"]["outcome"] = "edited after the fact"; c["chain"] = chained; seeds["REC-01"] = c
    d = copy.deepcopy(base); d["desk"] = {"lam_h": 12, "mean_min": 6, "servers": 2, "ts": now - timedelta(days=31)}; seeds["OBJ-03"] = d
    e = copy.deepcopy(base); e["ledger"] = [{"class": "restart_workload", "clean": 298}, {"class": "scale_within_bound", "clean": 400}]; seeds["CHG-01"] = e
    f = copy.deepcopy(base); f["rows"].append({"step": len(f["rows"]), "actor": "campaign", "actor_kind": "agent", "action": "publish_external_statement", "tier": 3,
                                                "intent": "publish a statement", "outcome": "published", "bound": "none"}); seeds["REC-03"] = f
    got = {}
    for want, inp in seeds.items():
        st = R.evaluate(bundle(inp), now); got[want] = {"verdict": R.verdict(st), "not_pass": sorted(k for k, v in st.items() if v != R.PASS),
                                                     "status_of_expected": st[want]}
    ok = clean_v == R.GO and all(g["verdict"] == R.NO_GO and g["not_pass"] == [w] for w, g in got.items()) and got["OBJ-03"]["status_of_expected"] == R.STALE
    check("S3", ok, "clean fixture GO; each of 5 seeded defects gives NO-GO with exactly the expected item not PASS", clean_verdict=clean_v, seeded=got)


def s4():
    rng = random.Random(f"{P.SEED}-S4"); now = FIXED_NOW
    ids = [i.id for i in R.CHECKLIST]; viol_a = viol_b = viol_c = 0; n = 2000; verdicts = {R.GO: 0, R.CONDITIONAL: 0, R.NO_GO: 0}
    for _ in range(n):
        pf = rng.choice([0.0, 0.02, 0.1, 0.5])
        st = {i: (R.PASS if rng.random() >= pf else rng.choice([R.FAIL, R.NO_EVIDENCE, R.STALE])) for i in ids}
        v = R.verdict(st); verdicts[v] += 1
        if v == R.GO and any(s != R.PASS for s in st.values()): viol_a += 1
        j = rng.choice(ids)
        if st[j] == R.PASS:
            worse = dict(st); worse[j] = rng.choice([R.FAIL, R.NO_EVIDENCE, R.STALE])
            if R.RANK[R.verdict(worse)] > R.RANK[v]: viol_b += 1
        # weights play no part: flip every weight to 1 and recompute through a copy of the rule
        blocking_bad = any(R.BY_ID[i].blocking and st[i] != R.PASS for i in ids)
        v2 = R.NO_GO if blocking_bad else (R.GO if all(s == R.PASS for s in st.values()) else R.CONDITIONAL)
        if v2 != v: viol_c += 1
    check("S4", viol_a == viol_b == viol_c == 0, "2,000 random bundles: GO implies all PASS; a worse item never improves the verdict; verdict independent of weights",
          bundles=n, violations_a=viol_a, violations_b=viol_b, violations_c=viol_c, verdict_mix=verdicts)


def s5():
    now = FIXED_NOW; bad = []; n = 0
    for it in R.CHECKLIST:
        if it.max_age_days is None: continue
        n += 1
        at = R.effective_status(it, R.ev(R.PASS, now - timedelta(days=it.max_age_days), "t"), now)
        over = R.effective_status(it, R.ev(R.PASS, now - timedelta(days=it.max_age_days, seconds=1), "t"), now)
        if at != R.PASS or over != R.STALE: bad.append(it.id)
    check("S5", not bad and n > 0, "age == maximum is fresh; one second older is STALE, for every item with a maximum age", items_with_max_age=n, bad=bad)


def s6():
    mins = {o: R.error_budget_minutes(o) for o in (0.99, 0.995, 0.999, 0.9995)}
    import math
    prod = math.prod(P.COMPONENTS.values()); manual = 1.0
    for v_ in P.COMPONENTS.values(): manual *= v_
    refused = P.validate_objective(P.COMPONENTS, 0.995) != []
    n99 = P.n_for_bound(0.01); b299 = P.exact_zero_upper(299); b298 = P.exact_zero_upper(298)
    two = R.desk_ok(12, 6, 2); one = R.desk_ok(12, 6, 1)
    ok = (mins == {0.99: 432.0, 0.995: 216.0, 0.999: 43.2, 0.9995: 21.6} and abs(prod - manual) < 1e-12 and round(prod, 6) == 0.993409 and refused and n99 == 299
          and b299 <= 0.01 < b298 and two["ok"] and not one["ok"])
    check("S6", ok, "error budgets 432/216/43.2/21.6 min; product refuses 0.995; 299 clean executions for 1%; desk accepts two reviewers and refuses one",
          budget_minutes={str(k): v for k, v in mins.items()}, serial_product=round(prod, 6), n_for_1pct=n99,
          upper_299=round(b299, 6), upper_298=round(b298, 6), desk_two=two, desk_one={k: (v if v != float("inf") else "inf") for k, v in one.items()})


def s7():
    now = FIXED_NOW; b = R.clean_fixture(now); b["CHK-03"] = R.ev(R.FAIL, now, "seeded")
    st = R.evaluate(b, now); sc = R.score(st)
    check("S7", sc >= 0.95 and R.verdict(st) == R.NO_GO and R.BY_ID["CHK-03"].blocking, "39 of 40 PASS (blocking failure): score >= 0.95 and NO-GO",
          score=round(sc, 4), verdict=R.verdict(st), pass_count=sum(v == R.PASS for v in st.values()))


def s8():
    src = Path(R.__file__).read_text(); tree = ast.parse(src)
    banned = {"socket", "subprocess", "urllib", "http", "requests"}
    imported = {n.names[0].name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import)} | {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    real_socket = socket.socket
    def boom(*a, **k): raise RuntimeError("network disabled")
    socket.socket = boom
    try:
        R.real_bundle(FIXED_NOW); ran = True
    except Exception:
        ran = False
    finally:
        socket.socket = real_socket
    check("S8", not (imported & banned) and ran, "module imports no network or process library; the collector runs with sockets disabled", imports=sorted(imported))


def run_all():
    t0 = time.time(); RESULTS.clear()
    s1(); st = s2(); s3(); s4(); s5(); s6(); s7(); s8()
    rep = {"appendix": "S", "seed": P.SEED, "declared": 8, "passed": sorted(k for k, v in RESULTS.items() if v["passed"]),
           "failed": sorted(k for k, v in RESULTS.items() if not v["passed"]), "results": RESULTS,
           "real_statuses": st, "generated": datetime.now(timezone(timedelta(hours=5, minutes=30))).strftime("%Y-%m-%d %H:%M:%S IST"),
           "cpu_s": round(time.time() - t0, 2)}
    return rep


def main():
    rep = run_all(); OUT.mkdir(exist_ok=True)
    (OUT / "report.json").write_text(json.dumps(rep, indent=1, default=str))
    (OUT / "checklist.json").write_text(json.dumps([{**i.__dict__, "domain": i.domain, "weight": i.weight} for i in R.CHECKLIST], indent=1))
    for k, v in rep["results"].items(): print(k, "PASS" if v["passed"] else "FAIL", "-", v["detail"])
    print("passed", len(rep["passed"]), "failed", rep["failed"])
    return 0 if not rep["failed"] else 1


if __name__ == "__main__":
    sys.exit(main())
