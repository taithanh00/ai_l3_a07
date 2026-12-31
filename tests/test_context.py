import copy

from agent.context import KEEP_LAST, MARK, Context
from agent.loop import SYSTEM, StopReason
from tests.fakes import FIXES, RUN, FakeModel, done, use


def filled(sizes, threshold=100):
    context = Context(threshold)
    context.add({"role": "user", "text": "việc"})
    for size in sizes:
        context.add({"role": "tool", "results": [{"id": None, "name": "read_file", "output": "x" * size}]})
    return context


def outputs(context):
    return [item["results"][0]["output"] for item in context.items[1:]]


def test_keeps_newest_results_and_task():
    context = filled([2000, 2000, 2000, 2000])
    assert context.prune(101)["results"] == 2
    assert [o.startswith(MARK) for o in outputs(context)] == [True, True] + [False] * KEEP_LAST
    assert context.items[0]["text"] == "việc"


def test_nothing_changes_below_threshold_or_for_small_savings():
    for context, tokens in [(filled([5000] * 4), 100), (filled([300] * 4), 999), (filled([5000] * 4, None), 9999)]:
        before = copy.deepcopy(context.items)
        assert context.prune(tokens) is None and context.items == before


def test_prunes_once_not_every_turn():
    context = filled([2000] * 4)
    context.prune(101)
    assert context.prune(101) is None


def test_prefix_is_identical_every_turn(start, monkeypatch):
    seen = []
    original = FakeModel.ask

    def spy(self, system, specs, history, timeout, output_limit):
        seen.append((system, copy.deepcopy(specs), copy.deepcopy(history)))
        return original(self, system, specs, history, timeout, output_limit)

    monkeypatch.setattr(FakeModel, "ask", spy)
    result, _, _ = start(use(RUN), use(*FIXES), done())
    assert result.stop_reason == StopReason.COMPLETED
    assert all(system == SYSTEM and specs == seen[0][1] for system, specs, _ in seen)
    for (_, _, earlier), (_, _, later) in zip(seen, seen[1:]):
        assert later[:len(earlier)] == earlier  # chỉ nối thêm vào cuối
