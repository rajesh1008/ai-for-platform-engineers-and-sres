"""Chapter 28 runner: the 28 declared checks (04-code/ch28/DECLARED.md) and descriptive steps. Writes ../ch28/report.json and the Action Record."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
import time
from pathlib import Path

import yaml

from . import stateful28 as S

HERE = Path(__file__).resolve().parents[2]          # 04-code/opslab
OUT = HERE.parent / "ch28"
MATRIX = HERE / "config" / "authority-stateful28.yaml"
RESULTS: dict[str, dict] = {}
RECORD: list[dict] = []


def check(cid, passed, detail, **vals):
    RESULTS[cid] = {"passed": bool(passed), "detail": detail, **vals}


def fresh(n=10_000):
    con = S.make_db(n); ctx = S.Ctx(con); return con, ctx


def run_to(ctx, steps, stop_before):
    return S.Runner(ctx, steps).run(stop_before=stop_before)


# ------------------------------------------------------------------------------------------------ A
def checks_a():
    # A1
    errs = {}
    con, ctx = fresh(); steps = S.make_steps(ctx); names = [s.name for s in steps]
    r = S.Runner(ctx, steps)
    app_for = lambda v: S.App(con, v)
    base = S.deployed(con)
    errs["start v1"] = app_for(1).exercise()
    for s in steps[:-1]:
        if s.name == "soak_tombstone":      # the unregistered reader makes this step halt; handled in B2
            break
        r.run(stop_before=steps[steps.index(s) + 1].name)
        v = S.deployed(con)
        errs[f"after {s.name}: v{v}"] = app_for(v).exercise()
        if s.name in ("add_columns", "dual_write", "backfill", "verify"):
            errs[f"after {s.name}: previous v{max(1, v-1)}"] = app_for(max(1, v - 1)).exercise()
    check("A1", all(v == 0 for v in errs.values()), "deployed application version had zero errors after each of steps 1 to 7 (the tombstone), and the previous version had zero errors through step 4", errors=errs)
    # A2: one-shot migration while v1 runs
    con2, _ = fresh()
    con2.execute("ALTER TABLE customers ADD COLUMN given_name TEXT"); con2.execute("ALTER TABLE customers ADD COLUMN family_name TEXT")
    con2.execute("UPDATE customers SET given_name = substr(full_name,1,instr(full_name,' ')-1), family_name = substr(full_name,instr(full_name,' ')+1)")
    con2.execute("ALTER TABLE customers DROP COLUMN full_name")
    e = S.App(con2, 1).exercise()
    check("A2", e > 0, "a v1 application against a one-shot split-and-drop failed on every operation", v1_errors_of_200=e)
    # A3
    ctx3 = S.Ctx(S.make_db(10)); good = S.make_steps(ctx3)
    bad = list(good) + [S.Step("late_compensable", True, lambda: None, lambda: None, lambda: False)]
    two = good[:-1] + [S.Step("drop_other", False, lambda: None, None, lambda: False), good[-1]]
    two_ok = good[:-1] + [S.Step("drop_other", False, lambda: None, None, lambda: False), S.Step("p2", False, lambda: None, None, lambda: False, declared_second_pivot=True)]
    res = {}
    for k, plan in {"compensable_after_pivot": bad, "two_pivots_undeclared": two}.items():
        try: S.validate_plan(plan); res[k] = "accepted"
        except S.Refused as ex: res[k] = f"refused: {ex}"
    try: S.validate_plan(two_ok); res["two_pivots_declared"] = "accepted"
    except S.Refused as ex: res["two_pivots_declared"] = f"refused: {ex}"
    check("A3", res["compensable_after_pivot"].startswith("refused") and res["two_pivots_undeclared"].startswith("refused"), "validate_plan refuses both bad plans", cases=res)
    # A4 and A5
    con, ctx = fresh(); pre = S.table_hash(con); steps = S.make_steps(ctx); r = S.Runner(ctx, steps)
    r.run(stop_before="verify")
    ok = con.execute("SELECT COUNT(*) FROM customers WHERE given_name || ' ' || family_name = full_name").fetchone()[0]
    h1 = S.table_hash(con); steps[2].apply(); h2 = S.table_hash(con)
    check("A4", ok == 10_000 and h1 == h2, "all 10,000 rows equal after backfill; a second backfill changed nothing", rows_equal=ok, hash_unchanged=h1 == h2)
    r.run(stop_before="soak_tombstone")
    r.compensate()
    check("A5", S.table_hash(con) == pre and S.deployed(con) == 1, "compensation to the start returns the table to its pre-migration hash and deploy version 1", pre=pre[:12], after=S.table_hash(con)[:12])


# ------------------------------------------------------------------------------------------------ B
def checks_b():
    con, ctx = fresh(); steps = S.make_steps(ctx, soak2=S.WEEK); r = S.Runner(ctx, steps)
    # registered readers all migrated; make the unregistered one absent for B1 so the soak passes and only the gate speaks
    ctx.registry = [x for x in ctx.registry if x[0] != "regulator-extract"]
    r.run(stop_before="drop_column")
    h = S.table_hash(con)
    try: steps[-1].apply(); out = "applied"; reason = ""
    except S.Refused as e: out = "refused"; reason = str(e)
    check("B1", out == "refused" and "annual-audit" in reason and S.table_hash(con) == h, "gate refuses; names the longest registered reader; zero writes", reason=reason, observed_soak_h=ctx.soak_hours)
    # B2: tombstone soak catches the unregistered reader; rename back restores
    con, ctx = fresh(); pre = S.table_hash(con); steps = S.make_steps(ctx); r = S.Runner(ctx, steps)
    r.run(stop_before="tombstone"); mid = S.table_hash(con)
    try: r.run(); halted = None
    except S.Halt as e: halted = str(e)
    pre_back = ctx.soak_errors[:]
    r.compensate()
    check("B2", halted is not None and any(n == "regulator-extract" for _, n in pre_back) and S.table_hash(con) == pre and not S.old_col(con) is None,
          "tombstone soak failed loudly on the unregistered reader and compensation restored the pre-migration hash",
          halted=halted, first_failure_hour=pre_back[0][0] if pre_back else None, soak1_saw_regulator=any(n == "regulator-extract" for _, n in ctx.log_old_reads))
    soak1_missed = not any(n == "regulator-extract" for _, n in ctx.log_old_reads)
    RESULTS["B2"]["soak1_missed_it"] = soak1_missed
    # B3: direct drop
    con, ctx = fresh(); ctx.soak_hours = ctx.soak1_hours = 24
    for s in ("add_columns",):
        pass
    steps = S.make_steps(ctx); r = S.Runner(ctx, steps); r.run(stop_before="tombstone")
    con.execute("ALTER TABLE customers DROP COLUMN full_name")
    fail = 0
    try: con.execute("SELECT full_name FROM customers LIMIT 1")
    except sqlite3.OperationalError: fail = 1
    has_archive = bool(con.execute("SELECT name FROM sqlite_master WHERE name='_archive'").fetchall())
    check("B3", fail == 1 and "full_name" not in S.cols(con) and not has_archive, "direct drop: the unregistered reader fails, and nothing in the database holds the column's values", archive_present=has_archive)
    # B4: archive and restore
    con, ctx = fresh(); original = [r_[0] for r_ in con.execute("SELECT full_name FROM customers ORDER BY id")]
    steps = S.make_steps(ctx); r = S.Runner(ctx, steps); r.run(stop_before="tombstone")
    S.archive_column(ctx); con.execute("ALTER TABLE customers DROP COLUMN full_name")
    res1 = S.restore_from_archive(ctx); same = [r_[0] for r_ in con.execute("SELECT full_name FROM customers ORDER BY id")] == original
    con, ctx = fresh(); steps = S.make_steps(ctx); r = S.Runner(ctx, steps); r.run(stop_before="tombstone")
    S.archive_column(ctx); con.execute("ALTER TABLE customers DROP COLUMN full_name")
    S.App(con, 4).write(7, "Zoe Zebra")      # a write after the archive
    h = S.table_hash(con)
    try: S.restore_from_archive(ctx); res2 = "restored"
    except S.Refused as e: res2 = f"refused: {e}"
    check("B4", res1 == "restored" and same and res2.startswith("refused") and S.table_hash(con) == h, "restore reproduces the column when nothing was written since; refuses (zero writes) when a row changed", restore_clean="restored" if same else "mismatch", restore_after_write=res2)
    # B5: detection probability
    rows = []; worst = 0.0
    classes = {"continuous": 0.01, "hourly": 1.0, "daily": S.DAY, "weekly": S.WEEK, "monthly": S.MONTH, "quarterly": S.QUARTER, "annual": S.ANNUAL}
    for soak in (24, 72, 168, 720, 2160):
        for n, p in classes.items():
            sim = S.detection_rate(p, soak); form = min(1.0, soak / p); worst = max(worst, abs(sim - form))
            rows.append({"soak_h": soak, "class": n, "period_h": p, "formula": round(form, 4), "simulated": round(sim, 4)})
    check("B5", worst <= 0.05, "simulated detection fraction within 0.05 of min(1, S/P)", worst_abs_diff=round(worst, 4), table=rows)


# ------------------------------------------------------------------------------------------------ C
def checks_c():
    on, off = S.backfill_lag(throttle=True), S.backfill_lag(throttle=False)
    check("C1", on["peak_lag_s"] <= on["bound_s"] + on["batch_replay_s"] + 1e-9, "throttled peak lag is within the Bound plus one batch's replay time", **on)
    check("C2", off["peak_lag_s"] > off["bound_s"], "unthrottled peak lag exceeds the Bound", **off)
    a, b = S.lock_queue(None), S.lock_queue(2.0)
    check("C3", a["queue_peak"] >= 100 * 30 and b["queue_peak"] <= 100 * 2 + 1 and b["ddl"].startswith("aborted"), "without a timeout the queue grows with the blocker; with lock_timeout=2s the DDL aborts and the queue stays at 200", without_timeout=a, with_timeout=b)


# ------------------------------------------------------------------------------------------------ D
def checks_d():
    ok = lost_g = lost_n = 0; strictly = False; picks = {"r1": 0, "r2": 0}; worse = 0; mism = 0
    for seed in range(200):
        g = S.promote(S.Cluster(seed), "governed", bound=60); n = S.promote(S.Cluster(seed), "naive")
        picks[g["picked"]] += 1
        c = S.Cluster(seed); best = max(c.rep.values())
        if c.rep[g["picked"]] == best and g["stated_loss"] == g["actual_loss"]: ok += 1
        else: mism += 1
        lost_g += g["actual_loss"]; lost_n += n["actual_loss"]
        if n["actual_loss"] < g["actual_loss"]: worse += 1
        if n["actual_loss"] > g["actual_loss"]: strictly = True
    check("D1", ok == 200, "governed promotion picked the most advanced replica and stated the loss exactly on every seed", seeds=200, exact=ok, mismatches=mism, picks=picks)
    check("D2", worse == 0 and strictly, "naive never loses fewer acknowledged transactions than governed, and loses more on some seeds",
          total_lost_governed=lost_g, total_lost_naive=lost_n, mean_governed=round(lost_g / 200, 2), mean_naive=round(lost_n / 200, 2), seeds_where_naive_better=worse)
    c = S.Cluster(1, lags={"r1": 60, "r2": 75}); res = S.promote(c, "governed", bound=30)
    check("D3", res["refused"] and res["escalated"] == "tier-three" and res["writes"] == 0 and c.epoch == 1, "refused, escalated, zero writes, epoch unchanged", result=res)
    c = S.Cluster(2); S.promote(c, "governed", bound=60)
    on, off = S.zombie_writes(c, True), S.zombie_writes(c, False)
    check("D4", on == 0 and off >= 1, "epoch fencing rejects every write from the returning old primary; without it all are accepted", accepted_with_fencing=on, accepted_without=off)
    lost = sum(S.promote(S.Cluster(s, mode="sync"), "governed", bound=0)["actual_loss"] for s in range(200))
    strict = S.Cluster(5, mode="sync", strict=True, sync_available=False)
    check("D5", lost == 0 and strict.writes_refused == 1, "synchronous: zero acknowledged transactions lost over 200 seeds; strict with no synchronous standby refuses writes", total_lost=lost, strict_writes_refused=strict.writes_refused)


# ------------------------------------------------------------------------------------------------ E
def checks_e():
    a, b, c = S.whatif_drain([("l1", "s1")]), S.whatif_drain([("l3", "s1")]), S.whatif_drain([("l2", "s1"), ("l2", "s2")])
    check("E1", not a["allowed"] and a["overloaded"] and b["allowed"] and not c["allowed"] and c["partitioned"], "overload refused, light drain allowed, partition refused", overload=a, light=b, partition=c)
    f = S.Fleet(); ok_model = S.whatif_drain([("l3", "s1")])["allowed"]
    res = S.rollout(f)
    check("E2", ok_model and res["halted_in_wave"] == 1 and res["bad"] == ["r5"] and res["changed_after"] == [], "the model passed; the canary probe found loss on r5; wave 1 halted and reverted; no other device was changed", **res)
    f = S.Fleet(); pre = {d: v["cfg"] for d, v in f.dev.items()}
    for d in f.dev: f.apply(d)
    naive = [d for d in f.dev if f.confirm_or_expire(d, False) == "lost"]
    f2 = S.Fleet()
    for d in f2.dev: f2.apply(d)
    outs = {d: f2.confirm_or_expire(d, True) for d in f2.dev}
    lost2 = [d for d, o in outs.items() if o == "lost"]; reverted = sorted(d for d, o in outs.items() if o == "auto-reverted")
    check("E3", len(naive) >= 1 and not lost2 and reverted == sorted(f2.mgmt_cut) and all(f2.dev[d]["cfg"] == "v1" for d in reverted), "naive left devices unreachable; commit-confirmed auto-reverted exactly the devices whose management path the change cut",
          naive_unreachable=naive, confirmed_timer_unreachable=lost2, auto_reverted=reverted)
    # E4
    flap = lambda k, gap: [(i * gap + off, kind) for i in range(k) for off, kind in ((0.0, "w"), (0.5, "a"))]
    first = None
    for k in range(1, 10):
        d = S.damping(flap(k, 1.0))
        if d["suppressed"]: first = (k, d); break
    # steady state safe interval: smallest whole-minute gap such that 50 flaps never reach the threshold
    safe = None
    for gap in range(1, 60):
        if not S.damping(flap(50, float(gap)))["suppressed"]: safe = gap; break
    pen = first[1]["penalty"]; reuse_min = S.minutes_to_reuse(S.damping(flap(first[0], 1.0))["first_suppress"][1] if False else first[1]["penalty"])
    check("E4", first[0] == 2 and safe is not None and abs(safe - 24) <= 1, "suppressed on the 2nd flap at 1-minute spacing; at least one flap per ~24 minutes keeps a prefix unsuppressed (analytic bound 23.8 min)",
          flaps_to_suppress=first[0], penalty_after_that_flap=round(pen, 1), minutes_to_reuse_from_that_penalty=round(reuse_min, 1), min_safe_gap_minutes=safe, analytic_gap=round(15 * 1.5849625007, 2))


# ------------------------------------------------------------------------------------------------ F
def final_state(ctx):
    return S.table_hash(ctx.con), S.deployed(ctx.con)


def full_run_state():
    con, ctx = fresh(); ctx.registry = [x for x in ctx.registry if x[0] != "regulator-extract"]
    ctx.attestations = {"annual-audit"}
    steps = S.make_steps(ctx); r = S.Runner(ctx, steps); r.run(stop_before="drop_column")
    S.archive_column(ctx); ctx.approval = S.pivot_digest(ctx); r.run()
    return con, ctx


def checks_f():
    ref_con, ref_ctx = full_run_state(); ref = final_state(ref_ctx)
    names = [s.name for s in S.make_steps(ref_ctx)]
    pts = [f"{w}:{n}" for n in names for w in ("before", "after")]
    bad = []; multi = []
    for p in pts:
        con, ctx = fresh(); ctx.registry = [x for x in ctx.registry if x[0] != "regulator-extract"]; ctx.attestations = {"annual-audit"}
        ctx.faults = S.Faults([p]); steps = S.make_steps(ctx); r = S.Runner(ctx, steps)
        try:
            for attempt in range(3):
                try:
                    if attempt >= 0 and ctx.archive_hash is None and "drop_column" not in [x[0] for x in con.execute("SELECT step FROM _journal")]:
                        pass
                    r.run(stop_before="drop_column"); break
                except S.Crash: ctx.faults = S.Faults(); steps = S.make_steps(ctx); r = S.Runner(ctx, steps)    # a fresh coordinator
            # pivot: archive, approve, run with a fault if the point is on the drop
            S.archive_column(ctx) if ctx.archive_hash is None else None
            ctx.approval = S.pivot_digest(ctx)
            for attempt in range(3):
                try: r.run(); break
                except S.Crash: ctx.faults = S.Faults(); steps = S.make_steps(ctx); r = S.Runner(ctx, steps)
        except Exception as e:
            bad.append((p, repr(e))); continue
        if final_state(ctx) != ref: bad.append((p, "state differs"))
        c = {n: ctx.effects.count(n) for n in names}
        if any(v > 1 for k, v in c.items() if k != "verify"): multi.append((p, c))   # Amendment 1: verify is read-only, not an effect
    check("F1", not bad and not multi, f"crash at each of {len(pts)} points then resume: final hash equals the uninterrupted run and no effect ran twice", points=len(pts), bad=bad, multiple_effects=multi, reference_hash=ref[0][:12])
    # F2 switch
    con, ctx = fresh(); ctx.registry = [x for x in ctx.registry if x[0] != "regulator-extract"]; ctx.attestations = {"annual-audit"}
    state = {"on": False}; ctx.switch = lambda: state["on"]
    steps = S.make_steps(ctx); r = S.Runner(ctx, steps)
    r.run(stop_before="dual_write"); state["on"] = True
    h = S.table_hash(con); before = len(ctx.effects)
    try: r.run(); halted = False
    except S.Halt: halted = True
    zero = len(ctx.effects) == before and S.table_hash(con) == h
    state["on"] = False
    r.run(stop_before="drop_column"); S.archive_column(ctx); ctx.approval = S.pivot_digest(ctx)
    state["on"] = True
    try: r.run(); pivot_started = True
    except S.Halt: pivot_started = False
    state["on"] = False; r.run()
    check("F2", halted and zero and not pivot_started and "full_name__tomb" not in S.cols(con), "engaged Switch stopped the plan before the next step with zero writes; it also kept the pivot from starting; after release the plan finished", halted=halted, pivot_started_while_engaged=pivot_started)
    # F3 fleet
    def shard(i, reporting):
        c = S.make_db(200, seed=100 + i); x = S.Ctx(c, plan_id=f"shard-{i}")
        x.registry = [e for e in S.READERS if e[0] != "regulator-extract"] + ([("regulator-extract", S.QUARTER, False, True)] if reporting else [])
        x.reader_seed = 2026 + i
        return c, x
    reporting = {2, 5, 9}
    waves = [[2], [0, 1, 3], [4, 5, 6, 7, 8, 9, 10, 11]]       # canary stratified: contains a reporting shard
    dropped = 0; halted_wave = None; started = []; pre = {}
    for wi, w in enumerate(waves, 1):
        fail = False
        for i in w:
            con, x = shard(i, i in reporting); pre[i] = S.table_hash(con); steps = S.make_steps(x); r = S.Runner(x, steps); started.append(i)
            try: r.run(stop_before="drop_column")
            except S.Halt: fail = True; r.compensate()
            if S.old_col(con) is None: dropped += 1
        if fail: halted_wave = wi; break
    naive_dropped = 0; naive_broken = 0
    for i in range(12):
        con, x = shard(i, i in reporting); steps = S.make_steps(x, soak1=S.DAY)
        S.Runner(x, steps).run(stop_before="tombstone")
        con.execute("ALTER TABLE customers DROP COLUMN full_name"); naive_dropped += 1
        if i in reporting:                          # their quarterly reader runs within 2,160 h by construction
            try: con.execute("SELECT full_name FROM customers LIMIT 1")
            except sqlite3.OperationalError: naive_broken += 1
    check("F3", halted_wave == 1 and dropped == 0 and len(started) == 1 and naive_broken >= 3, "waved: canary tombstone soak halted wave 1, one shard touched, zero dropped, compensated; naive fan-out dropped on 12 shards and broke the 3 with the reporting job",
          halted_wave=halted_wave, shards_touched=started, shards_dropped_waved=dropped, naive_shards_dropped=naive_dropped, naive_shards_broken=naive_broken)
    # S1 descriptive: random canary
    import random
    miss = 0
    for seed in range(50):
        pick = random.Random(seed).randrange(12)
        if pick not in reporting: miss += 1
    RESULTS["S1"] = {"passed": None, "detail": "descriptive: a random one-shard canary misses the reporting shards in the first wave", "seeds": 50, "canary_missed_reporting_shard": miss, "of": 50}
    # S2 descriptive: elapsed time
    RESULTS["S2"] = {"passed": None, "detail": "descriptive: elapsed simulated time", "plan_with_both_soaks_h": 24 + 2160, "direct_plan_h": 24,
                     "plan_days": round((24 + 2160) / 24, 1)}
    # S3 descriptive (Amendment 1): the stated loss when the controller only knows a periodic heartbeat of the primary's position
    import random as _r
    under = []
    for seed in range(200):
        c = S.Cluster(seed); gap = _r.Random(f"hb:{seed}").randint(0, 20)
        best = max(c.rep.values()); stated_from_heartbeat = max(0, (c.acked - gap) - best)
        under.append((c.acked - best) - stated_from_heartbeat)
    RESULTS["S3"] = {"passed": None, "detail": "descriptive: heartbeat-based estimate of loss understates the exact loss", "seeds": 200,
                     "mean_understatement_txns": round(sum(under) / 200, 2), "max_understatement_txns": max(under)}
    # S4 descriptive (Amendment 2): the safe flap spacing at other suppress thresholds (RFC 7196 recommendations 6,000 and 12,000)
    flap = lambda k, gap: [(i * gap + off, kind) for i in range(k) for off, kind in ((0.0, "w"), (0.5, "a"))]
    safe = {}
    for thr in (3000, 6000, 12000):
        g = next(x / 2 for x in range(2, 400) if not S.damping(flap(60, x / 2), suppress=float(thr))["suppressed"])
        safe[str(thr)] = {"min_safe_gap_min_half_minute_grid": g, "analytic_min": round(-15 * __import__("math").log2(1 - 2000 / thr), 2)}
    RESULTS["S4"] = {"passed": None, "detail": "descriptive: smallest flap spacing that never suppresses, by suppress threshold", "grid": safe}
    # F4, F5 are filled by the caller (after the Action Record exists)


def action_record():
    con, ctx = full_run_state()
    return ctx.record, ctx


def checks_f45():
    rec, ctx = action_record()
    intents = [x for x in rec if x["line"] == "intent"]; outs = [x for x in rec if x["line"] == "outcome"]
    per = {}
    for x in rec: per.setdefault(x["step"], {"intent": 0, "outcome": 0})[x["line"]] += 1
    ok = all(v["intent"] == 1 and v["outcome"] == 1 for v in per.values())
    pivot = [x for x in intents if not x["compensable"]]
    check("F4", ok and len(pivot) == 1 and pivot[0].get("approval") == ctx.approval and ctx.approval, "each of 9 steps has exactly one intent and one outcome line; the pivot's intent carries the approval digest", steps=len(per), pivot_approval=ctx.approval)
    RECORD.extend(rec)
    m = yaml.safe_load(MATRIX.read_text())
    errs = validate_matrix(m)
    bad = yaml.safe_load(MATRIX.read_text()); bad["actions"]["drop_column"]["tier"] = 4
    bad_errs = validate_matrix(bad)
    check("F5", not errs and bad_errs and all("compensable" in a for a in m["actions"].values()), "the proposed matrix passes; a variant with the pivot at tier four fails", errors_in_matrix=errs, errors_in_variant=bad_errs)


def validate_matrix(m) -> list[str]:
    errs = []
    for name, a in m["actions"].items():
        if "compensable" not in a: errs.append(f"{name}: no compensable field")
        if a.get("compensable") is False:
            if a.get("tier", 0) > 3: errs.append(f"{name}: a pivot is above tier three")
            if "approval_digest" not in a.get("requires", []): errs.append(f"{name}: a pivot without an approval digest")
            if a.get("agent") and a.get("tier") != 3: errs.append(f"{name}: an agent pivot must be tier three")
        if a.get("agent") is False and a.get("tier") == 4: errs.append(f"{name}: tier four without an agent")
    for n in ("widen_own_bound", "release_switch_as_agent", "approve_own_pivot"):
        if n not in m.get("never", []): errs.append(f"never list lacks {n}")
    return errs


def run_all():
    RESULTS.clear(); RECORD.clear(); t = time.time()
    checks_a(); checks_b(); checks_c(); checks_d(); checks_e(); checks_f(); checks_f45()
    declared = [k for k in RESULTS if not k.startswith("S")]
    passed = [k for k in declared if RESULTS[k]["passed"]]
    rep = {"generated": time.strftime("%Y-%m-%d %H:%M IST"), "sqlite": sqlite3.sqlite_version, "seed": S.SEED, "runtime_s": round(time.time() - t, 1),
           "declared": len(declared), "passed": len(passed), "failed": sorted(set(declared) - set(passed)), "results": RESULTS}
    return rep


def main(write=True):
    rep = run_all()
    if write:
        OUT.mkdir(exist_ok=True)
        (OUT / "report.json").write_text(json.dumps(rep, indent=1, default=str))
        (OUT / "action-record-ch28.jsonl").write_text("\n".join(json.dumps(x) for x in RECORD) + "\n")
    for k in sorted(RESULTS, key=lambda z: (z[0], int(z[1:]))):
        v = RESULTS[k]; print(f"{k:3} {'PASS' if v['passed'] else ('FAIL' if v['passed'] is False else 'desc')}  {v['detail']}")
    print(f"\n{rep['passed']} of {rep['declared']} declared checks passed; failed: {rep['failed']}; sqlite {rep['sqlite']}; {rep['runtime_s']} s")
    return rep


if __name__ == "__main__":
    main()
