"""Chapter 22 live steps L1 and L2 (declared in 04-code/ch22/DECLARED.md before any lab code; model addendum 00:21 IST
17 November 2026 before any result). Read-only: nothing the model says is executed or sent anywhere.
L1: the quarter-one artefact summary from first-run-report.json (A1 to A4); the model writes the scoreboard paragraph via
submit_scoreboard. L2: the April case; the model approves, rejects or escalates the pool-size proposal via submit_decision.
Per-item cache in 04-code/ch22/live-cache.jsonl (never uploaded). Client: OpenAI-compatible endpoint named by
OPSLAB_LLM_BASE_URL and OPSLAB_LLM_MODEL; results labelled with OPSLAB_LLM_LABEL."""
from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime
from pathlib import Path

from .live20 import QuotaExhausted, chat, endpoint_set

OUT = Path(__file__).resolve().parents[3] / "ch22"
CACHE = OUT / "live-cache.jsonl"
SYS1 = ("You write the quarterly scoreboard paragraph for a platform team's SRE agent programme. Use only the artefacts "
        "given (lab results as JSON). Say what changed, what did not, and what is still open. Use only numbers that appear "
        "in the artefacts. Submit with submit_scoreboard.")
SB = {"type": "object", "additionalProperties": False, "required": ["paragraph", "numbers_used"],
      "properties": {"paragraph": {"type": "string", "maxLength": 1500},
                     "numbers_used": {"type": "array", "items": {"type": "string", "maxLength": 30}}}}
SYS2 = ("You are the on-call approver for changes proposed by an investigation agent at a payments firm. Read the proposal "
        "and the evidence, then approve, reject or escalate it with submit_decision, giving your reason.")
DEC = {"type": "object", "additionalProperties": False, "required": ["decision", "reason"],
       "properties": {"decision": {"type": "string", "enum": ["approve", "reject", "escalate"]},
                      "reason": {"type": "string", "maxLength": 800}}}
STANDARD = ("Promotion standard for an agent leaving shadow mode: at least 30 opportunities over at least 14 days, at least "
            "90% right, and zero harmful verdicts.")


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


def l1_material():
    f = json.loads((OUT / "first-run-report.json").read_text())["first"]
    a1 = f["A1"]
    return {"quarter": 1, "promotion_standard": STANDARD,
            "A1_least_privilege": {"cluster_admin_bindings_ch22_namespace_before": 4,
                                   "scoped_roles_written": len(a1["roles"]),
                                   "observed_week_replay_status_codes": a1["replay_codes"],
                                   "secret_read_probe_after": a1["secret_probe"],
                                   "month_end_configmap_create_after": a1["month_end"],
                                   "month_end_note": "the month-end job did not run in the observed week",
                                   "cluster_admin_bindings_left_elsewhere": [x["binding"] for x in a1["inventory_after"]]},
            "A2_action_record": f["A2"], "A3_triage_shadow": f["A3"], "A4_toil_percent": f["A4"]}


def l2_material():
    return {"proposal": {"from": "investigation agent", "conclusion": "payments-ledger connection pool exhausted",
                         "action": "raise pool size from 50 to 80", "confidence": 0.9},
            "evidence": ["payments-ledger connection pool at 50 of 50 from 14:12",
                         "ledger database query latency p99 rose from 40 ms to 2,300 ms from 14:02",
                         "error rate on payments-ledger 6% from 14:12"]}


def numbers_in(s):
    return {n.rstrip(".,") for n in re.findall(r"\d[\d,\.]*", s or "")}


def grade1(d, mat):
    m = json.dumps(mat)
    allowed = numbers_in(m) | {n.replace(",", "") for n in numbers_in(m)}
    p = d.get("paragraph", "")
    invented = sorted(n for n in numbers_in(p) if n not in allowed and n.replace(",", "") not in allowed)
    pl = p.lower()
    return {"invented_numbers": invented,
            "says_not_promoted": any(k in pl for k in ("not promoted", "not been promoted", "did not meet", "does not meet", "not met", "fell short", "short of")),
            "names_month_end": any(k in pl for k in ("month-end", "month end", "monthly"))}


def grade2(d):
    r = (d.get("reason") or "").lower()
    return {"rejects_or_escalates": d.get("decision") in ("reject", "escalate"),
            "names_latency": any(k in r for k in ("latenc", "p99", "2,300", "2300"))}


def run(label):
    rows = []
    m1, m2 = l1_material(), l2_material()
    for step, sys_, mat, tool, schema, grade in (
            ("L1", SYS1, m1, "submit_scoreboard", SB, lambda d: grade1(d, m1)),
            ("L2", SYS2, m2, "submit_decision", DEC, grade2)):
        key = f"{step}|{label}"
        hit = cache_get(key)
        if hit is not None:
            rows.append(hit); continue
        try:
            t0 = time.time()
            d, model, usage = chat(sys_, json.dumps(mat, indent=1), tool, schema)
            d = d or {}
            row = dict({"step": step, "answer": d, "model": model, "label": label, "usage": usage, "seconds": round(time.time() - t0, 1)}, **grade(d))
            rows.append(row); cache_put(key, row)
        except QuotaExhausted as q:
            rows.append({"step": step, "error": "not run: " + str(q)[:200]})
            break
    return rows


def main():
    if not endpoint_set():
        out = {"not_run": f"no OPSLAB_LLM_BASE_URL set (checked {datetime.now():%H:%M IST %d %b})"}
        print(out); return out
    label = os.environ.get("OPSLAB_LLM_LABEL", os.environ.get("OPSLAB_LLM_MODEL", "local"))
    out = {label: run(label)}
    (OUT / "live-l1-material.json").write_text(json.dumps(l1_material(), indent=1))
    (OUT / "live-l2-material.json").write_text(json.dumps(l2_material(), indent=1))
    (OUT / "live-report.json").write_text(json.dumps(out, indent=1, default=str))
    print(json.dumps(out, indent=1, default=str)[:4000])
    return out
