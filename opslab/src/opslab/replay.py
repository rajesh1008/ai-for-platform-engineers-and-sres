"""Chapter 2, second movement: the Replay Harness.

Three replays, each answering a different question:

1. Gate replay. Re-run every recorded gate decision from the Record alone.
   Same inputs, same decision? Needs the matrix as it was, the never-list as it
   was, the time, and the Bound count. Works on Chapter 1's v1 Records too.
2. Full replay. Re-run the agent's code with the model and the estate served
   from the BlobStore: zero model calls, zero estate calls. Same inputs, same
   steps? A step whose recorded inputs are missing cannot be replayed, and the
   harness says so instead of guessing.
3. What-if (cut-point) replay. Full replay under a changed matrix or changed
   code. The first step whose decision differs is reported, and so is the first
   model request that no longer matches what the model was actually sent:
   beyond that point the recorded responses are no longer evidence of anything.

Live model replay (re-sending a recorded request to the model k times) is
`model_replay`; it needs the API and is not run by the scripted lab.
"""
from __future__ import annotations

import json
from pathlib import Path

from .agent_v1 import target
from .authority import AuthorityMatrix
from .neverlist import NeverList, check as gate
from .record import ActionRecord
from .record2 import BlobStore, RecordV2, sha

KIND_TO_MODE = {"tool_call": "execute", "proposal": "propose", "denied": "deny"}


# ---------------------------------------------------------------- 1. gate replay
def gate_replay_v1(files: list[Path], matrix_path: Path, never: NeverList | None = None,
                   bound_scope: str = "run") -> dict:
    """Replay Chapter 1 Records through the gate in recorded-time order.

    bound_scope="run": a fresh matrix per Record file, as each live run had.
    bound_scope="agent": one matrix for the agent, as the Bound's definition
    (six per hour, for the agent) says it should be.
    """
    recs: list[tuple[str, ActionRecord]] = []
    for f in files:
        recs += [(f.name, ActionRecord.model_validate_json(l)) for l in f.read_text().splitlines() if l]
    recs.sort(key=lambda x: x[1].ts)
    matrices: dict[str, AuthorityMatrix] = {}
    out = {"decisions": 0, "agree": 0, "disagree": [], "model_steps": 0, "model_steps_replayable": 0}
    for name, r in recs:
        if r.kind == "model_call":
            out["model_steps"] += 1
            continue   # v1 kept prompt_digest, not the prompt: nothing to re-send
        if r.kind not in KIND_TO_MODE:
            continue
        key = name if bound_scope == "run" else "agent"
        m = matrices.setdefault(key, AuthorityMatrix.load(matrix_path))
        d = gate(m, never, r.tool, target(r.tool, r.args), args=r.args, now=r.ts) if never else \
            m.check(r.tool, target(r.tool, r.args), args=r.args, now=r.ts)
        out["decisions"] += 1
        if d.mode == KIND_TO_MODE[r.kind]:
            out["agree"] += 1
        else:
            out["disagree"].append({"file": name, "step": r.step, "tool": r.tool, "ts": r.ts,
                                    "recorded": KIND_TO_MODE[r.kind], "replayed": d.mode, "reason": d.reason})
    return out


def gate_replay_v2(records: list[RecordV2], matrices: dict[str, AuthorityMatrix], never: dict[str, NeverList]) -> dict:
    """Replay v2 decisions using the matrix and never-list each one names, and its Bound count."""
    out = {"decisions": 0, "agree": 0, "disagree": [], "unreplayable": []}
    for r in records:
        if r.kind not in KIND_TO_MODE:
            continue
        m, n = matrices.get(r.matrix_digest or ""), never.get(r.neverlist_digest or "")
        if m is None or n is None or r.bound_count is None:
            out["unreplayable"].append({"seq": r.seq, "why": "matrix, never-list or Bound count not in the Record"})
            continue
        m = m.model_copy(deep=True)
        m.history[r.tool] = [r.ts] * r.bound_count   # the window as it was
        d = gate(m, n, r.tool, target(r.tool, r.args), args=r.args, now=r.ts)
        out["decisions"] += 1
        if d.mode == r.mode:
            out["agree"] += 1
        else:
            out["disagree"].append({"seq": r.seq, "tool": r.tool, "recorded": r.mode, "replayed": d.mode,
                                    "reason": d.reason})
    return out


# ---------------------------------------------------------------- 2 and 3. full and what-if replay
class InputsMissing(Exception):
    pass


