"""Subagent đọc log: ngữ cảnh riêng, chỉ có tool đọc trên đúng một file log, trả về JSON ngắn đã kiểm tra."""
import json
import re
import time
from dataclasses import dataclass
from pathlib import Path

from agent.models import Model, ModelError, ModelTimeout, ToolCall
from agent.tools import ToolError, spec

MAX_LINES = 60  # số dòng trả về cho mỗi lần tìm hoặc đọc
MAX_WIDTH = 300  # ký tự mỗi dòng

SPECS = {s["name"]: s for s in [
    spec("search_log", "Tìm các dòng khớp biểu thức chính quy, trả về kèm số dòng.", pattern="Ví dụ FAILED|ERROR"),
    spec("read_log", f"Đọc tối đa {MAX_LINES} dòng từ một vị trí.", start={"type": "integer", "description": "Số dòng, tính từ 1"}),
    spec("report", "Trả kết quả cho agent chính và kết thúc.", failures={"type": "array", "items": {
        "type": "object", "required": ["test", "file", "cause", "log_line", "evidence"], "properties": {
            "test": {"type": "string", "description": "Tên test fail"},
            "file": {"type": "string", "description": "File xuất hiện trong log liên quan tới lỗi"},
            "cause": {"type": "string", "description": "Một câu"},
            "log_line": {"type": "integer", "description": "Số dòng log chứng minh"},
            "evidence": {"type": "string", "description": "Chép nguyên văn một đoạn của dòng đó"}}}}),
]}


@dataclass
class SubResult:
    ok: bool
    failures: list[dict]
    detail: str
    turns: int
    input_tokens: int
    output_tokens: int
    seconds: float


class LogReader:
    def __init__(self, config: Path, model: Model):
        data = json.loads(config.read_text(encoding="utf-8"))
        self.name, self.system = data["name"], data["system"]
        self.max_turns, self.max_tokens = data["max_turns"], data["max_tokens"]
        self.specs = [SPECS[name] for name in data["tools"]]  # tên lạ thì KeyError ngay khi khởi động
        self.model = model

    def run(self, log: str, timeout: float, token_limit: int) -> SubResult:
        """Không ném lỗi: thất bại thì trả ok=False để agent chính tự dùng phần cuối log."""
        started, deadline = time.monotonic(), time.monotonic() + timeout
        lines = log.splitlines()
        limit = min(self.max_tokens, token_limit)
        tokens_in = tokens_out = turns = 0
        # Ngữ cảnh mới hoàn toàn: không có lịch sử, nhiệm vụ hay code của agent chính.
        history = [{"role": "user", "text": f"Log pytest có {len(lines)} dòng. Tìm mọi test fail và nguyên nhân."}]

        def result(ok, failures, detail):
            return SubResult(ok, failures, detail, turns, tokens_in, tokens_out, round(time.monotonic() - started, 2))

        while turns < self.max_turns and tokens_in + tokens_out < limit:
            turns += 1
            try:
                reply = self.model.ask(self.system, self.specs, history, deadline - time.monotonic(), limit)
            except ModelTimeout:
                return result(False, [], "hết giờ")
            except ModelError as exc:
                return result(False, [], f"lỗi API: {exc}")
            tokens_in += reply.input_tokens
            tokens_out += reply.output_tokens
            history.append({"role": "assistant", "reply": reply})
            if reply.kind != "tools":
                history.append({"role": "user", "text": "Hãy trả kết quả bằng tool report."})
                continue
            results = []
            for call in reply.tool_calls:
                try:
                    if call.name == "report" and "report" in {s["name"] for s in self.specs}:
                        return result(True, check_report(call.args, lines), "đã trả báo cáo")
                    output = self._read(call, lines)
                except ToolError as exc:
                    output = f"LỖI: {exc}"
                results.append({"id": call.id, "name": call.name, "output": output})
            history.append({"role": "tool", "results": results})
        return result(False, [], "hết lượt hoặc hết token")

    def _read(self, call: ToolCall, lines: list[str]) -> str:
        if call.name not in {s["name"] for s in self.specs}:
            raise ToolError(f"Không có tool {call.name!r}")
        if call.name == "read_log":
            start = call.args.get("start")
            if not isinstance(start, int) or not 1 <= start <= len(lines):
                raise ToolError(f"start phải từ 1 đến {len(lines)}")
            found = list(enumerate(lines, 1))[start - 1:start - 1 + MAX_LINES]
            total = len(found)
        else:
            try:
                pattern = re.compile(call.args.get("pattern") or "")
            except (re.error, TypeError) as exc:
                raise ToolError(f"pattern không hợp lệ: {exc}") from exc
            matches = [(n, line) for n, line in enumerate(lines, 1) if pattern.search(line)]
            found, total = matches[:MAX_LINES], len(matches)
        text = "\n".join(f"{n}: {line[:MAX_WIDTH]}" for n, line in found)
        return f"{total} dòng, hiện {len(found)}:\n{text}"


def check_report(args: dict, lines: list[str]) -> list[dict]:
    """Lớp cứng: đủ trường, và bằng chứng phải có thật ở đúng dòng log đã nêu."""
    failures = args.get("failures")
    if not isinstance(failures, list) or not 1 <= len(failures) <= 20:
        raise ToolError("failures phải là danh sách 1 đến 20 mục")
    checked = []
    for item in failures:
        try:
            row = {key: str(item[key])[:MAX_WIDTH] for key in ("test", "file", "cause", "evidence")}
            number = int(item["log_line"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ToolError(f"Mục thiếu hoặc sai trường: {exc}") from exc
        if not 1 <= number <= len(lines) or not row["evidence"].strip() or row["evidence"].strip() not in lines[number - 1]:
            raise ToolError(f"evidence không khớp nguyên văn dòng {number} của log")
        checked.append({**row, "log_line": number})
    return checked
