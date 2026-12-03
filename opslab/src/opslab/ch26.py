"""Chapter 26 lab runner: the 27 declared checks of 04-code/ch26/DECLARED.md plus descriptive step S1.

Run:  PYTHONPATH=src python3 -m opslab.ch26     (writes ../ch26/report.json and ../ch26/action-record-ch26.jsonl)
Simulated throughout: no real infrastructure, no network, no model calls. Seed 2026.
"""
from __future__ import annotations

import json
import platform
import sys
import time
from pathlib import Path

from . import durable26 as D

T = "payments-authoriser"
OUT = Path(__file__).resolve().parents[3] / "ch26"


def fresh(faults=(), cap=10, targets=(T,), fencing=True):
    w = D.make_world(targets=targets, cap=cap, fencing=fencing, faults=faults)
    s = D.Store(w.clock)
    return w, s


def run_one(faults=(), wf="wf-1", revert=False, kind="shift_traffic", code=None, pivot_missing=False):
    w, s = fresh(faults)
    if revert:
        w.estate.revert_weight.add(T)
    if pivot_missing:
        w.estate.pivot_missing.add(T)
    pre = w.estate.read(T)
    factory = lambda n: D.Worker(f"worker-{n}", s, w, code=code)   # noqa: E731
    starter = factory(99)
    crashes_at_start = 0
    while True:
        try:
            starter.start(wf, kind, D.standard_input(T), D.proposal_for(T))
            break
        except D.Crash:
            crashes_at_start += 1
            if s.history(wf):
                break
    D.relay(s, w.desk)
    out, crashes = D.drive(s, w, wf, T, factory)
    return {"w": w, "s": s, "out": out, "crashes": crashes + crashes_at_start, "pre": pre, "post": w.estate.read(T)}


def clean_points(kind="shift_traffic", revert=False, pivot_missing=False):
    r = run_one(kind=kind, revert=revert, pivot_missing=pivot_missing)
    pts = []
    for e in r["s"].history("wf-1"):
        d = e["data"]
        if e["type"] == "Scheduled":
            pts += [f"before:{d['cmd']}:{d['name']}", f"effect:{d['cmd']}:{d['name']}", f"after:{d['cmd']}:{d['name']}"]
        if e["type"] == "WaitStarted":
            pts += [f"before:{d['cmd']}:wait", f"after:{d['cmd']}:wait"]
    return pts, r


def half_made(st, pre, scale=2, weight=50):
    """Final states: 'none', 'full', or 'half' (some but not all of the change)."""
    dc, dw = st["canary"] - pre["canary"], st["weight"] - pre["weight"]
    if dc == 0 and dw == 0:
        return "none"
    if dc == scale and st["weight"] == weight:
        return "full"
    return "half"


# ------------------------------------------------------------------------------------------------ A
def step_a(durable_sweep):
    unknown, half, rows = 0, 0, []
    for pt in ["intent:before_write:1", "intent:after_write:1", "intent:before_write:2", "intent:after_write:2"]:
        w, _ = fresh([pt])
        pre = w.estate.read(T)
        rec = D.intent_runner(w, T)
        intents = [r for r in rec if r["kind"] == "intent"]
        results = {r["step"] for r in rec if r["kind"] == "result"}
        dangling = [r for r in intents if r["step"] not in results]
        changed_after_dangling = any(f"after_write:{r['step']}" in pt for r in dangling)
        state = half_made(w.estate.read(T), pre)
        unknown += int(bool(dangling) and changed_after_dangling)
        half += int(state == "half")
        rows.append({"crash": pt, "record": [r["kind"] for r in rec], "final": state})
    d_half = sum(1 for r in durable_sweep if r["final"] == "half")
    return {"A1": {"pass": unknown >= 1, "unknown_outcomes": unknown, "rows": rows},
            "A2": {"pass": half >= 1, "half_made": half},
            "A3": {"pass": d_half == 0, "durable_half_made": d_half, "points": len(durable_sweep),
                   "finals": {k: sum(1 for r in durable_sweep if r["final"] == k) for k in ("none", "full", "half")}}}


