import json
import subprocess
from pathlib import Path

import pytest

from agent.loop import StopReason
from agent.runtime import load_runtime
from agent.tools import SPECS
from tests.fakes import FIXES, RUN, done, execute_tools, runtime, use

PLAN = ("set_plan", {"steps": ["Sửa phân trang"]})


def test_default_mode_is_plan_and_read_only():
    plan = runtime(None)
    assert plan.mode == "plan"
    assert {plan.access[name] for name in plan.tools} <= {"read", "state"}


def test_write_tools_are_blocked_in_plan_mode(start, repo):
    result, _, events = start(use(FIXES[0], RUN), use(PLAN), done(), tools=execute_tools(repo, mode="plan"))
    assert result.stop_reason == StopReason.PLAN_READY
    assert [e["denied"] for e in events if e["event"] == "tool_result"] == [True, True, False]
    assert not subprocess.run(["git", "status", "--porcelain"], cwd=repo, capture_output=True).stdout


def test_plan_mode_hides_write_tools(repo):
    names = {s["name"] for s in execute_tools(repo, mode="plan").specs()}
    assert names == {"read_file", "set_plan", "note"}


@pytest.mark.parametrize("change", [
    lambda d: d["modes"]["plan"].append("edit_file"),
    lambda d: d["modes"]["plan"].append("run_tests"),
    lambda d: d["modes"]["execute"].append("run_shell"),
    lambda d: d["tools"].update(edit_file="harmless"),
    lambda d: d.pop("modes"),
])
def test_unsafe_or_broken_config_is_rejected(tmp_path, change):
    data = json.loads((Path(__file__).parent.parent / "runtime.json").read_text(encoding="utf-8"))
    change(data)
    path = tmp_path / "runtime.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError):
        load_runtime(path, set(SPECS))
