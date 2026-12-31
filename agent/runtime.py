"""Đọc runtime.json: mỗi chế độ được dùng tool nào. File sai thì không cho agent chạy."""
import json
from dataclasses import dataclass
from pathlib import Path

ACCESS = ("read", "state", "execute", "write")
# read: chỉ đọc repo | state: chỉ ghi .agent/state.json | execute: chạy code | write: sửa file trong repo
PLAN_ACCESS = ("read", "state")


@dataclass(frozen=True)
class Runtime:
    mode: str
    tools: tuple[str, ...]
    access: dict[str, str]


def load_runtime(path: Path, known_tools: set[str], mode: str | None = None) -> Runtime:
    """`mode` để trống thì dùng default_mode. Ném ValueError nếu cấu hình không hợp lệ."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        access, modes = data["tools"], data["modes"]
        mode = mode or data["default_mode"]
        tools = tuple(modes[mode])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError(f"{path.name} không hợp lệ: {type(exc).__name__}: {exc}") from exc
    for name, kind in access.items():
        if name not in known_tools or kind not in ACCESS:
            raise ValueError(f"{path.name}: tool {name!r} hoặc quyền {kind!r} không tồn tại")
    for name in {tool for group in modes.values() for tool in group}:
        if name not in access:
            raise ValueError(f"{path.name}: tool {name!r} chưa khai báo quyền")
    # Chốt cứng: sửa nhầm cấu hình cũng không mở được quyền ghi cho plan.
    too_strong = [name for name in modes.get("plan", []) if access[name] not in PLAN_ACCESS]
    if too_strong:
        raise ValueError(f"{path.name}: chế độ plan chỉ được đọc, không được có {too_strong}")
    return Runtime(mode, tools, access)