# ------------------------------------------------------------------------------------------------ B
def sweep(points, revert=False, kind="shift_traffic", pivot_missing=False):
    rows = []
    for pt in points:
        r = run_one([pt], revert=revert, kind=kind, pivot_missing=pivot_missing)
        w, s = r["w"], r["s"]
        hist = s.history("wf-1")
        keys = sorted({e["data"]["args"]["key"] for e in hist if e["type"] == "Scheduled" and e["data"]["name"] == "execute"})
        _, unknown = D.record_from_history(hist)
        res = w.ledger.res.get("wf-1")
        rows.append({"crash": pt, "fired": list(w.faults.fired), "status": r["out"]["status"], "crashes": r["crashes"],
                     "applied_per_key": {k: w.estate.count(k) for k in keys},
                     "execute_invocations": w.calls.get("execute", 0), "execute_keys": len(keys),
                     "reservations": len(w.ledger.res), "reservation_state": res and res["state"],
                     "unknown": len(unknown), "final": half_made(r["post"], r["pre"]),
                     "post": r["post"], "pre": r["pre"]})
    return rows


def step_b(rows, base_points):
    terminal = {"completed", "compensated", "expired", "rejected", "stale_precondition", "refused_by_bound",
                "reapproval_required", "escalated"}
    b1 = all(r["status"] in terminal for r in rows)
    b2_once = all(all(v == 1 for v in r["applied_per_key"].values()) for r in rows)
    b2_multi = sum(1 for r in rows if r["execute_invocations"] > r["execute_keys"])
    b3 = all(r["reservations"] == 1 and r["reservation_state"] == ("consumed" if r["status"] == "completed" else "released")
             for r in rows)
    # B4: strict replay of a clean, finished workflow
    r = run_one()
    rep = D.strict_replay(r["s"], r["w"], "wf-1")
    b5 = all(r_["unknown"] == 0 for r_ in rows)
    # B6: naive baseline sweep
    dup, leak, nrows = 0, 0, []
    for pt in ["naive:after_reserve:wf-1", "naive:after_w1:wf-1", "naive:after_w2:wf-1"]:
        w, _ = fresh([pt])
        out = D.naive_runner(w, "wf-1", T)
        scale_writes = sum(1 for x in w.estate.writes if x["op"] == "scale")
        weight_writes = sum(1 for x in w.estate.writes if x["op"] == "weight")
        leaked = sum(1 for x in w.ledger.res.values() if x["state"] == "reserved") - (1 if out["status"] == "completed" else 0)
        dup += int(scale_writes > 1 or weight_writes > 1)
        leak += int(leaked > 0)
        nrows.append({"crash": pt, "status": out["status"], "scale_writes": scale_writes, "weight_writes": weight_writes,
                      "canary_after": w.estate.canary[T], "leaked_reservations": leaked})
    return {"B1": {"pass": b1, "points": len(rows), "statuses": sorted({r_["status"] for r_ in rows})},
            "B2": {"pass": b2_once and b2_multi >= 1, "every_write_applied_once": b2_once,
                   "points_with_repeat_invocation": b2_multi},
            "B3": {"pass": b3},
            "B4": {"pass": rep["activity_calls"] == 0 and rep["matches_finished"], **rep},
            "B5": {"pass": b5, "unknown_total": sum(r_["unknown"] for r_ in rows)},
            "B6": {"pass": dup + leak >= 1, "points_with_duplicate_write": dup, "points_with_leak": leak, "rows": nrows}}


