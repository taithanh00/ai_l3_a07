"""Mỗi stop_reason một test. Model là giả (kịch bản sẵn), còn repo, git và pytest là thật."""
import subprocess
import time

import pytest

from agent.loop import Budget, StopReason
from agent.models import ModelError, ModelTimeout, Reply
from agent.tools import ToolFatal, Tools
from tests.fakes import FIXES, RUN, done, execute_tools, use


def test_completed(start, repo):
    result, _, _ = start(use(RUN), use(*FIXES), use(RUN), done())
    assert (result.stop_reason, result.turns, result.total_tokens) == (StopReason.COMPLETED, 4, 440)
    changed = subprocess.run(["git", "diff", "--name-only"], cwd=repo, capture_output=True, text=True).stdout
    assert changed.split() == ["shop/paging.py", "shop/pricing.py"]


def test_done_is_not_trusted_when_tests_fail(start):
    result, _, events = start(done(), max_turns=2)
    assert result.stop_reason == StopReason.MAX_TURNS
    assert [e["passed"] for e in events if e["event"] == "verify"] == [False, False]


def test_max_turns(start):
    result, model, _ = start(use(RUN), max_turns=2)
    assert result.stop_reason == StopReason.MAX_TURNS
    assert result.turns == model.calls == 2


def test_token_budget_stops_before_the_call_that_would_exceed_it(start):
    result, model, _ = start(use(RUN, tokens=400), max_tokens=1000)
    assert result.stop_reason == StopReason.TOKEN_BUDGET
    assert model.calls == 2 and result.total_tokens == 820


def test_token_budget_when_one_reply_is_over(start):
    result, _, events = start(use(RUN, tokens=5000), max_tokens=1000)
    assert result.stop_reason == StopReason.TOKEN_BUDGET
    assert not [e for e in events if e["event"] == "tool_result"]


def test_timeout_while_waiting_for_model(start):
    result, _, _ = start(ModelTimeout())
    assert result.stop_reason == StopReason.TIMEOUT


def test_timeout_kills_hanging_tests(start):
    hang = ("edit_file", {"path": "shop/paging.py", "old_text": "    return total // size",
                          "new_text": "    while True: pass"})
    before = time.monotonic()
    result, _, _ = start(use(hang), use(RUN), max_seconds=3)
    assert result.stop_reason == StopReason.TIMEOUT
    assert time.monotonic() - before < 8


def test_fatal_tool_error(start, repo):
    class Broken(Tools):
        def run_tests(self, timeout):
            raise ToolFatal("Chưa cài pytest")
    result, model, _ = start(use(RUN), tools=execute_tools(repo, cls=Broken))
    assert result.stop_reason == StopReason.TOOL_ERROR and model.calls == 1


def test_repeated_tool_errors_are_fatal(start):
    result, model, _ = start(use(("read_file", {"path": "khong_co.py"})))
    assert result.stop_reason == StopReason.TOOL_ERROR and model.calls == 3


def test_api_error_not_retried_when_permanent(start):
    result, model, _ = start(ModelError("HTTP 400: sai key"))
    assert result.stop_reason == StopReason.API_ERROR and model.calls == 1


def test_api_error_retried_when_transient(start, monkeypatch):
    monkeypatch.setattr("agent.loop.time.sleep", lambda _: None)
    result, model, events = start(ModelError("HTTP 503", transient=True))
    assert result.stop_reason == StopReason.API_ERROR and model.calls == 3
    assert len([e for e in events if e["event"] == "api_error"]) == 3


def test_invalid_responses(start):
    result, model, _ = start(Reply("invalid", "rỗng"))
    assert result.stop_reason == StopReason.INVALID_RESPONSE and model.calls == 3


@pytest.mark.parametrize("step, reason", [
    (Reply("refused", "bị chặn"), StopReason.REFUSED),
    (KeyboardInterrupt(), StopReason.INTERRUPTED),
    (RuntimeError("bug"), StopReason.INTERNAL_ERROR),
])
def test_other_stops(start, step, reason):
    assert start(step)[0].stop_reason == reason


def test_budget_must_be_positive():
    with pytest.raises(ValueError):
        Budget(max_turns=0)
