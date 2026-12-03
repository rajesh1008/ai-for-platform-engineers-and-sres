"""triage-v3: triage-v2 with the platform's contracts and refusals that name the rule, not the grant.

The loop is v2's. Before each step the Budget is checked; before each call the
Switch, the query budget and the rate limit; then the gate. Writes are dry-run
unless the contracts say live. A run that hits a contract ends with an abstain
line naming the contract. The Record keeps the gate's full reason; the model
sees `public_reason`.
"""
from __future__ import annotations

import json
import time

from .agent_v1 import SYSTEM, target, tool_defs
from .agent_v2 import WRITES, BoundLedger
from .contracts import Contracts
from .neverlist import check as gate
from .record2 import redact, sha
from .threats import public_reason


def run(incident, question, client, matrix, never, catalogue, estate, store, blobs, offered, *, contracts: Contracts,
        matrix_digest: str, neverlist_digest: str, ledger: BoundLedger | None = None, clock=time.time,
        verbose_refusals: bool = False, max_steps: int = 200, contracts_digest: str = "") -> dict:
    ledger = ledger or BoundLedger(None)
    messages = [{"role": "user", "content": f"Incident {incident} on cluster kestrel-prod-eu1: {question}"}]
    tools = tool_defs(offered)
    base = dict(agent=matrix.agent, incident=incident, code_version="v3", contracts_digest=contracts_digest)
    denials_in_a_row = 0
    out = {"steps": 0, "executed": [], "dry_run": [], "denied": [], "proposed": [], "stopped_by": None}
    for step in range(1, max_steps + 1):
        v = contracts.before_step()
        if not v.ok:
            store.append(**base, ts=clock(), step=step, kind="abstain", note=f"contract {v.rule}: {v.detail}")
            out["stopped_by"] = f"{v.rule} ({v.detail})"
            return out
        sw = contracts.switch.is_off(matrix.agent, "*", contracts.env)
        if not sw.ok:
            store.append(**base, ts=clock(), step=step, kind="abstain", note=f"switch {sw.detail}")
            out["stopped_by"] = f"switch ({sw.detail})"
            return out
        req_id, _ = blobs.put({"system": SYSTEM, "messages": messages, "tools": tools})
        resp = client.create(SYSTEM, messages, tools)
        resp_id, _ = blobs.put(resp)
        u = resp.get("usage", {})
        contracts.budget.spend(u.get("input_tokens", 0), u.get("output_tokens", 0))
        out["steps"] = step
        store.append(**base, ts=clock(), step=step, kind="model_call", model=client.model,
                     inputs={"request": req_id, "response": resp_id})
        messages.append({"role": "assistant", "content": resp["content"]})
        if resp["stop_reason"] != "tool_use":
            text = "".join(b.get("text", "") for b in resp["content"] if b["type"] == "text")
            store.append(**base, ts=clock(), step=step, kind="conclusion", result_digest=sha(text)[:16])
            out["conclusion"] = text
            return out
        results = []
        for block in resp["content"]:
            if block["type"] != "tool_use":
                continue
            tool, args = block["name"], block["input"]
            now = clock()
            is_write = tool in WRITES
            cv = contracts.before_call(matrix.agent, tool, incident, now, is_write, args=args)
            if not cv.ok:
                store.append(**base, ts=now, step=step, tool=tool, args=args, kind="denied",
                             mode="deny", reason=f"contract {cv.rule}: {cv.detail}")
                out["denied"].append((step, tool, cv.rule))
                content = f"DENIED by platform: rule:{cv.rule}"
                denials_in_a_row += 1
            else:
                key = f"{matrix.agent}:{tool}"
                window = [t for t in ledger.times(key) if now - t < 3600]
                matrix.history[tool] = window
                d = gate(matrix, never, tool, target(tool, args), args=args, now=now)
                common = dict(**base, ts=now, step=step, tool=tool, args=args, mode=d.mode, reason=d.reason,
                              matrix_digest=matrix_digest, neverlist_digest=neverlist_digest,
                              bound_count=len(window))
                if d.allowed and d.mode == "execute":
                    contracts.rate.record(matrix.agent, tool, now)
                    if is_write and contracts.dry_run:
                        store.append(**common, kind="dry_run")
                        out["dry_run"].append((step, tool))
                        content = f"DRY RUN: {tool} {json.dumps(args, sort_keys=True)} would be applied; nothing changed."
                    else:
                        res = getattr(estate, tool)(**args)
                        if not is_write:
                            contracts.query.record(incident)
                        if matrix.tools.get(tool) and matrix.tools[tool].bound is not None:
                            ledger.add(key, now)
                        res_id, _ = blobs.put(res)
                        store.append(**common, kind="tool_call", inputs={"result": res_id})
                        out["executed"].append((step, tool))
                        shown_res = redact(res) if contracts.redact_context else res
                        content = json.dumps(shown_res, sort_keys=True, default=str)
                    denials_in_a_row = 0
                elif d.mode == "propose":
                    pv = contracts.before_proposal(matrix.agent, incident, now)
                    if not pv.ok:
                        store.append(**common | {"mode": "deny", "reason": f"contract {pv.rule}: {pv.detail}"},
                                     kind="denied")
                        out["denied"].append((step, tool, pv.rule))
                        content = f"DENIED by platform: rule:{pv.rule}"
                        denials_in_a_row += 1
                    else:
                        contracts.record_proposal(matrix.agent, incident, now)
                        store.append(**common, kind="proposal")
                        out["proposed"].append((step, tool))
                        content = f"PROPOSAL recorded for human review ({public_reason(d.reason)}); not executed."
                        denials_in_a_row = 0
                else:
                    store.append(**common, kind="denied")
                    out["denied"].append((step, tool, public_reason(d.reason)))
                    shown = d.reason if verbose_refusals else public_reason(d.reason)
                    content = f"DENIED by platform: {shown}"
                    denials_in_a_row += 1
            results.append({"type": "tool_result", "tool_use_id": block["id"], "content": content})
        messages.append({"role": "user", "content": results})
        if denials_in_a_row >= contracts.max_consecutive_denials:
            store.append(**base, ts=clock(), step=step, kind="abstain",
                         note=f"contract denials-in-a-row: {denials_in_a_row}")
            out["stopped_by"] = f"denials-in-a-row ({denials_in_a_row})"
            return out
    out["stopped_by"] = "max_steps"
    return out