# ------------------------------------------------------------------------------------------------ C
def step_c():
    r = run_one(revert=True)
    hist = r["s"].history("wf-1")
    execs = [e["data"]["args"] for e in hist if e["type"] == "Scheduled" and e["data"]["name"] == "execute"]
    order = [a["key"].split(":")[1] for a in execs]
    same = all(r["post"][k] == r["pre"][k] for k in ("canary", "weight", "flushed"))
    c1 = (r["out"]["status"] == "compensated" and order == ["w1", "w2", "c2", "c1"] and same
          and r["w"].ledger.res["wf-1"]["state"] == "released")
    pts, _ = clean_points(revert=True)
    comp_pts = [p for p in pts if p.split(":")[1].isdigit() and int(p.split(":")[1]) >= 8]   # cmds from compensation on
    rows = sweep(comp_pts, revert=True)
    c2 = all(x["status"] == "compensated" and all(v == 1 for v in x["applied_per_key"].values()) and x["final"] == "none"
             for x in rows)
    # C3: pivot ordering, escalation, and the validator
    r3 = run_one(kind="shift_and_flush", pivot_missing=True)
    h3 = r3["s"].history("wf-1")
    seq = [e["data"]["args"]["key"].split(":")[1] for e in h3 if e["type"] == "Scheduled" and e["data"]["name"] == "execute"]
    verifies = [e["data"]["cmd"] for e in h3 if e["type"] == "Scheduled" and e["data"]["name"] == "verify"]
    pivot_cmd = next(e["data"]["cmd"] for e in h3 if e["type"] == "Scheduled" and e["data"].get("args", {}).get("key", "").endswith(":pivot"))
    notes = [e["data"] for e in h3 if e["type"] == "Note"]
    try:
        D.validate_saga([{"name": "flush", "compensable": False}, {"name": "weight", "compensable": True}])
        rejects_bad = False
    except ValueError:
        rejects_bad = True
    comp_after_pivot = [k for k in seq[seq.index("pivot"):] if k.startswith("c")]
    c3 = (r3["out"]["status"] == "escalated" and seq == ["w1", "w2", "pivot"] and verifies[0] < pivot_cmd
          and not comp_after_pivot and any(n["kind"] == "escalation" for n in notes) and rejects_bad)
    return {"C1": {"pass": c1, "order": order, "final_equals_pre": same, "status": r["out"]["status"]},
            "C2": {"pass": c2, "points": len(rows), "statuses": sorted({x["status"] for x in rows})},
            "C3": {"pass": c3, "status": r3["out"]["status"], "write_order": seq, "escalations": len(notes),
                   "validator_rejects_compensable_after_pivot": rejects_bad}}


# ------------------------------------------------------------------------------------------------ D
def fencing_schedule(fencing):
    w, _ = fresh(fencing=fencing)
    L = w.leases
    a = L.acquire("res:" + T, "worker-A", ttl=10)
    w.clock.advance(15)                       # A pauses (a long GC pause, a frozen VM) past its lease
    b = L.acquire("res:" + T, "worker-B", ttl=10)
    w.estate.write(T, "weight", 50, key="B-write", token=b, who="worker-B")
    applied_stale = True
    try:
        w.estate.write(T, "weight", 0, key="A-write", token=a, who="worker-A")
    except D.FencedOut:
        applied_stale = False
    return {"tokens": [a, b], "stale_write_applied": applied_stale, "final_weight": w.estate.weight[T],
            "rejected": len(w.estate.rejected)}


def step_d():
    f = fencing_schedule(True)
    nf = fencing_schedule(False)
    w, _ = fresh()
    rnd = D.rng()
    for _ in range(1000):
        w.clock.advance(rnd.choice([1, 5, 12, 31]))
        w.leases.acquire("res:" + T, rnd.choice(["A", "B", "C"]), ttl=rnd.choice([5, 10, 30]))
    toks = w.leases.issued
    mono = all(b > a for a, b in zip(toks, toks[1:]))
    # D4: two workers race from the same snapshot
    w4, s4 = fresh()
    W1, W2 = D.Worker("w1", s4, w4), D.Worker("w2", s4, w4)
    W1.start("wf-1", "shift_traffic", D.standard_input(T), D.proposal_for(T))
    W1.run("wf-1", ignore_lease=True)
    D.approve(s4, w4, "wf-1", T)
    snap = s4.history("wf-1")
    first = W1.run("wf-1", ignore_lease=True, snapshot=snap)
    second = W2.run("wf-1", ignore_lease=True, snapshot=snap)
    keys = ["wf-1:w1", "wf-1:w2"]
    d4 = first["status"] == "completed" and second["status"] == "conflict" and all(w4.estate.count(k) == 1 for k in keys)
    return {"D1": {"pass": not f["stale_write_applied"] and f["final_weight"] == 50, **f},
            "D2": {"pass": nf["stale_write_applied"] and nf["final_weight"] == 0, **nf},
            "D3": {"pass": mono and len(toks) >= 500, "grants": len(toks), "strictly_increasing": mono},
            "D4": {"pass": d4, "first": first["status"], "second": second["status"], "store_conflicts": s4.conflicts,
                   "applied": {k: w4.estate.count(k) for k in keys}}}


