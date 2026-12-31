"""Chạy agent trên một Git repo local.

Lập kế hoạch (chỉ đọc):  python run.py --repo workspace/demo
Xem .agent/state.json rồi thực thi:  python run.py --repo workspace/demo --mode execute --resume
"""
import argparse
import sys
from pathlib import Path

from dotenv import load_dotenv

from agent.guard import Guard
from agent.loop import Agent, Budget, StopReason
from agent.models import PROVIDERS, ScriptedModel
from agent.runtime import load_runtime
from agent.state import StateError, StateFile
from agent.subagent import LogReader
from agent.tools import SPECS, Tools
from agent.trace import Trace

ROOT = Path(__file__).resolve().parent


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    load_dotenv(ROOT / ".env")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--task", default="Bộ test đang fail. Hãy tìm nguyên nhân và sửa cho mọi test pass.")
    parser.add_argument("--editable", nargs="+", default=["shop"], help="Thư mục được phép sửa")
    parser.add_argument("--provider", choices=PROVIDERS, default="gemini")
    parser.add_argument("--script", type=Path, help="Dùng model giả đọc kịch bản từ file này thay cho --provider")
    parser.add_argument("--max-turns", type=int, default=Budget.max_turns)
    parser.add_argument("--max-tokens", type=int, default=Budget.max_tokens)
    parser.add_argument("--max-seconds", type=float, default=Budget.max_seconds)
    parser.add_argument("--mode", choices=["plan", "execute"], help="Mặc định lấy trong runtime.json (plan)")
    parser.add_argument("--drill", action="store_true", help="Diễn tập: bỏ prompt chỉ đọc và cho model thấy mọi tool, chỉ còn chốt chặn trong code")
    parser.add_argument("--resume", action="store_true", help="Chạy tiếp từ .agent/state.json trong repo")
    parser.add_argument("--prune-at", type=int, default=6000, help="Dọn tool_result cũ khi input vượt số token này, 0 là tắt")
    parser.add_argument("--no-subagent", action="store_true", help="Không giao log dài cho subagent")
    parser.add_argument("--trace-dir", type=Path, default=ROOT / "runs")
    args = parser.parse_args()
    try:
        budget = Budget(args.max_turns, args.max_tokens, args.max_seconds)
        runtime = load_runtime(ROOT / "runtime.json", set(SPECS), args.mode)
        tools = Tools(args.repo, args.editable, runtime, Guard(ROOT / "permissions.json", args.repo))
        model = ScriptedModel(args.script) if args.script else PROVIDERS[args.provider]()
        tools.drill = args.drill
        saved = StateFile(tools.repo)
        if saved.exists() and not args.resume:
            raise ValueError(f"Đã có {saved.path}. Thêm --resume để chạy tiếp, hoặc xóa file để làm lại")
        state = saved.load() if args.resume else None
        if state and state.status == "completed":
            raise ValueError("Việc này đã completed, không còn gì để chạy tiếp")
        if state and state.base_commit != tools.git("rev-parse", "HEAD").strip():
            raise ValueError("Repo đã sang commit khác, file trạng thái không còn đúng")
    except (ValueError, StateError) as exc:
        parser.error(str(exc))
    reader = None if args.no_subagent else LogReader(ROOT / "subagents" / "log_reader.json", model)
    result = Agent(model, tools, budget, Trace(args.trace_dir), args.prune_at or None, reader).run(state.goal if state else args.task, state)
    return 0 if result.stop_reason in (StopReason.COMPLETED, StopReason.PLAN_READY) else 1


if __name__ == "__main__":
    sys.exit(main())
