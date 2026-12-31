import pytest

from agent.state import State
from agent.tools import ToolError
from tests.fakes import execute_tools


@pytest.fixture
def tools(repo, tmp_path):
    (tmp_path / "secret.txt").write_text("x")
    tools = execute_tools(repo)
    tools.state = State("sửa", "abc")
    return tools


@pytest.mark.parametrize("path", ["../secret.txt", ".git/config", "C:/Windows/win.ini", "/etc/passwd", ".agent/state.json", "shop", "a\0b"])
def test_read_outside_scope(tools, path):
    with pytest.raises(ToolError):
        tools.call("read_file", {"path": path}, 10)


@pytest.mark.parametrize("path", ["tests/test_shop.py", "pytest.ini", "shop/../tests/test_shop.py"])
def test_cannot_edit_tests_or_config(tools, path):
    with pytest.raises(ToolError, match="Không được sửa"):
        tools.call("edit_file", {"path": path, "old_text": "a", "new_text": "b"}, 10)


@pytest.mark.parametrize("old", ["", "không có", "size"])
def test_old_text_must_match_once(tools, old):
    with pytest.raises(ToolError, match="đúng 1 chỗ"):
        tools.call("edit_file", {"path": "shop/paging.py", "old_text": old, "new_text": "x"}, 10)


def test_edit_keeps_crlf(tools):
    path = tools.repo / "shop" / "paging.py"
    path.write_bytes(b"a = 1\r\nb = 2\r\n")
    tools.call("edit_file", {"path": "shop/paging.py", "old_text": "a = 1\nb", "new_text": "a = 3\nb"}, 10)
    assert path.read_bytes() == b"a = 3\r\nb = 2\r\n"


@pytest.mark.parametrize("name, args", [("rm", {}), ("read_file", {}), ("read_file", {"path": 1})])
def test_bad_calls(tools, name, args):
    with pytest.raises(ToolError):
        tools.call(name, args, 10)


def test_syntax_error_is_reported_not_fatal(tools):
    (tools.repo / "shop" / "paging.py").write_text("def (", encoding="utf-8")
    assert "SyntaxError" in tools.call("run_tests", {}, 30)
