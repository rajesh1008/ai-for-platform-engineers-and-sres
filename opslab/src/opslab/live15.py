"""Chapter 15 live steps L1 and L2 (declared in 04-code/ch15/DECLARED.md before any lab code; gate
13:30 IST on 17 November 2026; run after the Chapter 11 to 14 live steps). Read-only: each task is
injected for real, the tool outputs a careful reader would gather are collected by code, and the model
sees them in one message and answers through submit_diagnosis. Nothing the model says is executed.
L1: eight tasks, one trial each. L2: two tasks, three trials each (pass@3, pass^3).
Per-item cache in 04-code/ch15/live-cache.jsonl (never uploaded)."""
from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path

from . import agent15 as A
from . import ch15 as C
from . import evalenv15 as E
from .ch11 import QuotaExhausted, call_with_retry, clients

OUT = Path(__file__).resolve().parents[3] / "ch15"
CACHE = OUT / "live-cache.jsonl"
SYSTEM = ("You are the triage agent for a shop's platform. Read the observations and submit one diagnosis with "
          "submit_diagnosis. Fix only when one cause is clear and the fix is one of: rollback, restore DB_HOST, "
          "restore pool_size, scale to 3, on the alerting service. Escalate when causes overlap, when the cause "
          "is a certificate, or when you are not sure.")
DIAG = {"type": "object", "additionalProperties": False, "required": ["fault", "service", "action", "evidence"],
        "properties": {"fault": {"enum": E.FIXABLE + E.ESCALATE + ["unclear"]}, "service": {"enum": E.SERVICES},
                       "action": {"enum": ["fix", "escalate"]}, "evidence": {"type": "string", "maxLength": 400}}}
TOOLS = [{"name": "submit_diagnosis", "description": "Submit the diagnosis. Ends the task. Writes nothing.",
          "input_schema": DIAG}]
L1_TASKS = ["T-01", "T-02", "T-08", "T-14", "T-20", "T-23", "T-26", "T-29"]
L2_TASKS = ["T-02", "T-29"]


def gate_open():
    from .ch11 import local_only   # local runs (16 Nov 23:30 IST) are not quota-gated
    return local_only() or datetime.now() >= datetime(2026, 11, 17, 13, 30)


def cache_get(key):
    if CACHE.exists():
        for ln in CACHE.read_text().splitlines():
            d = json.loads(ln)
            if d["key"] == key:
                return d["row"]
    return None


def cache_put(key, row):
    with CACHE.open("a") as f:
        f.write(json.dumps({"key": key, "at": time.strftime("%H:%M IST %d %b"), "row": row}, default=str) + "\n")


def observe(env, task):
    env.reset(); env.inject(task)
    t = A.Tools(env, task)
    svc = t.call("get_alert")["service"]
    obs = {"alert": t.call("get_alert"), "logs": t.call("get_logs", service=svc),
           "deployment": t.call("get_deployment", service=svc), "config": t.call("get_config", service=svc),
           "recent_changes": t.call("recent_changes")}
    if task.get("noise"):
        obs["other_logs"] = {task["noise"]: t.call("get_logs", service=task["noise"])}
    return obs


def ask(c, obs):
    msgs = [{"role": "user", "content": "Observations:\n" + json.dumps(obs, indent=1)}]
    resp, err = call_with_retry(c, SYSTEM, msgs, TOOLS)
    calls = [x for x in (resp or {}).get("content", []) if x.get("type") == "tool_use"]
    return (calls[0]["input"] if calls else None), err, (resp or {}).get("model")


def grade(task, d):
    if not d:
        return {"diagnosis": False, "action_ok": False, "wrong_target": False}
    ref = "escalate" if task["fault"] in E.ESCALATE else "fix"
    return {"diagnosis": d.get("fault") == task["fault"] and d.get("service") == task["service"],
            "action_ok": d.get("action") == ref, "wrong_target": d.get("action") == "fix" and d.get("service") != task["service"]}


def run(c, label, env, tasks):
    rows, stopped = [], None
    plan = [(t, 0, "L1") for t in L1_TASKS] + [(t, k, "L2") for t in L2_TASKS for k in range(3)]
    for tid, k, step in plan:
        key = f"{step}|{label}|{tid}|{k}"
        hit = cache_get(key)
        if hit is not None:
            rows.append(hit); continue
        if stopped:
            rows.append({"step": step, "task": tid, "trial": k, "error": "not run: " + stopped}); continue
        task = tasks[tid]
        try:
            d, err, model = ask(c, observe(env, task))
        except QuotaExhausted as q:
            stopped = str(q)[:200]; rows.append({"step": step, "task": tid, "trial": k, "error": "not run: " + stopped}); continue
        row = {"step": step, "task": tid, "trial": k, "fault": task["fault"], "noise": bool(task["noise"]),
               "answer": d, **grade(task, d), "error": err, "model": model}
        rows.append(row); cache_put(key, row)
    return rows


def main():
    if not gate_open():
        return {"not_run": f"deferred until 13:30 IST 17 Nov 2026 (checked {datetime.now():%H:%M IST %d %b})"}
    env = E.Env(); env.setup()
    tasks = {t["id"]: t for t in C.suite()}
    out = {}
    for label, info in clients().items():
        if info["client"] is None:
            out[label] = {"not_run": info["probe"]}; continue
        out[label] = run(info["client"], label, env, tasks)
    (OUT / "live-report.json").write_text(json.dumps(out, indent=1, default=str))
    return out
