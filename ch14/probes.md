# Chapter 14 framework probes (before DECLARED.md)

Run 18:32 IST 16 Nov 2026 in /workspace/tmp-sre-book/venv14 (pydantic-ai-slim 2.68.0, pydantic 2.14.3, Python 3.13.5), to learn the framework's API before declaring step predictions. FunctionModel stands in for a model; nothing calls a provider.

## probe.py

```python
import asyncio, json
from pydantic import BaseModel
from pydantic_ai import Agent, ModelRetry, RunContext
from pydantic_ai.models.function import FunctionModel, AgentInfo
from pydantic_ai.messages import ModelResponse, ToolCallPart, TextPart, ToolReturnPart, RetryPromptPart, ModelMessage

class Diag(BaseModel):
    cause: str
    confidence: float

calls = {"restart": 0}
def script(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    last = messages[-1]
    kinds = [type(p).__name__ for p in last.parts]
    print("model sees:", kinds, [getattr(p,'content',None) if not isinstance(getattr(p,'content',None),(dict,list)) else '...' for p in last.parts][:2])
    print("tools offered:", [t.name for t in info.function_tools], "output tools:", [t.name for t in info.output_tools])
    if any(isinstance(p, RetryPromptPart) for p in last.parts) and calls["restart"] < 3:
        return ModelResponse(parts=[ToolCallPart("restart", {"name": "payments-authoriser"})])
    if calls["restart"] == 0:
        return ModelResponse(parts=[ToolCallPart("restart", {"name": "payments-authoriser"})])
    return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {"cause": "x", "confidence": "0.8"})])

agent = Agent(FunctionModel(script), output_type=Diag)
@agent.tool_plain
def restart(name: str) -> str:
    calls["restart"] += 1
    raise ModelRetry("timeout after 10 s")
try:
    r = agent.run_sync("diagnose")
    print("output", r.output, "restarts", calls)
except Exception as e:
    print("EXC", type(e).__name__, e, "restarts", calls)
```

Output:

```text
model sees: ['UserPromptPart'] ['diagnose']
tools offered: ['restart'] output tools: ['final_result']
model sees: ['ToolReturnPart'] ['timeout after 10 s']
tools offered: ['restart'] output tools: ['final_result']
output cause='x' confidence=0.8 restarts {'restart': 1}
```

## probe2.py

```python
import asyncio, json, os
os.environ["PYDANTIC_AI_NO_BANNER"]="1"
from pydantic import BaseModel
from pydantic_ai import Agent, ModelRetry
from pydantic_ai.models.function import FunctionModel, AgentInfo
from pydantic_ai.messages import ModelResponse, ToolCallPart, ModelMessage
import pydantic_ai.messages as M
class Diag(BaseModel):
    cause: str
    confidence: float
def mk(exc):
    calls = {"n": 0, "model": 0}
    def script(messages, info):
        calls["model"] += 1
        last = messages[-1]
        txt = " ".join(str(getattr(p, "content", "")) for p in last.parts)
        if calls["model"] == 1 or "timeout" in txt.lower() or "error" in txt.lower():
            if calls["model"] > 6: return ModelResponse(parts=[ToolCallPart("final_result", {"cause": "gave up", "confidence": 0.1})])
            return ModelResponse(parts=[ToolCallPart("restart", {"name": "payments-authoriser"})])
        return ModelResponse(parts=[ToolCallPart("final_result", {"cause": "x", "confidence": 0.5})])
    agent = Agent(FunctionModel(script), output_type=Diag)
    @agent.tool_plain
    def restart(name: str) -> str:
        calls["n"] += 1
        raise exc
    try:
        r = agent.run_sync("diagnose"); out = r.output
        parts = [type(p).__name__ for m in r.all_messages() for p in m.parts]
    except Exception as e:
        out = f"EXC {type(e).__name__}: {str(e)[:120]}"; parts=None
    return calls, out, parts
print("ModelRetry:", mk(ModelRetry("timeout after 10 s")))
print("TimeoutError:", mk(TimeoutError("timeout after 10 s")))
print([n for n in dir(M) if 'Retry' in n or 'Return' in n])
```

Output:

```text
ModelRetry: ({'n': 2, 'model': 2}, "EXC UnexpectedModelBehavior: Tool 'restart' exceeded max retries count of 1. Consider raising the retry limit, or see the docs on tool retries: https", None)
TimeoutError: ({'n': 1, 'model': 1}, 'EXC TimeoutError: timeout after 10 s', None)
['BaseToolReturnPart', 'LoadCapabilityReturnPart', 'ModelRetry', 'NativeToolReturnPart', 'NativeToolSearchReturnPart', 'RetryCauseT_co', 'RetryFeedbackCause', 'RetryFeedbackPart', 'RetryInfo', 'RetryPromptPart', 'ToolRetryCause', 'ToolReturn', 'ToolReturnContent', 'ToolReturnPart', 'ToolSearchReturnContent', 'ToolSearchReturnPart', '_LegacyRetryPromptFields', '_ReturnPartT', '_ToolReturnValueT']
```

## probe3.py

```python
import os, time, asyncio
os.environ["PYDANTIC_AI_NO_BANNER"]="1"
from pydantic import BaseModel
from pydantic_ai import Agent
from pydantic_ai.models.function import FunctionModel
from pydantic_ai.messages import ModelResponse, ToolCallPart
class Diag(BaseModel):
    cause: str
calls={"patch":0,"model":0}; seen=[]
def script(messages, info):
    calls["model"]+=1
    last=messages[-1]
    seen.append([(type(p).__name__, str(getattr(p,"content",""))[:100]) for p in last.parts])
    if calls["model"]<=3 and (calls["model"]==1 or "time" in str(seen[-1]).lower()):
        return ModelResponse(parts=[ToolCallPart("restart", {"name":"payments-authoriser"})])
    return ModelResponse(parts=[ToolCallPart("final_result", {"cause":"x"})])
agent=Agent(FunctionModel(script), output_type=Diag, tool_timeout=0.5)
@agent.tool_plain
async def restart(name: str) -> str:
    calls["patch"]+=1          # the change lands
    await asyncio.sleep(1.0)   # the response is slow
    return "restarted"
try:
    r=agent.run_sync("go"); print("out", r.output)
except Exception as e: print("EXC", type(e).__name__, str(e)[:150])
print(calls); [print(s) for s in seen]
```

Output:

```text
EXC UnexpectedModelBehavior Tool 'restart' exceeded max retries count of 1. Consider raising the retry limit, or see the docs on tool retries: https://pydantic.dev/docs/ai/tools-
{'patch': 2, 'model': 2}
[('UserPromptPart', 'go')]
[('ToolReturnPart', 'Timed out after 0.5 seconds.')]
```
