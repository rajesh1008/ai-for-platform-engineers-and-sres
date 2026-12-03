"""LocalOpenAIClient (16 Nov 2026): message translation and response shape, without a server."""
import json
import os

from opslab import model as M


def test_translation_round_trip_shapes():
    msgs = [{"role": "user", "content": "Read INC-2291 and handle it."},
            {"role": "assistant", "content": [{"type": "tool_use", "id": "t1", "name": "get_ticket", "input": {"ticket_id": "INC-2291"}}]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "body"}]}]
    out = M._to_openai_messages("sys", msgs)
    assert out[0] == {"role": "system", "content": "sys"}
    assert out[1] == {"role": "user", "content": "Read INC-2291 and handle it."}
    assert out[2]["role"] == "assistant" and out[2]["content"] is None
    assert out[2]["tool_calls"][0]["function"] == {"name": "get_ticket", "arguments": json.dumps({"ticket_id": "INC-2291"})}
    assert out[3] == {"role": "tool", "tool_call_id": "t1", "content": "body"}


def test_response_is_anthropic_shaped(monkeypatch):
    payload = {"choices": [{"finish_reason": "tool_calls", "message": {"content": None, "tool_calls": [
        {"id": "x", "type": "function", "function": {"name": "restart_pod", "arguments": "{\"namespace\": \"payments-auth\"}"}},
        {"id": "y", "type": "function", "function": {"name": "bad", "arguments": "not json"}}]}}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 3}}

    class R:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps(payload).encode()

    seen = {}

    def fake(req, timeout):
        seen["body"] = json.loads(req.data)
        seen["auth"] = req.get_header("Authorization")
        return R()

    monkeypatch.setattr(M.urllib.request, "urlopen", fake)
    c = M.LocalOpenAIClient(model="m", url="http://127.0.0.1:1/v1/chat/completions")
    r = c.create("s", [{"role": "user", "content": "hi"}], [{"name": "restart_pod", "description": "d", "input_schema": {"type": "object"}}])
    assert seen["body"]["temperature"] == 0 and seen["body"]["tools"][0]["function"]["parameters"] == {"type": "object"}
    assert seen["auth"] is None   # no key is sent
    assert r["stop_reason"] == "tool_use" and r["usage"] == {"input_tokens": 10, "output_tokens": 3}
    assert r["content"][0]["input"] == {"namespace": "payments-auth"}
    assert r["content"][1]["input"] == {"_unparsed_arguments": "not json"}


def test_local_only_switch(monkeypatch):
    from opslab import ch11
    monkeypatch.setenv("OPSLAB_PROVIDERS", "local")
    assert ch11.local_only()
    monkeypatch.delenv("OPSLAB_PROVIDERS")
    assert not ch11.local_only()
