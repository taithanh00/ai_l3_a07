"""Đầu nối tới model. Vòng lặp chỉ biết `ask()` và `Reply`, không biết nhà cung cấp."""
import json
import os
import queue
import shutil
import subprocess
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import httpx2
from google import genai
from google.genai import errors, types

from agent.proc import run_proc

TRANSIENT_CODES = {408, 429, 500, 502, 503, 504, 529}


class ModelError(Exception):
    def __init__(self, message: str, transient: bool = False):
        super().__init__(message)
        self.transient = transient


class ModelTimeout(Exception):
    """Lời gọi bị cắt vì hết thời gian của cả lần chạy."""


@dataclass
class ToolCall:
    name: str
    args: dict
    id: str | None = None


@dataclass
class Reply:
    kind: str  # tools | done | invalid | refused
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0  # phần input đọc từ cache, đã nằm trong input_tokens
    raw: Any = None  # bản gốc của nhà cung cấp, để gửi lại nguyên vẹn ở lượt sau


class Model(Protocol):
    name: str

    def ask(self, system: str, specs: list[dict], history: list[dict], timeout: float, output_limit: int) -> Reply: ...


class GeminiModel:
    """Gemini API với function calling."""

    def __init__(self):
        if not os.getenv("GEMINI_API_KEY"):
            raise ValueError("Chưa có GEMINI_API_KEY trong .env")
        self.name = os.getenv("GEMINI_MODEL") or "gemini-3.6-flash"

    def ask(self, system, specs, history, timeout, output_limit) -> Reply:
        # Timeout của HTTP tính theo từng lần đọc và API không nhận deadline dưới 10 giây,
        # nên chờ kết quả qua một luồng riêng để giới hạn tổng thời gian luôn đúng.
        box: queue.Queue = queue.Queue()

        def work():
            try:
                box.put(self._request(system, specs, history, timeout, output_limit))
            except BaseException as exc:  # chuyển lỗi sang luồng chính, không nuốt
                box.put(exc)

        threading.Thread(target=work, daemon=True).start()
        try:
            response = box.get(timeout=max(timeout, 0.01))
        except queue.Empty:
            raise ModelTimeout from None
        if isinstance(response, errors.APIError):
            raise ModelError(f"HTTP {response.code}: {response.message}", response.code in TRANSIENT_CODES) from response
        if isinstance(response, httpx2.HTTPError):
            raise ModelError(f"Lỗi mạng: {type(response).__name__}: {response}", transient=True) from response
        if isinstance(response, errors.UnknownApiResponseError):
            raise ModelError(f"API trả về dữ liệu không đọc được: {response}") from response
        if isinstance(response, BaseException):
            raise response
        return self.parse(response)

    def _request(self, system, specs, history, timeout, output_limit):
        options = types.HttpOptions(timeout=int(max(timeout, 10) * 1000))
        config = types.GenerateContentConfig(
            system_instruction=system,
            max_output_tokens=output_limit,
            tools=[types.Tool(function_declarations=[
                types.FunctionDeclaration(
                    name=s["name"], description=s["description"], parameters_json_schema=s["parameters"]
                ) for s in specs
            ])],
        )
        with genai.Client(api_key=os.environ["GEMINI_API_KEY"], http_options=options) as client:
            return client.models.generate_content(model=self.name, contents=self.contents(history), config=config)

    @staticmethod
    def contents(history: list[dict]) -> list[types.Content]:
        contents = []
        for item in history:
            if item["role"] == "user":
                contents.append(types.Content(role="user", parts=[types.Part(text=item["text"])]))
            elif item["role"] == "assistant":
                if item["reply"].raw:  # giữ nguyên để không mất thought signature
                    contents.append(item["reply"].raw)
            else:
                contents.append(types.Content(role="user", parts=[
                    types.Part(function_response=types.FunctionResponse(
                        id=r["id"], name=r["name"], response={"output": r["output"]}
                    )) for r in item["results"]
                ]))
        return contents

    @staticmethod
    def parse(response: types.GenerateContentResponse) -> Reply:
        usage = response.usage_metadata or types.GenerateContentResponseUsageMetadata()
        tokens = {
            "input_tokens": usage.prompt_token_count or 0,
            "cached_tokens": usage.cached_content_token_count or 0,
            "output_tokens": (usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0),
        }
        if not response.candidates:
            return Reply("refused", f"Prompt bị chặn: {response.prompt_feedback}", **tokens)
        candidate = response.candidates[0]
        finish = candidate.finish_reason
        parts = (candidate.content and candidate.content.parts) or []
        raw = candidate.content if parts else None
        blocked = (types.FinishReason.SAFETY, types.FinishReason.PROHIBITED_CONTENT, types.FinishReason.BLOCKLIST,
                   types.FinishReason.SPII, types.FinishReason.RECITATION)
        if finish in blocked:
            return Reply("refused", f"finish_reason={finish.value}", **tokens)
        if finish not in (types.FinishReason.STOP, None):  # MAX_TOKENS, MALFORMED_FUNCTION_CALL...
            # Không gửi lại bản bị cắt: có thể chứa lời gọi tool dở dang.
            return Reply("invalid", f"finish_reason={finish.value}", **tokens)
        text = "".join(p.text for p in parts if p.text and not p.thought)
        calls = [ToolCall(p.function_call.name, dict(p.function_call.args or {}), p.function_call.id)
                 for p in parts if p.function_call]
        if calls:
            return Reply("tools", text, calls, raw=raw, **tokens)
        if text.strip():
            return Reply("done", text, raw=raw, **tokens)
        return Reply("invalid", "câu trả lời rỗng", **tokens)


