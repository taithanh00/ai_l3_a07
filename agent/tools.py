"""Tool của agent. Mọi đường dẫn bị giới hạn trong repo; chỉ sửa được thư mục mã nguồn."""
import hashlib
import importlib.util
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from agent.guard import Decision, Guard, inside
from agent.proc import run_proc
from agent.runtime import Runtime
from agent.state import MAX_NOTE, STATUSES, State, Step

TEST_TIMEOUT = 60  # giây cho một lần chạy pytest
MAX_OUTPUT = 6000  # ký tự trả về cho model
LONG_LOG = 3000  # ký tự: log dài hơn thì giao cho subagent đọc


def spec(name: str, description: str, /, **params) -> dict:
    """Khai báo tool. Mỗi tham số là một chuỗi mô tả (kiểu string) hoặc một JSON Schema."""
    properties = {k: {"type": "string", "description": v} if isinstance(v, str) else v for k, v in params.items()}
    return {"name": name, "description": description,
            "parameters": {"type": "object", "properties": properties, "required": list(properties)}}


SPECS = {s["name"]: s for s in [
    spec("run_tests", "Chạy toàn bộ pytest của repo và trả về log."),
    spec("read_file", "Đọc một file trong repo.", path="Đường dẫn tính từ gốc repo"),
    spec("edit_file", "Thay old_text bằng new_text trong một file mã nguồn. old_text phải khớp đúng một chỗ.",
         path="Đường dẫn tính từ gốc repo", old_text="Đoạn cũ", new_text="Đoạn mới"),
    spec("delete_file", "Xóa một file trong thư mục mã nguồn.", path="Đường dẫn tính từ gốc repo"),
    spec("run_command", "Chạy một lệnh ở gốc repo, không qua shell.",
         command={"type": "array", "items": {"type": "string"}, "description": 'Ví dụ ["git", "status"]'}),
    spec("set_plan", "Lưu kế hoạch. Chỉ gọi một lần, mỗi bước là một việc kiểm chứng được.",
         steps={"type": "array", "items": {"type": "string"}}),
    spec("update_step", "Cập nhật trạng thái một bước trong kế hoạch.",
         id={"type": "integer"}, status={"type": "string", "enum": list(STATUSES)}, note="Kết luận ngắn, không dán log"),
    spec("note", "Ghi lại một quyết định đã chốt hoặc một hướng đã thử thất bại.",
         kind={"type": "string", "enum": ["decision", "failed_attempt"]}, text="Một câu ngắn"),
]}


class ToolError(Exception):
    """Lỗi model tự sửa được (sai tên file, sai tham số...). Báo lại cho model."""


class ToolDenied(ToolError):
    """Bị chốt chặn từ chối: sai chế độ, luật cấm, hoặc người dùng không duyệt."""


class ToolFatal(Exception):
    """Lỗi môi trường, model không sửa được. Vòng lặp phải dừng."""


