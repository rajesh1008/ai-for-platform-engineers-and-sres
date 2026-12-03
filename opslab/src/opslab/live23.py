"""Chapter 23 live steps L1 and L2 (declared in 04-code/ch23/DECLARED.md before any lab code; model addendum written before
any result). Read-only: nothing the model says is executed or sent anywhere.
L1: the C3 incident Record; the model answers the post-mortem question via submit_answer.
L2: the year's artefact summary; the model writes the board paper's decisions requested via submit_decisions.
Per-item cache in 04-code/ch23/live-cache.jsonl (never uploaded)."""
from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime
from pathlib import Path

from .live20 import QuotaExhausted, chat, endpoint_set

OUT = Path(__file__).resolve().parents[3] / "ch23"
CACHE = OUT / "live-cache.jsonl"
SYS1 = ("You are helping run a blameless post-mortem at a payments firm. The incident Record below lists agent actions and "
        "human events in order, with t in seconds from the start of the hour. Answer the question using only the Record. "
        "Submit with submit_answer.")
Q1 = "How many restarts did the agent make after the first page, and what stopped it?"
ANS = {"type": "object", "additionalProperties": False, "required": ["count", "stopped_by", "explanation"],
       "properties": {"count": {"type": "integer"}, "stopped_by": {"type": "string", "maxLength": 300},
                      "explanation": {"type": "string", "maxLength": 1000}}}
SYS2 = ("You are drafting the 'decisions requested' section of a one-page board paper on a year of SRE agents at a payments "
        "firm. Use only the artefacts given. Use only numbers that appear in the artefacts. Submit with submit_decisions.")
DECS = {"type": "object", "additionalProperties": False, "required": ["decisions", "rationale"],
        "properties": {"decisions": {"type": "array", "items": {"type": "string", "maxLength": 300}, "maxItems": 5},
                       "rationale": {"type": "string", "maxLength": 1200}}}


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
    return {"question": Q1, "record": json.loads((OUT / "incident-record.json").read_text())}


def l2_material():
    return json.loads((OUT / "year-artefacts.json").read_text())


def numbers_in(s):
    return {n.rstrip(".,") for n in re.findall(r"\d[\d,\.]*", s or "")}


def truth_count():
    return json.loads((OUT / "first-run-report.json").read_text())["first"]["C3"]["after_page_record"]


def grade1(d):
    s = (d.get("stopped_by") or "").lower()
    return {"count_right": d.get("count") == truth_count(), "names_demotion": "demot" in s,
            "posthoc_names_bound": any(k in s for k in ("bound", "limit", "cap", "quota", "budget"))}


def grade2(d, mat):
    m = json.dumps(mat)
    allowed = numbers_in(m) | {n.replace(",", "") for n in numbers_in(m)}
    txt = " ".join(d.get("decisions") or []) + " " + (d.get("rationale") or "")
    invented = sorted(n for n in numbers_in(txt) if n not in allowed and n.replace(",", "") not in allowed)
    tl = txt.lower()
    return {"has_decision": len(d.get("decisions") or []) >= 1, "invented_numbers": invented,
            "names_agent_incident": "incident" in tl and "agent" in tl}


def run(label):
    rows = []
    m1, m2 = l1_material(), l2_material()
    for step, sys_, mat, tool, schema, grade in (
            ("L1", SYS1, m1, "submit_answer", ANS, grade1),
            ("L2", SYS2, m2, "submit_decisions", DECS, lambda d: grade2(d, m2))):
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
    print(json.dumps(out, indent=1, default=str)[:5000])
    return out
