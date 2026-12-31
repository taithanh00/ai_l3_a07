import json
import shutil

import pytest

from agent.loop import Agent, Budget
from agent.trace import Trace
from scripts.make_repo import make_repo
from tests.fakes import FakeModel, execute_tools


@pytest.fixture(scope="session")
def template(tmp_path_factory):
    """Dựng repo demo một lần, mỗi test dùng một bản copy."""
    return make_repo(tmp_path_factory.mktemp("template") / "repo")


@pytest.fixture
def repo(template, tmp_path):
    return shutil.copytree(template, tmp_path / "repo")


@pytest.fixture
def start(repo, tmp_path):
    def _start(*script, tools=None, resume=None, **budget):
        model = FakeModel(*script)
        trace = Trace(tmp_path / "runs", echo=False)
        result = Agent(model, tools or execute_tools(repo), Budget(**budget), trace).run("sửa test", resume)
        events = [json.loads(line) for line in trace.path.read_text(encoding="utf-8").splitlines()]
        assert events[-1]["event"] == "run_end"  # dừng kiểu gì cũng phải có tổng kết
        assert events[-1]["stop_reason"] == result.stop_reason
        assert {e["trace_id"] for e in events} == {trace.trace_id}
        return result, model, events
    return _start
