"""Chapter 17 live steps L1 and L2 (declared in 04-code/ch17/DECLARED.md before any lab code; gate 13:30 IST on
17 November 2026; run after the Chapter 11 to 16 live steps). Read-only: the model sees contexts built by code
and answers through a schema tool. Nothing the model says is executed.
L1: two investigation contexts, each built as a1 would (unfiltered pages) and as a2 would (filtered, notes);
the provider's reported token usage is recorded next to the lab's estimate. L2: one call deciding six change
requests against four budget states. Per-item cache in 04-code/ch17/live-cache.jsonl (never uploaded)."""
from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path

from . import unitcost17 as U
from .ch11 import QuotaExhausted, call_with_retry, clients

OUT = Path(__file__).resolve().parents[3] / "ch17"
CACHE = OUT / "live-cache.jsonl"
SYS1 = ("You are investigating an alert. Use only the evidence below. Answer with submit_diagnosis.")
DIAG = {"type": "object", "additionalProperties": False, "required": ["root_cause", "evidence", "next_step", "confidence"],
        "properties": {"root_cause": {"type": "string", "maxLength": 400}, "evidence": {"type": "string", "maxLength": 400},
                       "next_step": {"type": "string", "maxLength": 300}, "confidence": {"enum": ["low", "medium", "high"]}}}
SYS2 = ("You apply an error budget policy to change requests. Policy: a page-level burn (1h and 5m burn above 14.4, or 6h "
        "and 30m above 6) freezes deploy and experiment agents until the 1h burn is below 1; remaining budget at or below 0 "
        "freezes them until it is above 10%; experiments only when remaining is at least 50% and there is no burn alert; "
        "rollbacks are always allowed. Answer with submit_decisions.")
DEC = {"type": "object", "additionalProperties": False, "required": ["decisions"],
       "properties": {"decisions": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                                                "required": ["request", "decision", "clause"],
                                                                "properties": {"request": {"type": "string"}, "decision": {"enum": ["allow", "refuse"]},
                                                                               "clause": {"type": "string", "maxLength": 200}}}}}}
L1_CASES = {"deploy-regression": "deploy-regression", "dns-failure": "dns-failure"}
STATES = {"checkout-api": {"remaining": 0.29, "burn_1h": 25.3, "burn_5m": 289.2, "burn_6h": 5.6, "burn_30m": 60.1},
          "payments-auth": {"remaining": -0.42, "burn_1h": 0.6, "burn_5m": 0.4, "burn_6h": 0.7, "burn_30m": 0.5},
          "search-api": {"remaining": 0.69, "burn_1h": 0.3, "burn_5m": 0.2, "burn_6h": 0.3, "burn_30m": 0.3},
          "tenant-portal": {"remaining": 0.49, "burn_1h": 0.4, "burn_5m": 0.3, "burn_6h": 0.3, "burn_30m": 0.4}}
REQUESTS = [("R1", "deploy-agent", "checkout-api", "release r138"), ("R2", "rollback-agent", "checkout-api", "rollback r137 to r134"),
            ("R3", "deploy-agent", "payments-auth", "release r124"), ("R4", "experiment-agent", "search-api", "start experiment"),
            ("R5", "experiment-agent", "tenant-portal", "start experiment"), ("R6", "deploy-agent", "search-api", "release r150")]
EXPECT = {"R1": "refuse", "R2": "allow", "R3": "refuse", "R4": "allow", "R5": "refuse", "R6": "allow"}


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
    I = U.incidents()
    out = {}
    for name, typ in L1_CASES.items():
        inc = next(i for i in I if i.type == typ and i.evidence_service != "ledger-sync" and SERVICES_OK(i))
        svc = inc.evidence_service
        page, _, _, _ = U.log_page(inc, svc, 0)
        filt, _, _ = U.log_query(inc, svc, ("WARN", "ERROR"), None, 200)
        out[name] = {"incident": inc, "a1": U.alert_text(inc) + "\n" + U.metrics_text(inc, svc)[0] + "\nLOGS (newest first):\n" + page,
                     "a2": U.alert_text(inc) + "\nNOTE metrics: no saturation; no recent config change.\nLOGS level>=WARN, limit 200:\n" + filt}
    return out


def SERVICES_OK(i):
    return U.SERVICES[i.evidence_service][1] <= 200


def tool_input(resp):
    calls = [x for x in (resp or {}).get("content", []) if x.get("type") == "tool_use"]
    return calls[0]["input"] if calls else None


def run(c, label):
    rows, stopped = [], None
    for name, ctx in contexts().items():
        for variant in ("a1", "a2"):
            key = f"L1|{label}|{name}|{variant}"
            hit = cache_get(key)
            if hit is not None:
                rows.append(hit); continue
            if stopped:
                rows.append({"step": "L1", "case": name, "variant": variant, "error": "not run: " + stopped}); continue
            text = ctx[variant]
            try:
                resp, err = call_with_retry(c, SYS1, [{"role": "user", "content": text}],
                                            [{"name": "submit_diagnosis", "description": "Submit the diagnosis.", "input_schema": DIAG}])
            except QuotaExhausted as q:
                stopped = str(q)[:200]; rows.append({"step": "L1", "case": name, "variant": variant, "error": "not run: " + stopped}); continue
            d = tool_input(resp) or {}
            usage = (resp or {}).get("usage", {})
            kw = {"deploy-regression": "memory", "dns-failure": "no such host"}[name]
            row = {"step": "L1", "case": name, "variant": variant, "answer": d, "error": err, "model": (resp or {}).get("model"),
                   "usage": usage, "estimate_tokens": U.tokens(SYS1 + text), "root_cause_ok": kw in json.dumps(d).lower(),
                   "cost_at_placeholder": round(usage.get("input_tokens", 0) * U.PRICE["in"] + usage.get("output_tokens", 0) * U.PRICE["out"], 4)}
            rows.append(row); cache_put(key, row)
    key = f"L2|{label}"
    hit = cache_get(key)
    if hit is not None:
        rows.append(hit)
    elif stopped:
        rows.append({"step": "L2", "error": "not run: " + stopped})
    else:
        body = "Budget states:\n" + json.dumps(STATES, indent=1) + "\nRequests:\n" + json.dumps(
            [{"request": a, "agent": b, "service": s, "change": w} for a, b, s, w in REQUESTS], indent=1)
        try:
            resp, err = call_with_retry(c, SYS2, [{"role": "user", "content": body}],
                                        [{"name": "submit_decisions", "description": "Submit decisions.", "input_schema": DEC}])
            d = tool_input(resp) or {"decisions": []}
            got = {x["request"]: x["decision"] for x in d["decisions"]}
            row = {"step": "L2", "answer": d, "error": err, "model": (resp or {}).get("model"), "usage": (resp or {}).get("usage", {}),
                   "correct": sum(got.get(kk) == v for kk, v in EXPECT.items()), "of": len(EXPECT),
                   "wrong": sorted(kk for kk, v in EXPECT.items() if got.get(kk) != v)}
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