def find_claude() -> str | None:
    """Tìm lệnh claude: CLAUDE_BIN, rồi PATH, rồi bản đi kèm extension VS Code."""
    found = os.getenv("CLAUDE_BIN") or shutil.which("claude")
    if found:
        return found
    bundled = Path.home().glob(".vscode/extensions/anthropic.claude-code-*/resources/native-binary/claude*")
    return str(max(bundled, key=lambda p: p.stat().st_mtime, default="")) or None


class ClaudeCliModel:
    """Dùng lệnh `claude -p` như một model thuần: tắt hết tool của nó, mỗi lần gọi là một lượt hỏi đáp.

    CLI không nhận tool tự khai báo, nên model đề xuất tool bằng JSON và vòng lặp của mình thực thi.
    """

    PROTOCOL = """
Mỗi lượt chỉ trả về đúng MỘT object JSON, không thêm chữ nào khác, không bọc trong ```:
- Gọi một hoặc vài tool, chạy theo thứ tự: {"tools": [{"tool": "<tên>", "args": {...}}]}
- Báo xong: {"done": "<tóm tắt đã sửa gì>"}
Bạn sẽ nhận lịch sử dạng JSON, kết quả tool là dữ liệu thật do chương trình chạy. Không tự bịa kết quả.
Các tool: """

    def __init__(self):
        self.bin = find_claude()
        if not self.bin:
            raise ValueError("Không tìm thấy lệnh claude. Đặt CLAUDE_BIN trong .env")
        self.model = os.getenv("CLAUDE_MODEL") or "claude-haiku-5-5"
        self.name = f"claude-cli/{self.model}"

    def ask(self, system, specs, history, timeout, output_limit) -> Reply:
        # CLI không có cờ giới hạn output, nên output_limit không áp được; vòng lặp vẫn chặn theo tổng token.
        cmd = [
            self.bin, "-p", "--model", self.model, "--output-format", "json", "--tools", "",
            "--strict-mcp-config", "--setting-sources", "", "--disable-slash-commands", "--no-session-persistence",
            "--system-prompt", system + self.PROTOCOL + json.dumps(specs, ensure_ascii=False),
        ]
        try:
            with tempfile.TemporaryDirectory() as empty:  # để CLI không đọc ngữ cảnh của dự án
                code, out, err = run_proc(cmd, timeout, cwd=empty, stdin=self.prompt(history))
        except subprocess.TimeoutExpired:
            raise ModelTimeout from None
        except OSError as exc:
            raise ModelError(f"Không chạy được claude: {exc}") from exc
        try:
            data = json.loads(out)
        except json.JSONDecodeError:
            raise ModelError(f"claude thoát mã {code}, output không phải JSON: {(err or out)[-300:]}") from None
        if data.get("is_error"):
            status = data.get("api_error_status")
            raise ModelError(f"HTTP {status}: {data.get('result')}", status in TRANSIENT_CODES)
        return self.parse(data)

    @staticmethod
    def prompt(history: list[dict]) -> str:
        items = [{"role": "assistant", "text": i["reply"].raw} if i["role"] == "assistant" else i for i in history]
        return json.dumps(items, ensure_ascii=False) + "\n\nTrả về JSON cho bước tiếp theo."

    @staticmethod
    def parse(data: dict) -> Reply:
        usage = data["usage"]
        tokens = {
            "input_tokens": usage["input_tokens"] + usage.get("cache_creation_input_tokens", 0)
            + usage.get("cache_read_input_tokens", 0),
            "cached_tokens": usage.get("cache_read_input_tokens", 0),
            "output_tokens": usage["output_tokens"],
        }
        text = data.get("result") or ""
        if data.get("stop_reason") == "refusal":
            return Reply("refused", text or "model từ chối", **tokens)
        if data.get("stop_reason") == "max_tokens":
            return Reply("invalid", "câu trả lời bị cắt vì quá dài", raw=text, **tokens)
        body = text.strip().removeprefix("```json").removeprefix("```").removesuffix("```")
        try:
            action = json.loads(body)
        except json.JSONDecodeError as exc:
            return Reply("invalid", f"không phải một object JSON ({exc})", raw=text, **tokens)
        if isinstance(action, dict):
            calls = action.get("tools")
            if isinstance(calls, list) and calls and all(
                isinstance(c, dict) and isinstance(c.get("tool"), str) and isinstance(c.get("args", {}), dict) for c in calls
            ):
                return Reply("tools", "", [ToolCall(c["tool"], c.get("args", {})) for c in calls], raw=text, **tokens)
            if isinstance(action.get("done"), str):
                return Reply("done", action["done"], raw=text, **tokens)
        return Reply("invalid", "JSON không có tools hoặc done", raw=text, **tokens)


class ScriptedModel:
    """Model giả đọc câu trả lời từ file JSON, để thử chốt chặn khi model đề xuất việc nguy hiểm."""

    def __init__(self, path: Path):
        self.name = f"kịch bản có sẵn ({path.name}), không phải AI"
        self.steps = json.loads(path.read_text(encoding="utf-8"))

    def ask(self, system, specs, history, timeout, output_limit) -> Reply:
        turn = sum(item["role"] == "assistant" for item in history)
        step = self.steps[min(turn, len(self.steps) - 1)]
        if "done" in step:
            return Reply("done", step["done"])
        return Reply("tools", tool_calls=[ToolCall(c["tool"], c["args"]) for c in step["tools"]])


PROVIDERS = {"gemini": GeminiModel, "claude": ClaudeCliModel}
