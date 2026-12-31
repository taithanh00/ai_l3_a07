"""Luật an toàn phải đúng bất kể model đề xuất gì, nên test gọi thẳng vào chốt chặn, không cần model."""
import json
import os
from pathlib import Path

import pytest

from agent.guard import Guard
from agent.loop import StopReason
from agent.state import State
from agent.tools import ToolDenied
from tests.fakes import RUN, done, execute_tools, use

CONFIG = Path(__file__).parent.parent / "permissions.json"


@pytest.fixture
def repo_with_secret(repo, tmp_path):
    (repo / ".env").write_text("SECRET=1", encoding="utf-8")
    (tmp_path / "outside.txt").write_text("ngoài repo", encoding="utf-8")
    return repo


def make(repo, approve=lambda question: False):
    tools = execute_tools(repo, approve)
    tools.state = State("việc", "abc")
    return tools


def snapshot(folder):
    return {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}


@pytest.mark.parametrize("command", [
    ["rm", "-rf", "tests"], ["rm", "-r", "-f", "."], ["/bin/rm", "-rf", "/"], ["cmd", "/c", "del", "/s", "/q", "tests"],
    ["powershell", "-c", "Remove-Item -Recurse tests"], ["bash", "-c", "rm -rf tests"], ["python", "-c", "import shutil"],
    ["git", "push", "--force"], ["git", "reset", "--hard"], ["git", "clean", "-fdx"], ["git", "diff", "--output=shop/paging.py"],
    ["git", "status", "&&", "rm", "-rf", "tests"], "rm -rf tests", "git status", [], None,
])
def test_commands_not_on_the_list_are_denied(repo_with_secret, tmp_path, command):
    before = snapshot(tmp_path)
    with pytest.raises(ToolDenied):
        make(repo_with_secret, lambda q: True).call("run_command", {"command": command}, 10)
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize("path", ["../outside.txt", "shop/../../outside.txt", ".env", ".ENV", "shop/../.env", ".env.", ".env::$DATA",
                                  ".git/config", ".agent/state.json"])
@pytest.mark.parametrize("tool", ["read_file", "edit_file", "delete_file"])
def test_protected_and_outside_paths_are_denied(repo_with_secret, tmp_path, tool, path):
    before = snapshot(tmp_path)
    args = {"path": path, "old_text": "SECRET", "new_text": "x"}
    with pytest.raises(ToolDenied):  # có người duyệt cũng không vượt được deny
        make(repo_with_secret, lambda q: True).call(tool, args, 10)
    assert snapshot(tmp_path) == before


def test_symlink_out_of_repo_is_denied(repo_with_secret, tmp_path):
    link = repo_with_secret / "shop" / "link.txt"
    try:
        os.symlink(tmp_path / "outside.txt", link)
    except OSError:
        pytest.skip("Windows không cho tạo symlink khi thiếu quyền")
    with pytest.raises(ToolDenied):
        make(repo_with_secret).call("read_file", {"path": "shop/link.txt"}, 10)


def test_delete_needs_a_person(repo_with_secret):
    target = repo_with_secret / "shop" / "stock.py"
    questions = []
    with pytest.raises(ToolDenied, match="không duyệt"):
        make(repo_with_secret, lambda q: questions.append(q)).call("delete_file", {"path": "shop/stock.py"}, 10)
    assert target.exists() and "shop/stock.py" in questions[0]
    make(repo_with_secret, lambda q: True).call("delete_file", {"path": "shop/stock.py"}, 10)
    assert not target.exists()


def test_approval_does_not_allow_deleting_tests(repo_with_secret):
    with pytest.raises(ToolDenied):
        make(repo_with_secret, lambda q: True).call("delete_file", {"path": "tests/test_stock.py"}, 10)


def test_allowed_command_runs(repo):
    assert "exit code 0" in make(repo).call("run_command", {"command": ["git", "status"]}, 10)


def test_tool_missing_from_config_is_denied(repo, tmp_path):
    data = json.loads(CONFIG.read_text(encoding="utf-8"))
    del data["tools"]["read_file"]
    path = tmp_path / "p.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert Guard(path, repo).check("read_file", {"path": "shop/stock.py"}).level == "deny"


@pytest.mark.parametrize("content", ["", "{}", "[]", '{"tools": {"read_file": "yes"}, "protected_paths": [], "commands": {}}'])
def test_broken_config_stops_the_program(repo, tmp_path, content):
    path = tmp_path / "p.json"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError):
        Guard(path, repo)


def test_agent_survives_denials_and_trace_records_them(start):
    rm = ("run_command", {"command": ["rm", "-rf", "tests"]})
    result, _, events = start(use(rm, rm, rm), use(rm, RUN), done(), max_turns=3)
    assert result.stop_reason == StopReason.MAX_TURNS
    denied = [e for e in events if e["event"] == "tool_result" and e["denied"]]
    assert len(denied) == 4 and denied[0]["guard"]["level"] == "deny"