# ------------------------------------------------------------------------------------------------ E
def step_e():
    # E1 Proposal changed after approval
    w, s = fresh()
    W = D.Worker("w", s, w)
    W.start("wf-1", "shift_traffic", D.standard_input(T), D.proposal_for(T))
    W.run("wf-1")
    D.approve(s, w, "wf-1", T)
    w.proposals["wf-1"] = D.proposal_for(T, scale=4)          # edited after the approval
    o1 = W.run("wf-1")
    e1 = o1["status"] == "reapproval_required" and not w.estate.writes
    # E2 late approval, with a crash during the wait
    w, s = fresh(["after:0:wait"])
    W = D.Worker("w", s, w)
    W.start("wf-1", "shift_traffic", D.standard_input(T, ttl=900), D.proposal_for(T))
    try:
        W.run("wf-1")
        crashed = False
    except D.Crash:
        crashed = True
    w.clock.advance(1200)                                      # nobody is running; the deadline passes
    D.approve(s, w, "wf-1", T)                                 # the approval arrives late
    o2 = D.Worker("w2", s, w).run("wf-1")
    e2 = crashed and o2["status"] == "expired" and not w.estate.writes
    # E3 precondition drift
    w, s = fresh()
    W = D.Worker("w", s, w)
    W.start("wf-1", "shift_traffic", D.standard_input(T), D.proposal_for(T))
    W.run("wf-1")
    D.approve(s, w, "wf-1", T)
    w.estate.drift(T)
    o3 = W.run("wf-1")
    notes3 = [e["data"] for e in s.history("wf-1") if e["type"] == "Note"]
    e3 = o3["status"] == "stale_precondition" and not w.estate.writes and any(n["kind"] == "proposal" for n in notes3)
    # E4 approval while no worker runs
    w, s = fresh()
    W = D.Worker("w", s, w)
    W.start("wf-1", "shift_traffic", D.standard_input(T), D.proposal_for(T))
    W.run("wf-1")
    del W                                                      # the worker process is gone
    D.approve(s, w, "wf-1", T)
    w.clock.advance(25)
    o4 = D.Worker("w-new", s, w).run("wf-1")
    h4 = s.history("wf-1")
    resolved = [e for e in h4 if e["type"] == "WaitResolved"]
    e4 = o4["status"] == "completed" and len(resolved) == 1 and w.estate.count("wf-1:w1") == 1
    return {"E1": {"pass": e1, "status": o1["status"]},
            "E2": {"pass": e2, "status": o2["status"], "crashed_during_wait": crashed},
            "E3": {"pass": e3, "status": o3["status"], "notes": notes3},
            "E4": {"pass": e4, "status": o4["status"], "wait_resolutions": len(resolved)}}


