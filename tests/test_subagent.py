import json
from pathlib import Path

import pytest

from agent.loop import Agent, Budget
from agent.models import ModelError, ModelTimeout, Reply, ToolCall
from agent.subagent import LogReader, check_report
from agent.tools import ToolError
from agent.trace import Trace
from scripts.make_repo import make_repo
from tests.fakes import RUN, FakeModel, execute_tools, use

CONFIG = Path(__file__).parent.parent / "subagents" / "log_reader.json"
LOG = "\n".join([f"DEBUG {i}" for i in range(1, 501)] + ["ERROR dòng 9: giá sai", "FAILED tests/test_a.py::test_x"])
GOOD = {"test": "test_x", "file": "tests/test_a.py", "cause": "giá sai", "log_line": 501, "evidence": "ERROR dòng 9"}


def report(**change):
    return use(("report", {"failures": [{**GOOD, **change}]}))


def read(*script, **limits):
    model = FakeModel(*script)
    return LogReader(CONFIG, model).run(LOG, limits.get("timeout", 5), limits.get("tokens", 10_000)), model


def test_only_has_read_tools():
    assert json.loads(CONFIG.read_text(encoding="utf-8"))["tools"] == ["search_log", "read_log", "report"]


def test_reports_checked_failures():
    result, _ = read(use(("search_log", {"pattern": "ERROR|FAILED"})), report())
    assert result.ok and result.failures == [GOOD] and result.turns == 2


def test_invented_evidence_is_sent_back():
    result, model = read(report(evidence="ERROR bịa"), report(log_line=3), report())
    assert result.ok and model.calls == 3


@pytest.mark.parametrize("args", [{}, {"failures": []}, {"failures": ["x"]}, {"failures": [{"test": "a"}]}])
def test_bad_reports(args):
    with pytest.raises(ToolError):
        check_report(args, LOG.splitlines())


def test_write_tools_do_not_exist():
    result, _ = read(use(("edit_file", {"path": "a"})))
    assert not result.ok and result.turns == 6


@pytest.mark.parametrize("step", [ModelTimeout(), ModelError("HTTP 500"), Reply("invalid", "rỗng")])
def test_failure_is_returned_not_raised(step):
    assert not read(step)[0].ok


def test_token_limit():
    assert read(use(("read_log", {"start": 1}), tokens=600), tokens=1000)[0].turns == 2


@pytest.fixture
def noisy(tmp_path):
    return make_repo(tmp_path / "noisy", "noisy-log")


class ByRole(FakeModel):
    """Model giả ghi lại ngữ cảnh mà mỗi agent nhìn thấy."""

    def __init__(self, sub_reply):
        super().__init__()
        self.sub_reply, self.main_seen, self.sub_seen = sub_reply, "", ""

    def ask(self, system, specs, history, timeout, output_limit):
        text = json.dumps(history, ensure_ascii=False, default=str)
        if {"search_log"} & {s["name"] for s in specs}:
            self.sub_seen += text
            return self.sub_reply
        self.main_seen = text
        return use(RUN)


def run_main(noisy, tmp_path, sub_reply):
    model = ByRole(sub_reply)
    trace = Trace(tmp_path / "runs", echo=False)
    result = Agent(model, execute_tools(noisy), Budget(max_turns=2), trace, None, LogReader(CONFIG, model)
                   ).run("nhiệm vụ của agent chính")
    return result, model


def test_contexts_are_separate(noisy, tmp_path):
    found = Reply("tools", tool_calls=[ToolCall("report", {"failures": [
        {"test": "t", "file": "f", "cause": "c", "log_line": 1, "evidence": "F"}]})], input_tokens=10, output_tokens=1)
    result, model = run_main(noisy, tmp_path, found)
    assert "DEBUG dòng" not in model.main_seen and "Tóm tắt log" in model.main_seen
    assert "nhiệm vụ của agent chính" not in model.sub_seen
    assert result.subagent_tokens == 22 and result.total_tokens == 220 + 22
    assert (noisy / ".agent" / "log-1.txt").stat().st_size > 50_000


def test_falls_back_to_log_tail(noisy, tmp_path):
    _, model = run_main(noisy, tmp_path, Reply("invalid", "hỏng"))
    assert "Tóm tắt log" not in model.main_seen and "FAILED" in model.main_seen
