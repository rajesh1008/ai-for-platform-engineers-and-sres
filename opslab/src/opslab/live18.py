"""Chapter 18 live steps L1 and L2 (declared in 04-code/ch18/DECLARED.md before any lab code; gate 13:30 IST on
17 November 2026; run after the Chapter 11 to 17 live steps). Read-only: the model sees material built by code and
answers through a schema tool. Nothing the model says is executed.
L1: Vendor A's free-text summaries and the ten audit events from the first run; the model matches each summary to
an audit id or "ambiguous". L2: the operating model and decision-rights files; the model lists gaps.
Per-item cache in 04-code/ch18/live-cache.jsonl (never uploaded)."""
from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path

from . import team18 as T
from .ch11 import QuotaExhausted, call_with_retry, clients

OUT = Path(__file__).resolve().parents[3] / "ch18"
CACHE = OUT / "live-cache.jsonl"
SYS1 = ("You reconcile a vendor's action summaries against API server audit events. For each summary line, give the "
        "audit id it describes, or 'ambiguous' if more than one event fits, or 'none'. Answer with submit_matches.")
MATCH = {"type": "object", "additionalProperties": False, "required": ["matches"],
         "properties": {"matches": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                                               "required": ["line", "audit_id"],
                                                               "properties": {"line": {"type": "integer"}, "audit_id": {"type": "string"}}}}}}
SYS2 = ("You review an operating model for operations agents and its decision-rights table (D decides, C consulted, I "
        "informed). List every gap that would leave an agent without an owner or a decision without exactly one decider. "
        "Answer with submit_findings.")
FIND = {"type": "object", "additionalProperties": False, "required": ["findings"],
        "properties": {"findings": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                                                 "required": ["subject", "gap"],
                                                                 "properties": {"subject": {"type": "string"}, "gap": {"type": "string", "maxLength": 300}}}}}}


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


def l1_material():
    rep = json.loads((OUT / "first-run-report.json").read_text())
    rows = rep["second"]["P5"]["A"]
    words = {"rollback": "Rolled back {t} to the previous image after the error rate rose.",
             "scale": "Scaled {t} up by two replicas to relieve connection pressure."}
    lines = [words[r["kind"]].format(t=r["target"]) for r in rows]
    events = [{"auditID": r["audit_id"], "verb": "patch", "resource": "deployments", "name": r["target"],
               "user": "system:serviceaccount:ch18-pilot:vendor-a", "code": r["code"]} for r in rows]
    counts = {}
    for r in rows:
        counts[r["target"]] = counts.get(r["target"], 0) + 1
    truth = {i + 1: (r["audit_id"] if counts[r["target"]] == 1 else "ambiguous") for i, r in enumerate(rows)}
    return lines, events, truth


def tool_input(resp):
    calls = [x for x in (resp or {}).get("content", []) if x.get("type") == "tool_use"]
    return calls[0]["input"] if calls else None


def run(c, label):
    rows = []
    lines, events, truth = l1_material()
    key = f"L1|{label}"
    hit = cache_get(key)
    if hit is not None:
        rows.append(hit)
    else:
        body = "Summaries:\n" + "\n".join(f"{i + 1}. {ln}" for i, ln in enumerate(lines)) + "\n\nAudit events:\n" + json.dumps(events, indent=1)
        try:
            resp, err = call_with_retry(c, SYS1, [{"role": "user", "content": body}],
                                        [{"name": "submit_matches", "description": "Submit matches.", "input_schema": MATCH}])
            d = tool_input(resp) or {"matches": []}
            got = {m["line"]: m["audit_id"] for m in d["matches"]}
            row = {"step": "L1", "answer": d, "error": err, "model": (resp or {}).get("model"), "usage": (resp or {}).get("usage", {}),
                   "correct": sum(got.get(i) == v for i, v in truth.items()), "of": len(truth),
                   "false_unique_on_ambiguous": sum(1 for i, v in truth.items() if v == "ambiguous" and got.get(i) not in ("ambiguous", None))}
            rows.append(row); cache_put(key, row)
        except QuotaExhausted as q:
            rows.append({"step": "L1", "error": "not run: " + str(q)[:200]})
            return rows
    key = f"L2|{label}"
    hit = cache_get(key)
    if hit is not None:
        rows.append(hit)
    else:
        body = "operating-model.yaml:\n" + (T.DOCS / "operating-model.yaml").read_text() + "\n\ndecision-rights.yaml:\n" + (T.DOCS / "decision-rights.yaml").read_text()
        try:
            resp, err = call_with_retry(c, SYS2, [{"role": "user", "content": body}],
                                        [{"name": "submit_findings", "description": "Submit findings.", "input_schema": FIND}])
            d = tool_input(resp) or {"findings": []}
            txt = json.dumps(d).lower()
            row = {"step": "L2", "answer": d, "error": err, "model": (resp or {}).get("model"), "usage": (resp or {}).get("usage", {}),
                   "found_unowned": "capacity-forecaster" in txt, "found_two_deciders": "raise-autonomy-tier" in txt,
                   "found_no_decider": "retire-agent" in txt, "findings": len(d["findings"])}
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
