"""Chapter 14: the same task in a framework (pydantic-ai), driven by the same scripted policy through
FunctionModel. Tools are thin typed wrappers over task14.backend; the framework does the rest."""
from __future__ import annotations

import asyncio
import json
import os
from typing import Literal

os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")
from pydantic import BaseModel, ConfigDict, Field  # noqa: E402
from pydantic_ai import Agent, ModelRetry, Tool  # noqa: E402
from pydantic_ai.exceptions import ModelHTTPError  # noqa: E402
from pydantic_ai.messages import ModelResponse, ToolCallPart  # noqa: E402
from pydantic_ai.models.function import AgentInfo, FunctionModel  # noqa: E402

from . import estate14 as E  # noqa: E402
from .harness14 import TransientModelError  # noqa: E402

Service = Literal["payments-authoriser", "payments-ledger", "checkout-web", "auth-api"]


class Diagnosis(BaseModel):
    cause: str
    service: Service
    confidence: float = Field(ge=0, le=1)
    evidence: list[str]
    action: Literal["restart", "scale", "none"]


class DiagnosisStrict(Diagnosis):
    model_config = ConfigDict(strict=True, extra="forbid")


def to_plain(messages):
    """pydantic-ai messages to the plain dicts the policies read."""
    out = []
    for m in messages:
        for p in m.parts:
            k = type(p).__name__
            if k == "UserPromptPart":
                out.append({"role": "user", "content": str(p.content)})
            elif k == "ToolCallPart" and p.tool_name != "final_result":
                out.append({"role": "assistant", "tool": p.tool_name, "args": p.args_as_dict()})
            elif hasattr(p, "tool_name") and k != "ToolCallPart":
                c = p.content
                out.append({"role": "tool", "name": p.tool_name, "content": c if isinstance(c, str) else json.dumps(c, default=str)})
    return out


def model_for(policy, counter):
    def fn(messages, info: AgentInfo):
        counter["requests"] = counter.get("requests", 0) + 1
        try:
            r = policy(to_plain(messages), [])
        except TransientModelError as e:
            raise ModelHTTPError(e.status, "scripted-policy", body={"error": "rate limited"})
        if "final" in r:
            return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, r["final"])])
        return ModelResponse(parts=[ToolCallPart(r["tool"], r["args"])])
    return FunctionModel(fn)


def tools_for(b, restart_mode="return"):
    ev = {"n": 0}

    def tag(d):
        ev["n"] += 1
        return dict(d, evidence=f"ev-{ev['n']}")

    def get_alert(alert_id: str) -> dict:
        return tag(b["get_alert"](alert_id))

    def query_metrics(service: Service, metric: Literal["p99_ms", "cpu_pct", "error_rate"], window_minutes: int) -> dict:
        return tag(b["query_metrics"](service, metric, window_minutes))

    def search_logs(service: Service, pattern: str, limit: int) -> dict:
        return tag(b["search_logs"](service, pattern, limit))

    def get_deployment(namespace: str, name: str) -> dict:
        return tag(b["get_deployment"](namespace, name))

    async def restart_deployment(namespace: str, name: str, reason: str) -> dict:
        r = await asyncio.to_thread(b["restart_deployment"], namespace, name, reason, f"fw:{name}")
        return tag(r)
    return [Tool(f) for f in (get_alert, query_metrics, search_logs, get_deployment, restart_deployment)]


def agent(policy, counter, b, output_type=Diagnosis, tool_timeout=None, validator_evidence=None):
    a = Agent(model_for(policy, counter), output_type=output_type, tools=tools_for(b), tool_timeout=tool_timeout)
    if validator_evidence is not None:
        @a.output_validator
        def check(out):
            unknown = [e for e in out.evidence if e not in validator_evidence]
            if unknown:
                raise ModelRetry(f"evidence not in this run: {unknown}")
            return out
    return a
