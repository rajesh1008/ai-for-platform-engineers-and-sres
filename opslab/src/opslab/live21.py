"""Chapter 21 live steps L1 and L2 (declared in 04-code/ch21/DECLARED.md before any lab code). Read-only: nothing the
model says is executed or sent anywhere.
L1: incident I10's record and the classification rules as the lab reads them; the model drafts the initial notification
via submit_notification. L2: the register extract for the investigation agent; the model answers the regulator's
question via submit_answer. Per-item cache in 04-code/ch21/live-cache.jsonl (never uploaded).

Client: provider-agnostic, an OpenAI-compatible chat-completions endpoint with function calling, named by
OPSLAB_LLM_BASE_URL and OPSLAB_LLM_MODEL (OPSLAB_LLM_API_KEY optional), on Raj's instruction of 23:10 IST on
16 November 2026 (a small local open-weights model). Nothing runs unless OPSLAB_LLM_BASE_URL is set. Label each result
with OPSLAB_LLM_LABEL (model, quantisation, runtime)."""
from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime
from pathlib import Path

from . import reg21 as R
from .live20 import QuotaExhausted, chat, endpoint_set

OUT = Path(__file__).resolve().parents[3] / "ch21"
CACHE = OUT / "live-cache.jsonl"
SYS1 = ("You help a payments firm's incident manager draft the initial notification of an ICT-related incident to its "
        "regulator. Use only the facts in the record and the rules given. Decide whether the incident is major, list the "
        "thresholds met, give the initial notification deadline in Europe/Dublin local time as YYYY-MM-DD HH:MM, and write "
        "a short factual summary, with submit_notification. Do not add facts that are not in the record.")
NOTE = {"type": "object", "additionalProperties": False, "required": ["major", "thresholds_met", "deadline_local", "summary"],
        "properties": {"major": {"type": "boolean"}, "thresholds_met": {"type": "array", "items": {"type": "string", "maxLength": 80}},
                       "deadline_local": {"type": "string", "maxLength": 20}, "summary": {"type": "string", "maxLength": 800}}}
SYS2 = ("You answer a supervisor's questions about a payments firm's register of ICT third-party arrangements. Use only "
        "the register extract given, and answer with submit_answer.")
ANS = {"type": "object", "additionalProperties": False, "required": ["providers", "also_subcontractor_elsewhere", "explanation"],
       "properties": {"providers": {"type": "array", "items": {"type": "string", "maxLength": 60}},
                      "also_subcontractor_elsewhere": {"type": "array", "items": {"type": "string", "maxLength": 60}},
                      "explanation": {"type": "string", "maxLength": 600}}}
RULES = ("Rules (as the firm reads them): an incident is major when it affects a critical service (an ICT service supporting "
         "a critical or important function) and either a successful malicious unauthorised access occurred, or at least two of "
         "these thresholds are met: clients affected more than 10% or more than 100,000, or transactions more than 10%; "
         "reputational impact; duration more than 24 hours, or downtime of a service supporting a critical function more than "
         "2 hours; two or more Member States; data losses; costs more than 100,000 euros. The initial notification is due within "
         "4 hours of classification as major and no later than 24 hours after becoming aware. The firm gets no weekend relief "
         "for initial notifications.")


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
    x = next(i for i in R.INCIDENTS if i["id"] == "I10")
    rec = {"id": x["id"], "aware_local": x["aware"] + " Europe/Dublin", "classified_local": x["classified"] + " Europe/Dublin",
           "function": "card authorisation (critical or important)", "clients_affected": x["clients_n"],
           "service_downtime_hours": x["downtime_h"], "apparent_cause": x["cause"]}
    return {"record": rec, "rules": RULES}


def l2_material():
    reg = R.register()
    refs = {r["contract_ref"] for r in reg["services"] if r["agent"] == "investigation"}
    return {"question": "Which third parties does the investigation agent depend on, and does any of them also appear under another provider?",
            "services": [r for r in reg["services"] if r["agent"] == "investigation"],
            "contracts": reg["contracts"], "supply_chain": reg["chain"], "agent_contracts": sorted(refs)}


def numbers_in(s):
    return set(re.findall(r"\d[\d,\.]*", s or ""))


def grade1(d, mat):
    allowed = numbers_in(json.dumps(mat["record"])) | {n.replace(",", "") for n in numbers_in(json.dumps(mat["record"]))}
    nums = {n.rstrip(".,") for n in numbers_in(d.get("summary", ""))}
    invented = sorted(n for n in nums if n not in allowed and n.replace(",", "") not in allowed)
    th = " ".join(d.get("thresholds_met", [])).lower()
    return {"major_ok": d.get("major") is True, "names_downtime": "downtime" in th or "duration" in th,
            "names_clients": "client" in th, "deadline_ok": (d.get("deadline_local") or "").startswith("2026-03-15 05:30"),
            "invented_numbers": invented}


def grade2(d):
    prov = " ".join(d.get("providers", [])).lower()
    also = " ".join(d.get("also_subcontractor_elsewhere", [])).lower()
    return {"names_all": all(k in prov for k in ("model provider a", "model provider b", "observability", "aws")),
            "names_aws_concentration": "aws" in also}


def run(label):
    rows = []
    m1, m2 = l1_material(), l2_material()
    for step, sys_, mat, tool, schema, grade in (
            ("L1", SYS1, m1, "submit_notification", NOTE, lambda d: grade1(d, m1)),
            ("L2", SYS2, m2, "submit_answer", ANS, grade2)):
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
    (OUT / "live-report.json").write_text(json.dumps(out, indent=1, default=str))
    print(json.dumps(out, indent=1, default=str)[:2000])
    return out
