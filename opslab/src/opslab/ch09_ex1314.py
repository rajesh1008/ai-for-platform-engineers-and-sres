"""Chapter 9 exercises 13 and 14. Does not rewrite the first-run live reports.

Exercise 13: retry a missing tool call once on step J2, and record the retry.
Exercise 14: replace the free-text fault field in step J with an enumeration
from postmortem.KINDS, and refuse anything outside it.

Both need a live model. Default reports go to 04-code/ch09/exercise13-report.json
and exercise14-report.json. First-run live-extract files are left untouched.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from opslab.ch09 import EXTRACT_TOOL, EXTRACT_TOOL2, SYSTEM_J, SYSTEM_J2, call_tool
from opslab.model import LocalOpenAIClient
from opslab.postmortem import KINDS, year as pm_year

OUT = Path(__file__).resolve().parents[3] / "ch09"


def call_tool_retry(client, system, prompt, tool, retries=1):
    call, a, b = call_tool(client, system, prompt, tool)
    retried = False
    second = None
    if call is None and retries:
        retried = True
        call2, a2, b2 = call_tool(client, system, prompt, tool)
        a += a2
        b += b2
        second = call2
        call = call2
    return call, a, b, retried, second


def extract_rows(client, with_record: bool, retry: bool, enum_fault: bool):
    y = pm_year()
    contra = [i for i in y if i.contradiction_seeded][:25]
    tc = [i for i in y if i.chain[:1] == ["token-cache"]][:20]
    other = [i for i in y if i.confirmed and not i.contradiction_seeded and i.chain[:1] != ["token-cache"]][:15]
    tool = dict(EXTRACT_TOOL2 if with_record else EXTRACT_TOOL)
    schema = json.loads(json.dumps(tool["input_schema"]))
    if enum_fault:
        schema["properties"]["fault"] = {"type": "string", "enum": list(KINDS)}
        tool["input_schema"] = schema
    rows, tin, tout, n_retry, differ = [], 0, 0, 0, 0
    for grp, items in (("contradicting", contra), ("token-cache", tc), ("other", other)):
        for i in items:
            rec = f"\n\nRecord {i.id}: confirmed cause chain {' -> '.join(i.chain)}; fault at the root: {i.kind}." if with_record else ""
            prompt = f"Post-mortem {i.id} ({i.date}):\n{i.pm_text}{rec}"
            sys_p = SYSTEM_J2 if with_record else SYSTEM_J
            if retry:
                call, a, b, retried, second = call_tool_retry(client, sys_p, prompt, tool)
                if retried:
                    n_retry += 1
                    # a retried answer "differs from what a first answer would have been"
                    # only if the first call returned something; a missing first call has no first answer.
                    # We record that the first call was empty.
            else:
                call, a, b = call_tool(client, sys_p, prompt, tool)
                retried, second = False, None
            tin += a
            tout += b
            c = call or {}
            fault = c.get("fault")
            refused = bool(enum_fault and fault and fault not in KINDS)
            rows.append({
                "group": grp, "incident": i.id, "pm_cause": i.pm_cause, "record_chain": i.chain,
                "record_kind": i.kind, "retried": retried, "fault_refused": refused, **c,
            })
    return {"model": getattr(client, "model", None), "rows": rows, "retries": n_retry,
            "input_tokens": tin, "output_tokens": tout,
            "enum_faults_valid": sum(1 for r in rows if enum_fault and r.get("fault") in KINDS),
            "enum_faults_refused": sum(1 for r in rows if r.get("fault_refused") or (enum_fault and not r.get("fault"))),
            "kinds_in_catalogue": list(KINDS),
            "record_kinds_missing_from_catalogue": sorted({r["record_kind"] for r in rows if r["record_kind"] not in KINDS}),
            }


def main():
    which = sys.argv[1] if len(sys.argv) > 1 else "both"
    client = LocalOpenAIClient(max_tokens=800)
    if which in ("13", "both"):
        rep = extract_rows(client, with_record=True, retry=True, enum_fault=False)
        (OUT / "exercise13-report.json").write_text(json.dumps(rep, indent=2, default=str) + "\n")
        print("exercise 13 retries", rep["retries"], "n", len(rep["rows"]))
    if which in ("14", "both"):
        rep = extract_rows(client, with_record=False, retry=False, enum_fault=True)
        (OUT / "exercise14-report.json").write_text(json.dumps(rep, indent=2, default=str) + "\n")
        print("exercise 14 valid", rep["enum_faults_valid"], "refused", rep["enum_faults_refused"],
              "missing kinds", rep["record_kinds_missing_from_catalogue"])


if __name__ == "__main__":
    main()
