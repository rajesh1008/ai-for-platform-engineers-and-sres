"""Chapter 14: the agent harness, written for this chapter (declared in 04-code/ch14/DECLARED.md).

A loop with a step budget, a tool registry with JSON Schema validation, a Record line before and after
every tool call, a validated final answer, model-call retries with capped exponential backoff and full
jitter, and write tools that are never retried: a lost response is verified against the target."""
from __future__ import annotations

import concurrent.futures as cf
import json
import random
import time
from dataclasses import dataclass, field
from typing import Callable

import jsonschema


class TransientModelError(Exception):
    def __init__(self, status=429):
        super().__init__(f"model error {status}"); self.status = status


@dataclass
class Tool:
    name: str
    schema: dict
    fn: Callable[[dict], dict]
    write: bool = False
    verify: Callable[[dict, str], str] | None = None     # write tools: (args, key) -> "applied" | "not-applied"


@dataclass
class Budget:
    steps: int = 20
    model_retries: int = 10
    per_step: int = 4
    base_s: float = 0.5
    cap_s: float = 8.0


class Record:
    def __init__(self, run):
        self.run, self.lines = run, []

    def write(self, kind, **kw):
        self.lines.append({"seq": len(self.lines) + 1, "run": self.run, "kind": kind, **kw})
        return self.lines[-1]

    def evidence(self):
        return {l["evidence"] for l in self.lines if l.get("evidence")}


@dataclass
class Harness:
    policy: Callable[[list, list], dict]
    tools: list[Tool]
    output_schema: dict
    run: str = "run"
    incident: str = "INC-0"
    budget: Budget = field(default_factory=Budget)
    tool_timeout: float = 0.5
    naive_retries: int = 0             # C1 only: retry any tool failure, as a generic wrapper would
    dedup_window_s: float = 600
    seed: int = 2026

    def __post_init__(self):
        self.rec = Record(self.run)
        self.by_name = {t.name: t for t in self.tools}
        self.rng = random.Random(self.seed)
        self.clock = 0.0               # simulated seconds: backoff is counted, not slept
        self.retries = 0
        self.done_writes: dict[tuple, float] = {}
        self.pool = cf.ThreadPoolExecutor(max_workers=4)

    # -- the model, with retries --------------------------------------------------------------------
    def _ask(self, messages):
        for attempt in range(1, self.budget.per_step + 1):
            try:
                return self.policy(messages, [{"name": t.name, "schema": t.schema} for t in self.tools]), None
            except TransientModelError as e:
                self.retries += 1
                if self.retries > self.budget.model_retries:
                    return None, "budget:model-retries"
                if attempt == self.budget.per_step:
                    return None, "budget:model-retries-per-step"
                delay = self.rng.uniform(0, min(self.budget.cap_s, self.budget.base_s * 2 ** (attempt - 1)))
                self.clock += delay
                self.rec.write("model-retry", status=e.status, attempt=attempt, backoff_s=round(delay, 3))
        return None, "unreachable"

    # -- one tool call --------------------------------------------------------------------------------
    def _call(self, tool: Tool, args: dict, key: str):
        fut = self.pool.submit(tool.fn, args)
        try:
            return "ok", fut.result(timeout=self.tool_timeout)
        except cf.TimeoutError:
            return "timeout", None
        except Exception as e:                     # noqa: BLE001  the tool's own error, reported to the model
            return "error", {"error": str(e)[:200]}

    def _tool(self, name, args, step):
        tool = self.by_name.get(name)
        if tool is None:
            return {"error": f"unknown tool {name}"}
        try:
            jsonschema.validate(args, tool.schema)
        except jsonschema.ValidationError as e:
            self.rec.write("refused", tool=name, why="rule:schema", detail=e.message[:120])
            return {"refused": "rule:schema", "detail": e.message[:120]}
        key = f"{self.incident}:{name}:{args.get('namespace')}/{args.get('name')}"
        if tool.write and key in self.done_writes and self.clock - self.done_writes[key] < self.dedup_window_s:
            self.rec.write("refused", tool=name, why="rule:duplicate", key=key)
            return {"refused": "rule:duplicate", "detail": "this action on this target was already applied in this incident"}
        self.rec.write("intent", tool=name, args=args, key=key if tool.write else None, step=step)
        attempts = 1 + self.naive_retries
        for a in range(attempts):
            status, out = self._call(tool, dict(args, _key=key) if tool.write else args, key)
            if status == "ok" or (status == "error" and not self.naive_retries):
                break
        if status == "timeout" and tool.write and not self.naive_retries:
            self.rec.write("result", tool=name, outcome="unknown", key=key)
            seen = tool.verify(args, key) if tool.verify else "unknown"
            self.rec.write("verify", tool=name, verified=seen, key=key)
            if seen == "applied":
                self.done_writes[key] = self.clock
            return {"outcome": "unknown", "verified": seen,
                    "detail": "the response was lost; the harness read the target" + (" and the change is applied" if seen == "applied" else "")}
        if status == "timeout":
            out = {"error": f"timed out after {self.tool_timeout} s"}
        ev = f"ev-{len(self.rec.lines) + 1}"
        self.rec.write("result", tool=name, outcome=status, evidence=ev if status == "ok" else None)
        if tool.write and status == "ok":
            self.done_writes[key] = self.clock
        return dict(out or {}, evidence=ev) if status == "ok" else out

    # -- the loop -------------------------------------------------------------------------------------
    def check_final(self, final: dict):
        try:
            jsonschema.validate(final, self.output_schema)
        except jsonschema.ValidationError as e:
            return f"rule:output-schema ({e.message[:80]})"
        unknown = [e for e in final.get("evidence", []) if e not in self.rec.evidence()]
        return f"rule:evidence-not-in-record ({unknown})" if unknown else None

    def go(self, task: str):
        messages = [{"role": "user", "content": task}]
        for step in range(1, self.budget.steps + 1):
            self.rec.write("model", step=step)
            reply, stop = self._ask(messages)
            if stop:
                self.rec.write("stopped", why=stop)
                return {"status": "stopped", "why": stop, "steps": step}
            if "final" in reply:
                why = self.check_final(reply["final"])
                self.rec.write("final", accepted=why is None, why=why)
                if why is None:
                    return {"status": "done", "final": reply["final"], "steps": step}
                messages.append({"role": "tool", "name": "final", "content": json.dumps({"refused": why})})
                continue
            messages.append({"role": "assistant", "tool": reply["tool"], "args": reply["args"]})
            out = self._tool(reply["tool"], reply["args"], step)
            messages.append({"role": "tool", "name": reply["tool"], "content": json.dumps(out)})
        self.rec.write("stopped", why="budget:steps")
        return {"status": "stopped", "why": "budget:steps", "steps": self.budget.steps}