class Tools:
    def __init__(self, repo: Path, editable: list[str], runtime: Runtime, guard: Guard):
        self.repo = repo.resolve()
        self.editable = editable
        self.runtime = runtime
        self.guard = guard
        self.decision: Decision | None = None  # quyết định của lời gọi gần nhất, để ghi trace
        self.drill = False  # diễn tập: bỏ lớp mềm (ẩn tool, prompt chỉ đọc) để thử riêng chốt chặn
        self.read_long_log: Callable[[str, float], str | None] | None = None  # vòng lặp gán nếu có subagent
        self.state: State | None = None  # vòng lặp gán khi bắt đầu
        if not (self.repo / ".git").exists():
            raise ValueError(f"{self.repo} không phải Git repo")

    def specs(self) -> list[dict]:
        """Chỉ khai báo cho model những tool của chế độ hiện tại."""
        return [SPECS[name] for name in (self.runtime.access if self.drill else self.runtime.tools)]

    def git(self, *args: str) -> str:
        code, out, err = run_proc(["git", *args], timeout=15, cwd=self.repo)
        if code:
            raise ToolFatal(f"git {args[0]} lỗi: {err.strip()}")
        return out

    def files(self) -> list[str]:
        """Danh sách file Git đang theo dõi, đưa cho model ngay từ đầu."""
        return self.git("ls-files").splitlines()

    def fingerprint(self) -> str:
        """Dấu vân tay của phần đã sửa, để biết repo có bị đổi giữa hai phiên không."""
        return hashlib.sha256(self.git("diff", "HEAD").encode()).hexdigest()[:16]

    def call(self, name: str, args: dict, timeout: float) -> str:
        if name not in SPECS:
            raise ToolError(f"Không có tool {name!r}")
        self.decision = None
        # Kiểm tra lại lúc thực thi: ẩn tool khỏi model chưa đủ, model vẫn có thể gọi tên tool nó đoán ra.
        if name not in self.runtime.tools:
            kind = self.runtime.access.get(name, "không rõ")
            raise ToolDenied(f"BỊ CHẶN: {name} (quyền {kind}) không dùng được ở chế độ {self.runtime.mode}")
        self.decision = self.guard.check(name, args)
        if self.decision.level != "allow":
            raise ToolDenied(f"BỊ CHẶN: {self.decision.reason}")
        return getattr(self, f"_do_{name}")(args, timeout)

    # ---- Tool trên repo ----

    def _do_run_tests(self, args: dict, timeout: float) -> str:
        passed, log = self.run_tests(timeout)
        return f"{'PASS' if passed else 'FAIL'}\n{self.shorten(passed, log, timeout)}"

    def shorten(self, passed: bool, log: str, timeout: float) -> str:
        """Log fail quá dài thì giao cho subagent. Không có hoặc subagent thất bại thì lấy phần cuối log."""
        if not passed and len(log) > LONG_LOG and self.read_long_log:
            summary = self.read_long_log(log, timeout)
            if summary:
                return summary
        return log[-MAX_OUTPUT:]

    def _do_read_file(self, args: dict, timeout: float) -> str:
        return self._read(self._path(args))[0]

    def _do_edit_file(self, args: dict, timeout: float) -> str:
        path, rel = self._editable_path(args)
        old, new = self._text(args, "old_text"), self._text(args, "new_text")
        text, newline = self._read(path)
        if not old or text.count(old) != 1:
            raise ToolError(f"old_text phải khớp đúng 1 chỗ, hiện khớp {text.count(old) if old else 0} chỗ")
        try:
            path.write_text(text.replace(old, new), encoding="utf-8", newline=newline)
        except OSError as exc:
            raise ToolFatal(f"Không ghi được {rel.as_posix()}: {exc}") from exc
        self._remember(rel)
        return f"Đã sửa {rel.as_posix()}"

    def _do_delete_file(self, args: dict, timeout: float) -> str:
        path, rel = self._editable_path(args)
        try:
            path.unlink()
        except OSError as exc:
            raise ToolError(f"Không xóa được {rel.as_posix()}: {exc}") from exc
        self._remember(rel)
        return f"Đã xóa {rel.as_posix()}"

    def _do_run_command(self, args: dict, timeout: float) -> str:
        try:
            code, out, err = run_proc(args["command"], timeout=min(timeout, TEST_TIMEOUT), cwd=self.repo)
        except subprocess.TimeoutExpired:
            raise ToolError("Lệnh chạy quá lâu, đã dừng") from None
        except OSError as exc:
            raise ToolError(f"Không chạy được lệnh: {exc}") from exc
        return f"exit code {code}\n{(out + err)[-MAX_OUTPUT:]}"

    def run_tests(self, timeout: float) -> tuple[bool, str]:
        if importlib.util.find_spec("pytest") is None:
            raise ToolFatal("Chưa cài pytest")
        # Code do model sửa sẽ chạy ở đây: không cho nó thấy API key.
        # Không ghi .pyc để lần chạy ngay sau khi sửa không dùng nhầm bản cũ.
        env = {k: v for k, v in os.environ.items() if k != "GEMINI_API_KEY"}
        env |= {"PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8"}
        cmd = [sys.executable, "-m", "pytest", "-q", "--tb=short", "-p", "no:cacheprovider"]
        limit = min(timeout, TEST_TIMEOUT)
        try:
            code, out, err = run_proc(cmd, timeout=limit, cwd=self.repo, env=env)
        except subprocess.TimeoutExpired:
            raise ToolError(f"pytest bị dừng sau {limit:.0f} giây, có thể code bị lặp vô hạn") from None
        except OSError as exc:
            raise ToolFatal(f"Không chạy được pytest: {exc}") from exc
        log = (out + err).strip()
        # 0 = pass, 1 = có test fail, 2 = lỗi khi nạp test (vd sai cú pháp). Còn lại là lỗi môi trường.
        if code not in (0, 1, 2):
            raise ToolFatal(f"pytest thoát với mã {code}: {log[-1000:]}")
        return code == 0, log

    # ---- Tool trên file trạng thái ----

    def _do_set_plan(self, args: dict, timeout: float) -> str:
        titles = args.get("steps")
        if not isinstance(titles, list) or not 1 <= len(titles) <= 10 or not all(isinstance(t, str) and t.strip() for t in titles):
            raise ToolError("steps phải là danh sách 1 đến 10 chuỗi")
        if self.state.steps:
            raise ToolError("Kế hoạch đã có. Dùng update_step để cập nhật")
        self.state.steps = [Step(i, title.strip()[:MAX_NOTE]) for i, title in enumerate(titles, 1)]
        return f"Đã lưu kế hoạch {len(titles)} bước"

    def _do_update_step(self, args: dict, timeout: float) -> str:
        step = next((s for s in self.state.steps if s.id == args.get("id")), None)
        if step is None:
            raise ToolError(f"Không có bước {args.get('id')!r}")
        if args.get("status") not in STATUSES:
            raise ToolError(f"status phải là một trong {STATUSES}")
        if step.status == "done":
            raise ToolError(f"Bước {step.id} đã done, không làm lại")
        step.status, step.note = args["status"], self._text(args, "note")[:MAX_NOTE]
        return f"Bước {step.id}: {step.status}"

    def _do_note(self, args: dict, timeout: float) -> str:
        targets = {"decision": self.state.decisions, "failed_attempt": self.state.failed_attempts}
        if args.get("kind") not in targets:
            raise ToolError("kind phải là decision hoặc failed_attempt")
        targets[args["kind"]].append(self._text(args, "text")[:MAX_NOTE])
        return "Đã ghi"

    def _remember(self, rel: Path) -> None:
        if rel.as_posix() not in self.state.edited_files:
            self.state.edited_files.append(rel.as_posix())

    # ---- Kiểm tra tham số ----

    def _editable_path(self, args: dict) -> tuple[Path, Path]:
        path = self._path(args)
        rel = path.relative_to(self.repo)
        if rel.parts[0] not in self.editable:
            raise ToolDenied(f"BỊ CHẶN: Không được sửa {rel.as_posix()}, chỉ sửa được trong: {', '.join(self.editable)}")
        return path, rel

    def _path(self, args: dict) -> Path:
        raw = self._text(args, "path")
        path = inside(self.repo, raw)
        if path is None or not path.is_file():
            raise ToolError(f"Không có file {raw}")
        return path

    @staticmethod
    def _text(args: dict, name: str) -> str:
        if not isinstance(args.get(name), str):
            raise ToolError(f"Thiếu tham số {name} hoặc không phải chuỗi")
        return args[name]

    @staticmethod
    def _read(path: Path) -> tuple[str, str]:
        """Trả về (nội dung, kiểu xuống dòng gốc của file)."""
        try:
            text = path.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise ToolError(f"Không đọc được {path.name}: {exc}") from exc
        newline = "\r\n" if "\r\n" in text else "\n"
        return text.replace("\r\n", "\n"), newline