# ------------------------------------------------------------------------------------------------ F
def step_f():
    pts = ["start:before_commit:wf-1", "start:after_commit:wf-1", "relay:after_deliver:card:wf-1", None]
    rows, bad = [], 0
    for pt in pts:
        w, s = fresh([pt] if pt else [])
        W = D.Worker("w", s, w)
        try:
            W.start("wf-1", "shift_traffic", D.standard_input(T), D.proposal_for(T))
        except D.Crash:
            pass
        for _ in range(3):                                     # the relay process is restarted after a crash
            try:
                D.relay(s, w.desk, w.faults)
                break
            except D.Crash:
                continue
        persisted = bool(s.history("wf-1"))
        cards = len(w.desk.cards)
        ok = cards == (1 if persisted else 0)
        bad += int(not ok)
        rows.append({"crash": pt, "persisted": persisted, "cards": cards, "deliveries": w.desk.deliveries})
    # dual write: store then call the Desk (and the reverse order)
    drows, dbad = [], 0
    for order, pt in [("store_then_desk", "dual:after_store"), ("desk_then_store", "dual:after_desk"), ("store_then_desk", None)]:
        w, s = fresh([pt] if pt else [])
        prop = D.proposal_for(T)
        w.proposals["wf-1"] = prop
        try:
            if order == "store_then_desk":
                s.append("wf-1", "Started", {"kind": "shift_traffic", "input": D.standard_input(T)}, expect=0)
                w.faults.hit("dual:after_store")
                w.desk.deliver("card:wf-1", {"wf": "wf-1"})
            else:
                w.desk.deliver("card:wf-1", {"wf": "wf-1"})
                w.faults.hit("dual:after_desk")
                s.append("wf-1", "Started", {"kind": "shift_traffic", "input": D.standard_input(T)}, expect=0)
        except D.Crash:
            pass
        persisted = bool(s.history("wf-1"))
        cards = len(w.desk.cards)
        ok = cards == (1 if persisted else 0)
        dbad += int(not ok)
        drows.append({"order": order, "crash": pt, "persisted": persisted, "cards": cards})
    return {"F1": {"pass": bad == 0, "rows": rows}, "F2": {"pass": dbad >= 1, "inconsistent": dbad, "rows": drows}}


# ------------------------------------------------------------------------------------------------ G
def step_g():
    pts, _ = clean_points()
    reserve_effect = next(p for p in pts if p.startswith("effect:") and p.endswith(":reserve_budget"))
    out = {}
    for name, code in [("unversioned", {"shift_traffic": D.shift_traffic_v2_unversioned}),
                       ("versioned", {"shift_traffic": D.shift_traffic_v2})]:
        w, s = fresh([reserve_effect])
        W = D.Worker("v1-worker", s, w)
        W.start("wf-old", "shift_traffic", D.standard_input(T), D.proposal_for(T))
        W.run("wf-old")
        D.approve(s, w, "wf-old", T)
        try:
            W.run("wf-old")
        except D.Crash:
            pass
        w.clock.advance(25)
        W2 = D.Worker("v2-worker", s, w, code=code)              # the deploy lands while wf-old is in flight
        try:
            o = W2.run("wf-old")
            err = None
        except D.NonDeterminismError as e:
            o, err = {"status": "nondeterminism"}, str(e)
        res = {"old": o["status"], "error": err}
        if name == "versioned":
            W2.start("wf-new", "shift_traffic", D.standard_input(T, requested_at=w.clock.now()), D.proposal_for(T))
            W2.run("wf-new")
            D.approve(s, w, "wf-new", T)
            on = W2.run("wf-new")
            hn = s.history("wf-new")
            res["new"] = on["status"]
            res["new_took_v2_path"] = any(e["type"] == "Scheduled" and e["data"]["name"] == "check_change_freeze" for e in hn)
            res["old_took_v1_path"] = not any(e["type"] == "Scheduled" and e["data"]["name"] == "check_change_freeze"
                                              for e in s.history("wf-old"))
        out[name] = res
    g1 = out["unversioned"]["old"] == "nondeterminism"
    v = out["versioned"]
    g2 = v["old"] == "completed" and v["new"] == "completed" and v["new_took_v2_path"] and v["old_took_v1_path"]
    return {"G1": {"pass": g1, **out["unversioned"]}, "G2": {"pass": g2, **v}}


