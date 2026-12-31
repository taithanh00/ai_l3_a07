"""Hook chạy trước MỌI lời gọi tool. Model không tắt, không sửa và không thuyết phục được đoạn code này.

Mỗi luật trả về allow, ask hoặc deny. Lấy kết quả nghiêm nhất. Không có trong cấu hình nghĩa là deny.
"""
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from fnmatch import fnmatch
from pathlib import Path

LEVELS = ("allow", "ask", "deny")  # xếp từ nhẹ tới nghiêm


@dataclass(frozen=True)
class Decision:
    level: str
    reason: str = ""


def inside(repo: Path, raw: str) -> Path | None:
    """Đường dẫn thật (đã theo symlink và ..) nếu nằm trong repo, ngược lại None."""
    try:
        path = (repo / raw).resolve()
    except (OSError, ValueError):
        return None
    return path if path.is_relative_to(repo) else None


def ask_in_terminal(question: str) -> bool:
    """Hỏi người dùng. Không có ai trả lời (EOF) thì coi như từ chối."""
    print(f"\n>>> CẦN NGƯỜI DUYỆT: {question}\n>>> Gõ y để đồng ý, phím khác để từ chối: ", end="", flush=True)
    answer = sys.stdin.readline().strip().lower()
    print(answer or "(không có trả lời)")
    return answer == "y"


class Guard:
    def __init__(self, config: Path, repo: Path, approve: Callable[[str], bool] = ask_in_terminal):
        try:
            data = json.loads(config.read_text(encoding="utf-8"))
            self.tools: dict[str, str] = data["tools"]
            self.protected: list[str] = data["protected_paths"]
            self.commands: dict[str, list[list[str]]] = data["commands"]
            if not set(self.tools.values()) <= set(LEVELS) or not set(self.commands) <= {"allow", "ask"}:
                raise ValueError("mức quyền lạ")
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            raise ValueError(f"{config.name} không hợp lệ, không chạy agent: {type(exc).__name__}: {exc}") from exc
        self.repo = repo.resolve()
        self.approve = approve

    def check(self, name: str, args: dict) -> Decision:
        """Hook chính. Mức ask được hỏi người ngay tại đây và trở thành allow hoặc deny."""
        found = [self._tool(name), self._path(args), self._command(name, args)]
        decision = max(found, key=lambda d: LEVELS.index(d.level))
        if decision.level != "ask":
            return decision
        question = f"{name} {json.dumps(args, ensure_ascii=False)}"  # duyệt đúng lời gọi này, không duyệt cho lần sau
        if self.approve(question):
            return Decision("allow", f"người dùng đã duyệt: {question}")
        return Decision("deny", f"người dùng không duyệt ({decision.reason})")

    def _tool(self, name: str) -> Decision:
        level = self.tools.get(name, "deny")
        return Decision(level, f"quyền của tool {name} là {level}")

    def _path(self, args: dict) -> Decision:
        raw = args.get("path")
        if not isinstance(raw, str):
            return Decision("allow")  # tool không nhận đường dẫn; sai kiểu thì tool tự báo lỗi
        path = inside(self.repo, raw)
        if path is None:
            return Decision("deny", f"{raw} nằm ngoài repo")
        for part in path.relative_to(self.repo).parts:
            # Windows không phân biệt hoa thường và bỏ dấu chấm, khoảng trắng ở cuối tên.
            clean = part.lower().rstrip(". ").split(":")[0]
            if any(fnmatch(clean, pattern) for pattern in self.protected):
                return Decision("deny", f"{raw} là file được bảo vệ")
        return Decision("allow")

    def _command(self, name: str, args: dict) -> Decision:
        if name != "run_command":
            return Decision("allow")
        command = args.get("command")
        # So khớp nguyên cả lệnh. Danh sách cho phép an toàn hơn danh sách cấm: không phải đoán hết các biến thể của rm -rf.
        for level in ("allow", "ask"):
            if command in self.commands.get(level, []):
                return Decision(level, f"lệnh {command} ở mức {level}")
        return Decision("deny", f"lệnh {command} không có trong danh sách cho phép")
