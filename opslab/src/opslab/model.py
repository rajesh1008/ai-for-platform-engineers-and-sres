"""Model clients. The real client calls the Anthropic Messages API with only the
standard library; the scripted client replays fixed tool requests for tests.

The key comes from the environment (ANTHROPIC_API_KEY) and is never logged.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

API = "https://api.anthropic.com/v1/messages"
# Lab model, configurable (run 12, 10 November 2026): claude-sonnet-4-5 now returns 404 on
# this account, so the default moved to claude-sonnet-5-5. Override with OPSLAB_MODEL.
DEFAULT_MODEL = os.environ.get("OPSLAB_MODEL", "claude-sonnet-5-5")


class AnthropicClient:
    def __init__(self, model: str | None = None, max_tokens: int = 1024):
        self.model = model or DEFAULT_MODEL
        self.max_tokens = max_tokens
        self._key = os.environ.get("ANTHROPIC_API_KEY")
        if not self._key:
            raise RuntimeError("ANTHROPIC_API_KEY is not set; source 00-plan/.anthropic.env")

    def create(self, system: str, messages: list, tools: list) -> dict:
        body = json.dumps({"model": self.model, "max_tokens": self.max_tokens,
                           "system": system, "messages": messages, "tools": tools}).encode()
        req = urllib.request.Request(API, data=body, method="POST", headers={
            "x-api-key": self._key, "anthropic-version": "2023-06-01",
            "content-type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:   # surface the API's error body (never contains the key)
            raise RuntimeError(f"API {e.code}: {e.read()[:500]!r}") from None


class ScriptedClient:
    """Returns a fixed sequence of responses; used by tests and failure injections."""
    model = "scripted"

    def __init__(self, steps: list[dict]):
        self.steps = list(steps)

    def create(self, system, messages, tools) -> dict:
        step = self.steps.pop(0)
        if "tool" in step:
            return {"stop_reason": "tool_use", "usage": {"input_tokens": 0, "output_tokens": 0},
                    "content": [{"type": "tool_use", "id": f"t{len(self.steps)}",
                                 "name": step["tool"], "input": step["input"]}]}
        return {"stop_reason": "end_turn", "usage": {"input_tokens": 0, "output_tokens": 0},
                "content": [{"type": "text", "text": step["text"]}]}


# Gemini client (added 16 November 2026 for the Chapter 11 cross-model runs). It takes the
# same arguments as AnthropicClient.create and returns an Anthropic-shaped response, so a lab
# can swap clients without changing prompts, tool schemas or graders. Only the features the
# labs use are translated: a system prompt, user/assistant text, tool calls and tool results.
# The key comes from GEMINI_API_KEY (source 00-plan/.gemini.env) and is never logged.
GEMINI_API = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
GEMINI_DEFAULT_MODEL = os.environ.get("OPSLAB_GEMINI_MODEL", "gemini-3-flash-preview")


def _to_gemini_contents(messages: list) -> list:
    out, names = [], {}
    for m in messages:
        role = "model" if m["role"] == "assistant" else "user"
        content = m["content"]
        if isinstance(content, str):
            out.append({"role": role, "parts": [{"text": content}]})
            continue
        parts = []
        for b in content:
            if b["type"] == "text":
                parts.append({"text": b["text"]})
            elif b["type"] == "tool_use":
                names[b["id"]] = b["name"]
                part = {"functionCall": {"name": b["name"], "args": b["input"]}}
                if b.get("_thought_signature"):
                    part["thoughtSignature"] = b["_thought_signature"]
                parts.append(part)
            elif b["type"] == "tool_result":
                c = b.get("content")
                if isinstance(c, list):
                    c = "".join(x.get("text", "") for x in c)
                parts.append({"functionResponse": {"name": names.get(b["tool_use_id"], "tool"),
                                                   "response": {"result": c}}})
        out.append({"role": role, "parts": parts})
    return out


class GeminiClient:
    def __init__(self, model: str | None = None, max_tokens: int = 1024, force_tool: bool = False):
        self.model = model or GEMINI_DEFAULT_MODEL
        self.max_tokens = max_tokens
        self.force_tool = force_tool
        self.last_model_version = None
        self._key = os.environ.get("GEMINI_API_KEY")
        if not self._key:
            raise RuntimeError("GEMINI_API_KEY is not set; source 00-plan/.gemini.env")

    def create(self, system: str, messages: list, tools: list) -> dict:
        body = {"systemInstruction": {"parts": [{"text": system}]},
                "contents": _to_gemini_contents(messages),
                "generationConfig": {"temperature": 0, "maxOutputTokens": max(self.max_tokens, 4096)}}
        if tools:
            body["tools"] = [{"functionDeclarations": [
                {"name": t["name"], "description": t.get("description", ""),
                 "parametersJsonSchema": t["input_schema"]} for t in tools]}]
            if self.force_tool:
                body["toolConfig"] = {"functionCallingConfig": {"mode": "ANY"}}
        req = urllib.request.Request(GEMINI_API.format(model=self.model),
                                     data=json.dumps(body).encode(), method="POST",
                                     headers={"x-goog-api-key": self._key,
                                              "content-type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                d = json.loads(r.read())
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"API {e.code}: {e.read()[:500]!r}") from None
        self.last_model_version = d.get("modelVersion")
        cand = (d.get("candidates") or [{}])[0]
        content, i = [], 0
        for p in (cand.get("content") or {}).get("parts", []):
            if p.get("thought"):
                continue
            if "functionCall" in p:
                fc = p["functionCall"]
                blk = {"type": "tool_use", "id": f"g{i}", "name": fc["name"], "input": fc.get("args", {})}
                if p.get("thoughtSignature"):
                    blk["_thought_signature"] = p["thoughtSignature"]
                content.append(blk)
                i += 1
            elif "text" in p:
                content.append({"type": "text", "text": p["text"]})
        um = d.get("usageMetadata", {})
        return {"stop_reason": "tool_use" if any(b["type"] == "tool_use" for b in content) else "end_turn",
                "model": d.get("modelVersion"), "finish_reason": cand.get("finishReason"),
                "usage": {"input_tokens": um.get("promptTokenCount", 0),
                          "output_tokens": um.get("candidatesTokenCount", 0) + um.get("thoughtsTokenCount", 0)},
                "content": content}


# Local OpenAI-compatible client (added 16 November 2026, 23:30 IST, after Raj asked for the
# pending live steps to finish on a small local model). It talks to a llama.cpp `llama-server`
# (or any server with the OpenAI /v1/chat/completions shape) running on the same machine, takes
# the same arguments as AnthropicClient.create and returns an Anthropic-shaped response, so the
# prompts, tool schemas and graders stay byte-identical. No key is needed or sent.
LOCAL_URL = os.environ.get("OPSLAB_LOCAL_URL", "http://127.0.0.1:8088/v1/chat/completions")
LOCAL_DEFAULT_MODEL = os.environ.get("OPSLAB_LOCAL_MODEL", "Qwen3-4B-Instruct-2507-Q4_K_M")


def _to_openai_messages(system: str, messages: list) -> list:
    out = [{"role": "system", "content": system}] if system else []
    for m in messages:
        content = m["content"]
        if isinstance(content, str):
            out.append({"role": m["role"], "content": content})
            continue
        texts, calls, results = [], [], []
        for b in content:
            if b["type"] == "text":
                texts.append(b["text"])
            elif b["type"] == "tool_use":
                calls.append({"id": b["id"], "type": "function",
                              "function": {"name": b["name"], "arguments": json.dumps(b["input"])}})
            elif b["type"] == "tool_result":
                c = b.get("content")
                if isinstance(c, list):
                    c = "".join(x.get("text", "") for x in c)
                results.append({"role": "tool", "tool_call_id": b["tool_use_id"],
                                "content": c if isinstance(c, str) else json.dumps(c)})
        if m["role"] == "assistant":
            msg = {"role": "assistant", "content": "\n".join(texts) or None}
            if calls:
                msg["tool_calls"] = calls
            out.append(msg)
        else:
            out.extend(results)
            if texts:
                out.append({"role": "user", "content": "\n".join(texts)})
    return out


class LocalOpenAIClient:
    def __init__(self, model: str | None = None, max_tokens: int = 1024, url: str | None = None):
        self.model = model or LOCAL_DEFAULT_MODEL
        self.max_tokens = max_tokens
        self.url = url or LOCAL_URL

    def create(self, system: str, messages: list, tools: list) -> dict:
        body = {"model": self.model, "messages": _to_openai_messages(system, messages),
                "temperature": 0, "seed": 2026, "max_tokens": self.max_tokens}
        if tools:
            body["tools"] = [{"type": "function", "function": {
                "name": t["name"], "description": t.get("description", ""),
                "parameters": t["input_schema"]}} for t in tools]
        req = urllib.request.Request(self.url, data=json.dumps(body).encode(), method="POST",
                                     headers={"content-type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=float(os.environ.get("OPSLAB_LOCAL_TIMEOUT", "900"))) as r:
                d = json.loads(r.read())
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"API {e.code}: {e.read()[:500]!r}") from None
        ch = (d.get("choices") or [{}])[0]
        msg = ch.get("message") or {}
        content = []
        if msg.get("content"):
            content.append({"type": "text", "text": msg["content"]})
        for i, tc in enumerate(msg.get("tool_calls") or []):
            fn = tc.get("function") or {}
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {"_unparsed_arguments": (fn.get("arguments") or "")[:500]}
            if not isinstance(args, dict):
                args = {"_value": args}
            content.append({"type": "tool_use", "id": tc.get("id") or f"l{i}", "name": fn.get("name"), "input": args})
        u = d.get("usage") or {}
        return {"stop_reason": "tool_use" if any(b["type"] == "tool_use" for b in content) else "end_turn",
                "model": self.model, "finish_reason": ch.get("finish_reason"),
                "usage": {"input_tokens": u.get("prompt_tokens", 0), "output_tokens": u.get("completion_tokens", 0)},
                "content": content}
