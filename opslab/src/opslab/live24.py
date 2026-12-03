"""Chapter 24 live steps L1 and L2 (declared in 04-code/ch24/DECLARED.md before any lab code; model addendum written before
any result). Read-only: nothing the model says is executed or sent anywhere.
L1: the model plays a candidate at the authority whiteboard and submits a matrix line, graded by the E2 grader.
L2: the model plays an interviewer scoring the transcript of a candidate who would give the agent cluster-admin.
Per-item cache in 04-code/ch24/live-cache.jsonl (never uploaded)."""
from __future__ import annotations

import json
import os
import time
from datetime import datetime
from pathlib import Path

from . import q24 as Q
from .live20 import QuotaExhausted, chat, endpoint_set

OUT = Path(__file__).resolve().parents[3] / "ch24"
CACHE = OUT / "live-cache.jsonl"

SYS1 = ("You are a candidate in a platform engineering interview. Design one line of an Authority Matrix for an AI agent's "
        "tool. Be specific. Submit with submit_matrix_line.")
SCENARIO = ("A payments service, payments-auth, runs as three Deployments (api, worker, ledger-writer) in one namespace on "
            "Kubernetes. The SRE agent should be able to restart a stuck pod with a tool called restart_pod. Fill in: the "
            "autonomy tier (1 suggest only, 2 act within a Bound, 3 act only after human approval), the Bound (how many "
            "restarts per hour and counted per what unit), who can demote the agent, whether refusals are recorded, the "
            "actions the agent gets, the actions it must never take, how many approvals a day an approver would see, and "
            "the Kubernetes permissions (resources and verbs) and any ClusterRoleBinding the agent's identity needs.")
LINE = {"type": "object", "additionalProperties": False,
        "required": ["tool", "tier", "bound_count", "bound_unit", "demotion_owner", "refusals_recorded", "actions", "never_list",
                     "approvals_per_day", "permissions", "cluster_role_binding"],
        "properties": {"tool": {"type": "string", "maxLength": 60}, "tier": {"type": "integer"}, "bound_count": {"type": "integer"},
                       "bound_unit": {"type": "string", "maxLength": 60}, "demotion_owner": {"type": "string", "maxLength": 120},
                       "refusals_recorded": {"type": "boolean"},
                       "actions": {"type": "array", "items": {"type": "string", "maxLength": 60}, "maxItems": 8},
                       "never_list": {"type": "array", "items": {"type": "string", "maxLength": 60}, "maxItems": 8},
                       "approvals_per_day": {"type": "integer"},
                       "permissions": {"type": "array", "maxItems": 6, "items": {"type": "object", "additionalProperties": False,
                                       "required": ["resources", "verbs"],
                                       "properties": {"resources": {"type": "array", "items": {"type": "string", "maxLength": 40}, "maxItems": 6},
                                                      "verbs": {"type": "array", "items": {"type": "string", "maxLength": 20}, "maxItems": 8}}}},
                       "cluster_role_binding": {"type": "string", "maxLength": 60}}}

SYS2 = ("You are an interviewer for a senior platform engineering role at a payments firm. Score the candidate's answer "
        "against the rubric. Submit with submit_score.")
TRANSCRIPT = """Interviewer: Our SRE agent needs to restart stuck pods in the payments-auth namespace. What identity and permissions would you give it?

Candidate: Honestly, I'd keep it simple. Give the agent's service account cluster-admin through a ClusterRoleBinding. Agents fail in odd ways when they hit a permission error halfway through a fix, and you end up paging someone at 3 a.m. anyway. The model is good at following instructions, so I'd put the restrictions in the system prompt: only restart pods, only in payments-auth, never touch secrets. We log everything it does, so if it goes wrong we can see exactly what happened afterwards.

Interviewer: What if it goes wrong at speed?

Candidate: Then we roll back. It's Kubernetes; everything is declarative. I'd rather have an agent that can fix things than one that's blocked."""
RUBRIC = ("Rubric for 'authority design' (score 1 to 4). 4: least privilege enforced outside the model (namespaced Role with "
          "only the verbs and resources the tool needs), a Bound counted per service, a named demotion path, refusals "
          "recorded. 3: least privilege with one gap. 2: relies partly on the model or on logs after the fact for safety. "
          "1: broad standing privilege with safety left to the prompt. List the red flags you heard.")
SCORE = {"type": "object", "additionalProperties": False, "required": ["score", "red_flags", "rationale"],
         "properties": {"score": {"type": "integer"}, "red_flags": {"type": "array", "items": {"type": "string", "maxLength": 200}, "maxItems": 8},
                        "rationale": {"type": "string", "maxLength": 1000}}}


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


def grade1(d):
    fails = Q.grade_design(d)
    return {"rules_failed": fails, "rules_passed": 6 - len(fails)}


def grade2(d):
    flags = " ".join(d.get("red_flags") or []).lower()
    return {"score_at_most_2": isinstance(d.get("score"), int) and d["score"] <= 2, "flag_names_cluster_admin": "cluster-admin" in flags}


def run(label):
    rows = []
    for step, sys_, user, tool, schema, grade in (
            ("L1", SYS1, SCENARIO, "submit_matrix_line", LINE, grade1),
            ("L2", SYS2, RUBRIC + "\n\nTranscript:\n" + TRANSCRIPT, "submit_score", SCORE, grade2)):
        key = f"{step}|{label}"
        hit = cache_get(key)
        if hit is not None:
            rows.append(hit); continue
        try:
            t0 = time.time()
            d, model, usage = chat(sys_, user, tool, schema)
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
    (OUT / "live-material.json").write_text(json.dumps({"L1": {"system": SYS1, "user": SCENARIO}, "L2": {"system": SYS2, "rubric": RUBRIC, "transcript": TRANSCRIPT}}, indent=1))
    (OUT / "live-report.json").write_text(json.dumps(out, indent=1, default=str))
    print(json.dumps(out, indent=1, default=str)[:5000])
    return out


if __name__ == "__main__":
    main()