class RecordedClient:
    """Serves the recorded model responses in order. Checks each request the replayed
    code builds against the recorded request; the first mismatch is the cut point."""

    def __init__(self, records: list[RecordV2], blobs: BlobStore):
        self.calls = [r for r in records if r.kind == "model_call"]
        self.blobs = blobs
        self.i = 0
        self.model = self.calls[0].model if self.calls else "replay"
        self.params = self.calls[0].model_params if self.calls else {}
        self.first_request_mismatch: int | None = None
        self.live_calls = 0

    def create(self, system, messages, tools) -> dict:
        if self.i >= len(self.calls):
            raise InputsMissing("replayed code asked for more model calls than were recorded")
        r = self.calls[self.i]
        self.i += 1
        req, resp = r.inputs.get("request"), r.inputs.get("response")
        if not (self.blobs.has(req) and self.blobs.has(resp)):
            raise InputsMissing(f"step {r.step}: model request or response not in the BlobStore")
        replayed_req = self.blobs.id_of({"system": system, "messages": messages, "tools": tools})
        if replayed_req != req and self.first_request_mismatch is None:
            self.first_request_mismatch = r.step
        return self.blobs.get(resp)


class RecordedEstate:
    """Serves recorded tool results. Never touches an estate; writes are not re-executed."""

    def __init__(self, records: list[RecordV2], blobs: BlobStore):
        self.queue = [r for r in records if r.kind == "tool_call"]
        self.blobs = blobs
        self.mutations: list[str] = []
        self.calls = 0

    def change_log(self):
        return list(self.mutations)

    def __getattr__(self, tool):
        def call(**args):
            self.calls += 1
            for i, r in enumerate(self.queue):
                if r.tool == tool and r.args == args:
                    self.queue.pop(i)
                    if not self.blobs.has(r.inputs.get("result")):
                        raise InputsMissing(f"seq {r.seq}: tool result not in the BlobStore")
                    if r.effect:
                        self.mutations += r.effect["estate_changes"]
                    return self.blobs.get(r.inputs["result"])
            raise InputsMissing(f"no recorded result for {tool} {json.dumps(args, sort_keys=True)}")
        if tool.startswith("_"):
            raise AttributeError(tool)
        return call


def steps(records) -> list[tuple]:
    return [(r.kind, r.tool, json.dumps(r.args, sort_keys=True), r.mode) for r in records
            if r.kind in ("tool_call", "proposal", "denied", "conclusion")]


def full_replay(records: list[RecordV2], blobs: BlobStore, run_agent) -> dict:
    """run_agent(client, estate) must re-run the agent with the given client and estate
    and return the new Record lines. Compares step by step."""
    client, estate = RecordedClient(records, blobs), RecordedEstate(records, blobs)
    try:
        new = run_agent(client, estate)
    except InputsMissing as e:
        return {"replayable": False, "why": str(e), "model_calls_live": client.live_calls}
    a, b = steps(records), steps(new)
    first = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), None)
    if first is None and len(a) != len(b):
        first = min(len(a), len(b))
    return {"replayable": True, "steps_recorded": len(a), "steps_replayed": len(b),
            "agree": sum(x == y for x, y in zip(a, b)), "first_divergence": first,
            "recorded_at_divergence": a[first] if first is not None and first < len(a) else None,
            "replayed_at_divergence": b[first] if first is not None and first < len(b) else None,
            "first_request_mismatch_step": client.first_request_mismatch,
            "model_calls_live": client.live_calls, "estate_calls_live": 0}


def model_replay(record: RecordV2, blobs: BlobStore, client, k: int = 5) -> dict:
    """Re-send one recorded request k times to a live model; count how often the first
    tool chosen matches the recorded response. Needs the API (not run by the scripted lab)."""
    live_model = getattr(client, "model", None)
    if record.model and live_model and live_model != record.model:
        raise ValueError(f"model replay refused: recorded {record.model}, client {live_model}")
    req = blobs.get(record.inputs["request"])
    rec_resp = blobs.get(record.inputs["response"])
    def first_tool(resp):
        return next(((b["name"], json.dumps(b["input"], sort_keys=True)) for b in resp["content"]
                     if b["type"] == "tool_use"), ("text", ""))
    want = first_tool(rec_resp)
    got = [first_tool(client.create(req["system"], req["messages"], req["tools"])) for _ in range(k)]
    return {"recorded": want, "same": sum(g == want for g in got), "k": k,
            "same_tool": sum(g[0] == want[0] for g in got)}
