"""Model giả chạy theo kịch bản, dùng chung cho các test."""
from pathlib import Path

from agent.guard import Guard
from agent.models import Reply, ToolCall
from agent.runtime import load_runtime
from agent.tools import SPECS, Tools


def runtime(mode):
    return load_runtime(Path(__file__).parent.parent / "runtime.json", set(SPECS), mode)


def guard(repo, approve=lambda question: False):
    return Guard(Path(__file__).parent.parent / "permissions.json", repo, approve)


def execute_tools(repo, approve=lambda question: False, cls=Tools, mode="execute"):
    return cls(repo, ["shop"], runtime(mode), guard(repo, approve))


RUN = ("run_tests", {})
FIXES = [
    ("edit_file", {"path": "shop/paging.py", "old_text": "total // size", "new_text": "(total + size - 1) // size"}),
    ("edit_file", {"path": "shop/pricing.py", "old_text": "price - percent", "new_text": "price * (1 - percent / 100)"}),
]


def use(*calls, tokens=100):
    return Reply("tools", tool_calls=[ToolCall(*c) for c in calls], input_tokens=tokens, output_tokens=10)


def done():
    return Reply("done", "xong", input_tokens=100, output_tokens=10)


class FakeModel:
    name = "fake"

    def __init__(self, *script):
        self.script, self.calls = script, 0

    def ask(self, system, specs, history, timeout, output_limit):
        step = self.script[min(self.calls, len(self.script) - 1)]  # hết kịch bản thì lặp bước cuối
        self.calls += 1
        if callable(step):
            step = step(timeout)
        if isinstance(step, BaseException):
            raise step
        return step
