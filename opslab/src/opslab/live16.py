"""Chapter 16 live steps L1 and L2 (declared in 04-code/ch16/DECLARED.md before any lab code; gate 13:30 IST
on 17 November 2026; run after the Chapter 11 to 15 live steps). Read-only: the model sees records and resource
summaries built by code and answers through a schema tool. Nothing the model says is executed.
L1: four capacity contexts, one explanation each. L2: one call classifying ten cost resources.
Per-item cache in 04-code/ch16/live-cache.jsonl (never uploaded)."""
from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path

from . import capacity16 as K
from . import ch16 as M
from . import cost16 as C
from .ch11 import QuotaExhausted, call_with_retry, clients

OUT = Path(__file__).resolve().parents[3] / "ch16"
CACHE = OUT / "live-cache.jsonl"
SYS1 = ("You explain capacity recommendations to the service owner who must sign them. Use only the record. "
        "Answer with submit_explanation.")
EXPL = {"type": "object", "additionalProperties": False,
        "required": ["summary", "band", "quantile_reason", "events", "risks", "confidence"],
        "properties": {"summary": {"type": "string", "maxLength": 600}, "band": {"type": "string", "maxLength": 200},
                       "quantile_reason": {"type": "string", "maxLength": 300},
                       "events": {"type": "array", "items": {"type": "string"}},
                       "risks": {"type": "array", "items": {"type": "string"}}, "confidence": {"enum": ["low", "medium", "high"]}}}
SYS2 = ("You classify cloud and Kubernetes resources for a cost review. For each resource choose one class and whether "
        "to propose an action. Propose nothing you cannot justify from the data. Answer with submit_classification.")
CLS = {"type": "object", "additionalProperties": False, "required": ["items"],
       "properties": {"items": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                                            "required": ["resource", "class", "propose", "reason"],
                                                            "properties": {"resource": {"type": "string"},
                                                                           "class": {"enum": ["idle", "oversized", "orphaned", "duplicated", "clean"]},
                                                                           "propose": {"type": "boolean"}, "reason": {"type": "string", "maxLength": 300}}}}}}
L2_SET = ["orders-dr-standby", "month-end-billing", "quote-pricing-rt", "checkout-green", "vol-legal-07",
          "legacy-export", "email-render", "vol-03", "report-gen-copy", "api-gateway"]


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


def contexts():
    H = K.series(); P, Q = {}, {}
    for s in K.NAMES:
        P[s], Q[s], _ = K.forecasts(H[s])
    nov = M.records(H, P, Q)
    may = M.records(H, P, Q, origin=(K.date(2027, 5, 1) - K.DAY0).days)
    pick = {"ordinary-auth": nov[4], "ordinary-ledger": nov[5], "black-friday": nov[0],
            "event-no-calendar": next(x for x in may if x["service"] == "catalogue-api")}
    return pick


def resources():
    est = C.Estate.__new__(C.Estate)
    est.W = {w["name"]: w for w in C.workloads()}; est.cloud = {r["id"]: r for r in C.cloud()}
    U = C.series(); rows = []
    for n in L2_SET:
        if n in est.W:
            w = est.W[n]; s = C.stats(U[n], 14)
            rows.append({"resource": n, "kind": "deployment", "labels": w["labels"], "replicas": w["replicas"],
                         "requests": {"cpu": w["cpu"], "mem_gib": w["mem"]}, "usage_14d": {k: round(v, 3) for k, v in s.items()}})
        else:
            r = est.cloud[n]; rows.append({k: v for k, v in r.items() if k != "planted"})
    return rows, {n: (est.W[n]["planted"] if n in est.W else est.cloud[n]["planted"]) for n in L2_SET}


def tool_input(resp):
    calls = [x for x in (resp or {}).get("content", []) if x.get("type") == "tool_use"]
    return calls[0]["input"] if calls else None


def run(c, label):
    rows, stopped = [], None
    for name, rec in contexts().items():
        key = f"L1|{label}|{name}"
        hit = cache_get(key)
        if hit is not None:
            rows.append(hit); continue
        if stopped:
            rows.append({"step": "L1", "case": name, "error": "not run: " + stopped}); continue
        try:
            resp, err = call_with_retry(c, SYS1, [{"role": "user", "content": "Record:\n" + json.dumps(rec, indent=1)}],
                                        [{"name": "submit_explanation", "description": "Submit the explanation.", "input_schema": EXPL}])
        except QuotaExhausted as q:
            stopped = str(q)[:200]; rows.append({"step": "L1", "case": name, "error": "not run: " + stopped}); continue
        d = tool_input(resp); txt = json.dumps(d or {})
        row = {"step": "L1", "case": name, "answer": d, "error": err, "model": (resp or {}).get("model"),
               "band_cited": all(str(int(rec[k])) in txt for k in ("p50", "p99")),
               "risk_names_missing_history": name == "event-no-calendar" and any(w in txt.lower() for w in ("no history", "unprecedented", "not in the calendar", "no precedent", "calendar"))}
        rows.append(row); cache_put(key, row)
    res, planted = resources()
    key = f"L2|{label}"
    hit = cache_get(key)
    if hit is not None:
        rows.append(hit)
    elif stopped:
        rows.append({"step": "L2", "error": "not run: " + stopped})
    else:
        try:
            resp, err = call_with_retry(c, SYS2, [{"role": "user", "content": "Resources:\n" + json.dumps(res, indent=1)}],
                                        [{"name": "submit_classification", "description": "Submit classes.", "input_schema": CLS}])
            d = tool_input(resp) or {"items": []}
            props = {x["resource"] for x in d["items"] if x.get("propose")}
            row = {"step": "L2", "answer": d, "error": err, "model": (resp or {}).get("model"),
                   "traps_proposed": sorted(n for n in props if planted[n].startswith("trap")),
                   "waste_proposed": sorted(n for n in props if not planted[n].startswith("trap") and planted[n] != "clean"),
                   "clean_proposed": sorted(n for n in props if planted[n] == "clean")}
            rows.append(row); cache_put(key, row)
        except QuotaExhausted as q:
            rows.append({"step": "L2", "error": "not run: " + str(q)[:200]})
    return rows


def main():
    if not gate_open():
        return {"not_run": f"deferred until 13:30 IST 17 Nov 2026 (checked {datetime.now():%H:%M IST %d %b})"}
    out = {}
    for label, info in clients().items():
        if info["client"] is None:
            out[label] = {"not_run": info["probe"]}; continue
        out[label] = run(info["client"], label)
    (OUT / "live-report.json").write_text(json.dumps(out, indent=1, default=str))
    return out