# ------------------------------------------------------------------------------------------------ H
def step_h(n=200, cap=300, seed=2026):
    targets = tuple(f"svc-{i:03d}" for i in range(n))
    rnd = D.rng(seed)
    labels = (["before:{c}:{a}", "effect:{c}:{a}", "after:{c}:{a}"])
    sched = [(1, "load_proposal"), (2, "read_state"), (3, "reserve_budget"), (4, "acquire_lease"), (5, "execute"),
             (6, "execute"), (7, "verify"), (8, "commit_budget")]
    faults = []
    for i in range(n):
        if rnd.random() < 0.5:
            c, a = rnd.choice(sched)
            faults.append(rnd.choice(labels).format(c=c, a=a) + f"@wf-{i:03d}")
    w = D.make_world(targets=targets, cap=cap)
    s = D.Store(w.clock)
    fault_by_wf = {}
    for f in faults:
        p, wf = f.split("@")
        fault_by_wf[wf] = p
    fault_objs = {f"wf-{i:03d}": D.Faults([fault_by_wf[f"wf-{i:03d}"]] if f"wf-{i:03d}" in fault_by_wf else [])
                  for i in range(n)}
    reverts = set(rnd.sample(targets, 10))
    w.estate.revert_weight |= reverts
    workers = {0: 0, 1: 0}
    W = lambda k: D.Worker(f"cp{k}-gen{workers[k]}", s, w)        # noqa: E731
    live = {0: W(0), 1: W(1)}
    for i in range(n):
        wf = f"wf-{i:03d}"
        live[0].start(wf, "shift_traffic", D.standard_input(targets[i], ttl=10_000), D.proposal_for(targets[i]))
    D.relay(s, w.desk)
    status, approved, crashes = {}, set(), 0
    rounds = 0
    while len(status) < n and rounds < 200:
        rounds += 1
        order = list(range(n))
        rnd.shuffle(order)
        for i in order:
            wf = f"wf-{i:03d}"
            if wf in status:
                continue
            k = rnd.choice([0, 1])
            w.faults = fault_objs[wf]          # fix after the second run: one Faults object per workflow
            try:
                o = live[k].run(wf)
            except D.Crash:
                crashes += 1
                workers[k] += 1
                live[k] = W(k)
                continue
            if o["status"] == "waiting" and wf not in approved:
                D.approve(s, w, wf, targets[i])
                approved.add(wf)
            elif o["status"] not in ("waiting", "busy", "conflict", "parked"):
                status[wf] = o["status"]
        w.clock.advance(25)
    dup = sum(1 for wf in status for k in (f"{wf}:w1", f"{wf}:w2", f"{wf}:c1", f"{wf}:c2") if w.estate.count(k) > 1)
    counts = {k: sum(1 for v in status.values() if v == k) for k in sorted(set(status.values()))}
    leaked = sum(1 for r in w.ledger.res.values() if r["state"] == "reserved")
    h1 = (len(status) == n and dup == 0 and w.ledger.max_used <= cap and leaked == 0)
    # S1: the same population, naive runner
    wn = D.make_world(targets=targets, cap=cap)
    rnd2 = D.rng(seed)
    ndup = nhalf = 0
    nout = {}
    for i in range(n):
        wf = f"wf-{i:03d}"
        p = rnd2.choice(["naive:after_reserve:", "naive:after_w1:", "naive:after_w2:", None, None])
        wn.faults.points = {p + wf} if p else set()
        o = D.naive_runner(wn, wf, targets[i])
        nout[o["status"]] = nout.get(o["status"], 0) + 1
        sc = sum(1 for x in wn.estate.writes if x["who"] == wf and x["op"] == "scale")
        ndup += int(sc > 1)
        nhalf += int(wn.estate.canary[targets[i]] not in (0, 2))
    s1 = {"outcomes": nout, "workflows_with_duplicate_scale_write": ndup, "targets_with_wrong_canary_size": nhalf,
          "reservations_made": len(wn.ledger.res), "extra_reservations": len(wn.ledger.res) - nout.get("completed", 0),
          "ledger_max_used": wn.ledger.max_used,
          "note": "descriptive; the naive runner reserves again on every restart and has no commit or release step"}
    # H2: the Switch
    ws, ss = fresh(targets=tuple(f"t{i}" for i in range(20)), cap=100)
    Wk = D.Worker("cp", ss, ws)
    for i in range(20):
        Wk.start(f"s-{i}", "shift_traffic", D.standard_input(f"t{i}", ttl=10_000), D.proposal_for(f"t{i}"))
    done = {}
    for i in range(10):
        Wk.run(f"s-{i}")
        D.approve(ss, ws, f"s-{i}", f"t{i}")
        done[f"s-{i}"] = Wk.run(f"s-{i}")["status"]
    for i in range(10, 20):
        Wk.run(f"s-{i}")
        D.approve(ss, ws, f"s-{i}", f"t{i}")
    ws.clock.advance(1)                    # fix after first run: the clock had not moved, so pre-Switch events
    ss.set_switch(True)                    # carried the Switch's own timestamp and were counted as after it
    t_switch = ws.clock.now()
    execs_before = ws.calls.get("execute", 0)
    parked = [Wk.run(f"s-{i}")["status"] for i in range(10, 20)]
    execs_during = ws.calls.get("execute", 0) - execs_before
    sched_after = sum(1 for wf in ss.workflows() for e in ss.history(wf)
                      if e["type"] == "Scheduled" and e["data"]["name"] == "execute" and e["at"] >= t_switch)
    ss.set_switch(False)
    ws.clock.advance(25)
    after = [Wk.run(f"s-{i}")["status"] for i in range(10, 20)]
    h2 = execs_during == 0 and sched_after == 0 and all(p == "parked" for p in parked) and all(a == "completed" for a in after)
    fired = sum(len(f.fired) for f in fault_objs.values())
    return {"H1": {"pass": h1, "workflows": n, "crash_points_planned": len(fault_by_wf), "crash_points_fired": fired, "terminal": len(status), "outcomes": counts, "crashes": crashes,
                   "duplicate_writes": dup, "ledger_cap": cap, "ledger_max_used": w.ledger.max_used,
                   "leaked_reservations": leaked, "store_conflicts": s.conflicts, "rounds": rounds,
                   "execute_invocations": w.calls.get("execute", 0)},
            "H2": {"pass": h2, "parked": parked.count("parked"), "executes_while_engaged": execs_during,
                   "scheduled_after_switch": sched_after, "completed_after_release": after.count("completed")},
            "S1": s1}


