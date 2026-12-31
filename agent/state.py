"""Trạng thái của agent nằm ngoài lịch sử chat: ghi và đọc `.agent/state.json` trong repo làm việc."""
import hashlib
import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

VERSION = 1
STATUSES = ("pending", "done", "failed")
MAX_NOTE = 300  # ký tự: file này chỉ giữ kết luận, không giữ log


class StateError(Exception):
    """File trạng thái thiếu, hỏng hoặc không khớp repo. Không được đoán để chạy tiếp."""


@dataclass
class Step:
    id: int
    title: str
    status: str = "pending"
    note: str = ""


@dataclass
class State:
    goal: str
    base_commit: str
    steps: list[Step] = field(default_factory=list)
    decisions: list[str] = field(default_factory=list)
    failed_attempts: list[str] = field(default_factory=list)
    edited_files: list[str] = field(default_factory=list)
    workspace: str = ""  # dấu vân tay của `git diff` lúc lưu
    runs: int = 1
    status: str = "running"  # running | completed

    def pending(self) -> list[Step]:
        return [step for step in self.steps if step.status != "done"]


def _checksum(body: dict) -> str:
    return hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


class StateFile:
    def __init__(self, repo: Path):
        self.path = repo / ".agent" / "state.json"

    def exists(self) -> bool:
        return self.path.exists()

    def save(self, state: State) -> None:
        """Ghi ra file tạm rồi đổi tên: bị ngắt giữa chừng thì bản cũ vẫn còn nguyên."""
        self.path.parent.mkdir(exist_ok=True)
        (self.path.parent / ".gitignore").write_text("*\n", encoding="utf-8")  # không lẫn vào git diff
        body = asdict(state)
        temp = self.path.with_suffix(".tmp")
        with temp.open("w", encoding="utf-8", newline="\n") as file:
            json.dump({"version": VERSION, "checksum": _checksum(body), "state": body}, file, ensure_ascii=False, indent=2)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp, self.path)

    def load(self) -> State:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise StateError(f"Chưa có {self.path}, không có gì để chạy tiếp") from None
        except (OSError, ValueError) as exc:
            raise StateError(f"Không đọc được file trạng thái: {exc}") from exc
        if not isinstance(data, dict) or data.get("version") != VERSION or not isinstance(data.get("state"), dict):
            raise StateError("File trạng thái sai cấu trúc hoặc sai phiên bản")
        body = data["state"]
        if data.get("checksum") != _checksum(body):
            raise StateError("Checksum không khớp: file trạng thái đã bị sửa hoặc hỏng")
        try:
            state = State(**{**body, "steps": [Step(**step) for step in body["steps"]]})
        except (KeyError, TypeError) as exc:
            raise StateError(f"File trạng thái thiếu hoặc thừa trường: {exc}") from exc
        if [s.id for s in state.steps] != list(range(1, len(state.steps) + 1)):
            raise StateError("Danh sách bước không hợp lệ")
        if any(step.status not in STATUSES for step in state.steps):
            raise StateError("Có bước mang trạng thái lạ")
        return state
