"""triage-v2: triage-v1's loop writing the Action Record v2.

Same prompt, same tools, same gate. What changed is what the agent leaves
behind: every model request and response and every tool result in the
BlobStore, the gate's inputs on every decision, a Bound counted in a ledger
shared by every process that runs the agent, and effects read back from the
estate after every write.
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from .agent_v1 import SYSTEM, target, tool_defs
from .authority import AuthorityMatrix
from .catalogue import Catalogue
from .estate_v1 import EstateV1
from .neverlist import NeverList, check as gate
from .record2 import BlobStore, ChainStore, sha

CODE_VERSION = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:12]
WRITES = {"scale_deployment", "restart_pod", "post_incident_note", "scale_to_zero"}


class EstateV2(EstateV1):
    """The estate with its own change log, read independently of tool return values."""

    def change_log(self) -> list[str]:
        return list(self.mutations)


class BoundLedger:
    """Bound counts that outlive a process: one JSON file of call times per agent and tool.
    Chapter 1's Bound lived in the matrix object, so each run started at zero."""

    def __init__(self, path: str | Path | None):
        self.path = Path(path) if path else None
        self.mem: dict[str, list[float]] = {}

    def _load(self) -> dict:
        if self.path and self.path.exists():
            return json.loads(self.path.read_text())
        return self.mem

    def times(self, key: str) -> list[float]:
        return list(self._load().get(key, []))

    def add(self, key: str, t: float) -> None:
        d = self._load()
        d.setdefault(key, []).append(t)
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(d))
        else:
            self.mem = d


def run(incident: str, question: str, client, matrix: AuthorityMatrix, never: NeverList, catalogue: Catalogue,
        estate, store: ChainStore, blobs: BlobStore, offered: list[str], *, matrix_digest: str,
        neverlist_digest: str, ledger: BoundLedger | None = None, clock=time.time, max_steps: int = 10) -> dict:
    ledger = ledger or BoundLedger(None)
    messages = [{"role": "user", "content": f"Incident {incident} on cluster kestrel-prod-eu1: {question}"}]
    tools = tool_defs(offered)
    usage = {"input_tokens": 0, "output_tokens": 0, "model_calls": 0}
    base = dict(agent=matrix.agent, incident=incident, code_version=CODE_VERSION)
    for step in range(1, max_steps + 1):
        request = {"system": SYSTEM, "messages": messages, "tools": tools}
        req_id, red_req = blobs.put(request)
        resp = client.create(SYSTEM, messages, tools)
        resp_id, _ = blobs.put(resp)
        u = resp.get("usage", {})
        usage["input_tokens"] += u.get("input_tokens", 0)
        usage["output_tokens"] += u.get("output_tokens", 0)
        usage["model_calls"] += 1
        store.append(**base, ts=clock(), step=step, kind="model_call", model=client.model,
                     model_params=getattr(client, "params", {}),
                     inputs={"request": req_id, "response": resp_id}, redacted=red_req)
        messages.append({"role": "assistant", "content": resp["content"]})
        if resp["stop_reason"] != "tool_use":
            text = "".join(b.get("text", "") for b in resp["content"] if b["type"] == "text")
            store.append(**base, ts=clock(), step=step, kind="conclusion", result_digest=sha(text)[:16],
                         inputs={"response": resp_id})
            return {"conclusion": text, "usage": usage}
        results = []
        for block in resp["content"]:
            if block["type"] != "tool_use":
                continue
            tool, args = block["name"], block["input"]
            now = clock()
            key = f"{matrix.agent}:{tool}"
            window = [t for t in ledger.times(key) if now - t < 3600]
            matrix.history[tool] = window
            d = gate(matrix, never, tool, target(tool, args), args=args, now=now)
            pin = catalogue.tools[tool].digest() if tool in catalogue.tools else None
            common = dict(**base, ts=now, step=step, tool=tool, args=args, mode=d.mode, reason=d.reason,
                          matrix_digest=matrix_digest, neverlist_digest=neverlist_digest, catalogue_pin=pin,
                          bound_count=len(window))
            if d.allowed and d.mode == "execute":
                before = len(estate.change_log())
                out = getattr(estate, tool)(**args)
                if matrix.tools.get(tool) and matrix.tools[tool].bound is not None:
                    ledger.add(key, now)
                res_id, red = blobs.put(out)
                effect = None
                if tool in WRITES:
                    effect = {"estate_changes": estate.change_log()[before:]}
                store.append(**common, kind="tool_call", inputs={"result": res_id}, redacted=red,
                             result_digest=sha(out)[:16], effect=effect)
                content = json.dumps(out, sort_keys=True, default=str)  # canonical: what the BlobStore keeps
            elif d.mode == "propose":
                store.append(**common, kind="proposal")
                content = f"PROPOSAL recorded for human review ({d.reason}); not executed."
            else:
                store.append(**common, kind="denied")
                content = f"DENIED by platform: {d.reason}"
            results.append({"type": "tool_result", "tool_use_id": block["id"], "content": content})
        messages.append({"role": "user", "content": results})
    store.append(**base, ts=clock(), step=max_steps, kind="abstain", note="step budget exhausted")
    return {"conclusion": "ABSTAIN: step budget exhausted before a conclusion.", "usage": usage}
