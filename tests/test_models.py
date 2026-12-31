"""Đọc câu trả lời của nhà cung cấp thành Reply (không gọi mạng)."""
import time

import httpx2
import pytest
from google.genai import errors, types

from agent.models import ClaudeCliModel, GeminiModel, ModelError, ModelTimeout, Reply


def gemini(parts, finish="STOP"):
    return types.GenerateContentResponse.model_validate({
        "candidates": [{"content": {"role": "model", "parts": parts}, "finish_reason": finish}],
        "usage_metadata": {"prompt_token_count": 100, "candidates_token_count": 20, "thoughts_token_count": 5},
    })


CALL = {"function_call": {"name": "read_file", "args": {"path": "a.py"}, "id": "1"}, "thought_signature": b"sig"}


@pytest.mark.parametrize("parts, finish, kind", [
    ([CALL], "STOP", "tools"),
    ([{"text": "xong"}], "STOP", "done"),
    ([], "STOP", "invalid"),
    ([CALL], "MAX_TOKENS", "invalid"),
    ([], "MALFORMED_FUNCTION_CALL", "invalid"),
    ([], "SAFETY", "refused"),
])
def test_gemini_parse(parts, finish, kind):
    reply = GeminiModel.parse(gemini(parts, finish))
    assert (reply.kind, reply.input_tokens, reply.output_tokens) == (kind, 100, 25)


def test_gemini_blocked_prompt():
    assert GeminiModel.parse(types.GenerateContentResponse()).kind == "refused"


def test_gemini_history_keeps_signature_and_call_id():
    reply = GeminiModel.parse(gemini([CALL]))
    contents = GeminiModel.contents([
        {"role": "user", "text": "việc"}, {"role": "assistant", "reply": reply},
        {"role": "tool", "results": [{"id": "1", "name": "read_file", "output": "nội dung"}]},
    ])
    assert [c.role for c in contents] == ["user", "model", "user"]
    assert contents[1].parts[0].thought_signature == b"sig"
    assert contents[2].parts[0].function_response.id == "1"


@pytest.fixture
def model(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    return GeminiModel()


@pytest.mark.parametrize("code, transient", [(400, False), (429, True), (503, True)])
def test_gemini_api_error(model, monkeypatch, code, transient):
    def fail(*_):
        raise errors.APIError(code, {"error": {"message": "lỗi", "status": "X"}})
    monkeypatch.setattr(model, "_request", fail)
    with pytest.raises(ModelError) as info:
        model.ask("", [], [], 5, 100)
    assert info.value.transient is transient


def test_gemini_network_error_is_transient(model, monkeypatch):
    def fail(*_):
        raise httpx2.ConnectError("mất mạng")
    monkeypatch.setattr(model, "_request", fail)
    with pytest.raises(ModelError) as info:
        model.ask("", [], [], 5, 100)
    assert info.value.transient


def test_gemini_deadline(model, monkeypatch):
    monkeypatch.setattr(model, "_request", lambda *_: time.sleep(2))
    with pytest.raises(ModelTimeout):
        model.ask("", [], [], 0.1, 100)


@pytest.mark.parametrize("text, kind", [
    ('{"tools": [{"tool": "run_tests", "args": {}}]}', "tools"),
    ('```json\n{"done": "xong"}\n```', "done"),
    ('{"done": "a"} {"done": "b"}', "invalid"),
    ("", "invalid"),
    ("[]", "invalid"),
])
def test_claude_parse(text, kind):
    usage = {"input_tokens": 2, "cache_creation_input_tokens": 90, "cache_read_input_tokens": 8, "output_tokens": 5}
    reply = ClaudeCliModel.parse({"result": text, "stop_reason": "end_turn", "usage": usage})
    assert (reply.kind, reply.input_tokens, reply.output_tokens) == (kind, 100, 5)


def test_claude_prompt_is_built_from_raw_text():
    reply = Reply("done", raw='{"done": "x"}')
    assert "done" in ClaudeCliModel.prompt([{"role": "user", "text": "a"}, {"role": "assistant", "reply": reply}])