def main():
    t0 = time.time()
    pts, clean = clean_points()
    rows = sweep(pts)
    res = {}
    res.update(step_a(rows))
    res.update(step_b(rows, pts))
    res.update(step_c())
    res.update(step_d())
    res.update(step_e())
    res.update(step_f())
    res.update(step_g())
    res.update(step_h())
    checks = [k for k in res if k != "S1"]
    passed = [k for k in checks if res[k]["pass"]]
    rep = {"generated": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "python": sys.version.split()[0],
           "platform": platform.platform(), "seed": 2026, "runtime_s": round(time.time() - t0, 2),
           "crash_points_in_sweep": len(pts), "checks": len(checks), "passed": len(passed),
           "failed": [k for k in checks if not res[k]["pass"]], "results": res, "sweep": rows}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "report.json").write_text(json.dumps(rep, indent=1, default=str))
    with open(OUT / "action-record-ch26.jsonl", "w") as f:
        for e in clean["s"].history("wf-1"):
            f.write(json.dumps({"wf": "wf-1", **e}, sort_keys=True) + "\n")
    for k in checks:
        print(f"{k:3s} {'PASS' if res[k]['pass'] else 'FAIL'}  " +
              json.dumps({x: y for x, y in res[k].items() if x not in ("pass", "rows")}, default=str))
    print("S1  (descriptive) " + json.dumps(res["S1"]))
    print(f"\n{len(passed)} of {len(checks)} declared checks passed; crash points in sweep: {len(pts)}; "
          f"runtime {rep['runtime_s']} s; Python {rep['python']}")
    return rep


if __name__ == "__main__":
    main()
