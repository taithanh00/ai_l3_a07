import json

import pytest

from agent.loop import StopReason
from agent.state import State, StateError, StateFile, Step
from tests.fakes import FIXES, RUN, done, use

PLAN = ("set_plan", {"steps": ["Sửa phân trang", "Sửa giảm giá"]})


def step_done(number):
    return ("update_step", {"id": number, "status": "done", "note": "xong"})


@pytest.fixture
def saved(tmp_path):
    file = StateFile(tmp_path)
    file.save(State("mục tiêu", "abc", steps=[Step(1, "a", "done"), Step(2, "b")]))
    return file


def test_round_trip(saved):
    state = saved.load()
    assert state.goal == "mục tiêu" and [s.id for s in state.pending()] == [2]


def edit(file, change):
    data = json.loads(file.path.read_text(encoding="utf-8"))
    change(data)
    file.path.write_text(json.dumps(data), encoding="utf-8")


@pytest.mark.parametrize("change", [
    lambda d: d["state"]["steps"][1].update(status="done"),  # sửa tay
    lambda d: d["state"].pop("goal"),
    lambda d: d.update(version=99),
    lambda d: d.pop("state"),
])
def test_tampered_file_is_rejected(saved, change):
    edit(saved, change)
    with pytest.raises(StateError):
        saved.load()


def test_truncated_and_missing_file_are_rejected(saved, tmp_path):
    saved.path.write_text(saved.path.read_text(encoding="utf-8")[:50], encoding="utf-8")
    with pytest.raises(StateError):
        saved.load()
    with pytest.raises(StateError):
        StateFile(tmp_path / "khac").load()


def test_resume_continues_without_repeating(start, repo):
    first, _, _ = start(use(RUN, PLAN), use(FIXES[0], step_done(1)), max_turns=2)
    assert first.stop_reason == StopReason.MAX_TURNS
    state = StateFile(repo).load()
    assert state.edited_files == ["shop/paging.py"] and [s.id for s in state.pending()] == [2]

    second, model, events = start(use(step_done(1)), use(FIXES[1], step_done(2)), done(), resume=state)
    assert second.stop_reason == StopReason.COMPLETED
    results = [e for e in events if e["event"] == "tool_result"]
    assert "đã done" in results[0]["output"]  # làm lại bước done thì bị code từ chối
    assert StateFile(repo).load().status == "completed"


def test_done_needs_every_step_done(start):
    result, _, _ = start(use(PLAN, *FIXES), done(), max_turns=2)
    assert result.stop_reason == StopReason.MAX_TURNS


def test_step_that_cannot_be_done_ends_as_partial(start):
    failed = ("update_step", {"id": 1, "status": "failed", "note": "không được duyệt"})
    result, model, _ = start(use(("set_plan", {"steps": ["Xóa file"]}), *FIXES), done(), use(failed), done())
    assert result.stop_reason == StopReason.PARTIAL and model.calls == 4
