"""Vòng lặp agent: quan sát, gọi model, chạy tool, đánh giá, dừng.

Lớp mềm (model quyết định): gọi tool nào, khi nào báo xong.
Lớp cứng (code quyết định): ba giới hạn, kiểm chứng bằng pytest, và mọi nhánh stop_reason.
"""
import json
import time
import traceback
from dataclasses import asdict, dataclass
from enum import StrEnum

from agent.context import Context
from agent.models import Model, ModelError, ModelTimeout, Reply
from agent.state import State, StateFile
from agent.subagent import LogReader
from agent.tools import ToolDenied, ToolError, ToolFatal, Tools
from agent.trace import Trace

MAX_ERRORS_IN_A_ROW = 3  # tool lỗi, hoặc câu trả lời hỏng, liên tiếp
API_ATTEMPTS = 3

SYSTEM = """Bạn là agent sửa lỗi cho một Git repo Python có pytest. Không sửa file test.
Cách làm:
1. Chưa có kế hoạch thì chạy test, rồi gọi set_plan: mỗi lỗi một bước.
2. Làm từng bước một: đọc file, rồi sửa và gọi update_step. Code chưa đổi thì không chạy lại test.
3. Dùng note để ghi quyết định quan trọng hoặc hướng đã thử thất bại.
4. Mọi bước done và mọi test pass thì báo xong."""

PLAN_SYSTEM = """Bạn là agent lập kế hoạch sửa lỗi cho một Git repo Python có pytest.
Đang ở chế độ plan: chỉ đọc file và lưu kế hoạch, chưa sửa gì.
Đọc code và test, tìm chỗ code sai so với docstring hoặc test, gọi set_plan (mỗi lỗi một bước), rồi báo xong."""


class StopReason(StrEnum):
    COMPLETED = "completed"
    PARTIAL = "partial"  # test pass nhưng có bước model báo failed, cần người xem
    PLAN_READY = "plan_ready"  # chế độ plan: đã lưu kế hoạch, chờ người xem
    MAX_TURNS = "max_turns_reached"
    TOKEN_BUDGET = "token_budget_exceeded"
    TIMEOUT = "timeout"
    TOOL_ERROR = "tool_error_fatal"
    API_ERROR = "api_error"
    INVALID_RESPONSE = "invalid_response"  # model trả lời rỗng, bị cắt hoặc sai định dạng nhiều lần
    REFUSED = "model_refused"
    INTERRUPTED = "interrupted"  # người dùng bấm Ctrl+C
    INTERNAL_ERROR = "internal_error"  # bug của chính agent


@dataclass(frozen=True)
class Budget:
    """Một lượt (turn) = một lần model được yêu cầu trả lời."""
    max_turns: int = 8
    max_tokens: int = 60_000  # tổng input + output của cả lần chạy
    max_seconds: float = 180

    def __post_init__(self):
        if min(self.max_turns, self.max_tokens, self.max_seconds) <= 0:
            raise ValueError("Cả ba giới hạn phải lớn hơn 0")


@dataclass
class Result:
    stop_reason: StopReason
    detail: str
    turns: int
    input_tokens: int
    output_tokens: int
    subagent_tokens: int
    total_tokens: int
    seconds: float


class Stop(Exception):
    """Kết thúc vòng lặp với một lý do rõ ràng."""

    def __init__(self, reason: StopReason, detail: str):
        super().__init__(detail)
        self.reason = reason
        self.detail = detail


class Agent:
    def __init__(self, model: Model, tools: Tools, budget: Budget, trace: Trace, prune_at: int | None = 6000,
                 log_reader: LogReader | None = None):
        self.model, self.tools, self.budget, self.trace = model, tools, budget, trace
        self.state_file = StateFile(tools.repo)
        self.plan_mode = tools.runtime.mode == "plan"
        self.log_reader = log_reader
        self.logs = self.subagent_tokens = 0
        if log_reader:
            tools.read_long_log = self.delegate_log
        self.turns = self.input_tokens = self.output_tokens = 0
        self.last_input = 0  # input của lượt gần nhất
        self.errors_in_a_row = 0
        self.context = Context(prune_at)
        self.started = time.monotonic()

    @property
    def tokens(self) -> int:
        return self.input_tokens + self.output_tokens + self.subagent_tokens

    def elapsed(self) -> float:
        return time.monotonic() - self.started

    def remaining(self) -> float:
        return self.budget.max_seconds - self.elapsed()

    # ---- Vòng lặp chính ----

    def run(self, task: str, resume: State | None = None) -> Result:
        """`resume` là trạng thái đọc từ file. Lịch sử chat của phiên cũ không được nạp lại."""
        self.started = time.monotonic()
        self.trace.write(
            "run_start", f"[{self.trace.trace_id}] Nhiệm vụ: {task}\n"
            f"Model: {self.model.name} | Chế độ: {self.tools.runtime.mode} | Ngân sách: {self.budget}",
            task=task, model=self.model.name, budget=asdict(self.budget),
            mode=self.tools.runtime.mode, tools=list(self.tools.runtime.tools),
            resumed=resume is not None,
        )
        try:
            self.start(task, resume)
            while True:
                self.check_budget()
                self.prune_context()
                reply = self.call_model()
                self.handle(reply)
        except Stop as stop:
            reason, detail = stop.reason, stop.detail
        except ToolFatal as exc:
            reason, detail = StopReason.TOOL_ERROR, str(exc)
        except KeyboardInterrupt:
            reason, detail = StopReason.INTERRUPTED, "Người dùng dừng"
        except Exception as exc:
            reason, detail = StopReason.INTERNAL_ERROR, f"{type(exc).__name__}: {exc}"
            self.trace.write("internal_error", traceback.format_exc(), traceback=traceback.format_exc())
        return self.finish(reason, detail)

    def start(self, task: str, resume: State | None) -> None:
        files = "\n".join(self.tools.files())
        text = f"{task}\n\nCác file trong repo:\n{files}"
        if resume:
            state = self.tools.state = resume
            state.runs += 1
            text += "\n\nĐây là phiên mới, chạy tiếp việc dở dang. Không làm lại bước done.\nTrạng thái đã lưu:\n"
            text += json.dumps(asdict(state), ensure_ascii=False)
            if state.workspace != self.tools.fingerprint():
                text += "\nCHÚ Ý: code đã đổi so với lần lưu cuối, hãy đọc lại file trước khi sửa."
            done = [f"{s.id}. {s.title}" for s in state.steps if s.status == "done"]
            self.trace.write("resume", f"Chạy tiếp từ checkpoint, lần chạy thứ {state.runs}. Đã done: {done or 'chưa có'}",
                             state=asdict(state))
        else:
            self.tools.state = State(goal=task, base_commit=self.tools.git("rev-parse", "HEAD").strip())
        self.checkpoint()
        self.context.add({"role": "user", "text": text})

    def checkpoint(self) -> None:
        self.tools.state.workspace = self.tools.fingerprint()
        self.state_file.save(self.tools.state)

    def check_budget(self) -> None:
        """[1] Chặn trước mỗi lần gọi model."""
        self.check_time()
        if self.turns >= self.budget.max_turns:
            raise Stop(StopReason.MAX_TURNS, f"Đã dùng {self.turns}/{self.budget.max_turns} lượt")
        # Lịch sử chỉ dài thêm, nên lượt sau tốn ít nhất bằng input của lượt trước.
        if self.tokens + self.last_input >= self.budget.max_tokens:
            raise Stop(
                StopReason.TOKEN_BUDGET,
                f"Đã dùng {self.tokens}/{self.budget.max_tokens} token, lượt sau cần hơn {self.last_input} nên không gọi nữa",
            )

    def prune_context(self) -> None:
        """Quyết định và tiến độ đã nằm trong state.json, nên kết quả tool cũ có thể bỏ khỏi ngữ cảnh."""
        done = self.context.prune(self.last_input)
        if done:
            self.last_input = 0  # số cũ không còn là mức tối thiểu của lượt sau
            self.trace.write("prune", f"Dọn {done['results']} kết quả tool cũ ({done['chars']} ký tự)", turn=self.turns, **done)

    def check_time(self) -> None:
        if self.remaining() <= 0:
            raise Stop(StopReason.TIMEOUT, f"Quá {self.budget.max_seconds} giây")

    def call_model(self) -> Reply:
        """[2] Gọi model (thử lại nếu lỗi tạm thời), [3] cộng token và ghi log."""
        self.turns += 1
        self.trace.write("turn", f"\n--- Lượt {self.turns}/{self.budget.max_turns} ---", turn=self.turns)
        for attempt in range(1, API_ATTEMPTS + 1):
            self.check_time()
            output_limit = self.budget.max_tokens - self.tokens - self.last_input
            try:
                system = PLAN_SYSTEM if self.plan_mode and not self.tools.drill else SYSTEM
                reply = self.model.ask(system, self.tools.specs(), self.context.items, self.remaining(), output_limit)
                break
            except ModelTimeout:
                raise Stop(
                    StopReason.TIMEOUT,
                    f"Cắt lời gọi model vì quá {self.budget.max_seconds} giây (token của lời gọi này không đo được)",
                ) from None
            except ModelError as exc:
                self.trace.write(
                    "api_error", f"Lỗi API lần {attempt}: {exc}",
                    turn=self.turns, attempt=attempt, transient=exc.transient, error=str(exc),
                )
                if not exc.transient or attempt == API_ATTEMPTS:
                    raise Stop(StopReason.API_ERROR, str(exc)) from exc
                time.sleep(max(0, min(2 ** (attempt - 1), self.remaining())))

        self.input_tokens += reply.input_tokens
        self.output_tokens += reply.output_tokens
        self.last_input = reply.input_tokens
        self.trace.write(
            "model_reply",
            f"Model ({reply.kind}): {reply.text or [c.name for c in reply.tool_calls]}\n"
            f"Token lượt này: {reply.input_tokens} vào + {reply.output_tokens} ra | tổng {self.tokens}/{self.budget.max_tokens}"
            f" | {self.elapsed():.1f}s/{self.budget.max_seconds}s",
            turn=self.turns, kind=reply.kind, text=reply.text, tool_calls=[asdict(c) for c in reply.tool_calls],
            input_tokens=reply.input_tokens, output_tokens=reply.output_tokens, cached_tokens=reply.cached_tokens,
            total_tokens=self.tokens, seconds=round(self.elapsed(), 2),
        )
        if self.tokens > self.budget.max_tokens:
            raise Stop(StopReason.TOKEN_BUDGET, f"Đã dùng {self.tokens}/{self.budget.max_tokens} token")
        return reply

    def handle(self, reply: Reply) -> None:
        """[4] Rẽ nhánh theo câu trả lời của model."""
        if reply.kind == "refused":
            raise Stop(StopReason.REFUSED, reply.text)
        self.context.add({"role": "assistant", "reply": reply})
        if reply.kind == "tools":
            self.run_tools(reply)
        elif reply.kind == "done":
            self.verify()
        else:  # invalid
            self.context.add({"role": "user", "text": f"Câu trả lời không dùng được: {reply.text}. Hãy trả lời lại."})
            self.count_error(StopReason.INVALID_RESPONSE, reply.text)

    def run_tools(self, reply: Reply) -> None:
        """[5] Chạy từng tool, [7] đưa kết quả lại cho model."""
        results = []
        self.context.add({"role": "tool", "results": results})
        for call in reply.tool_calls:
            self.check_time()
            try:
                output, ok, denied = self.tools.call(call.name, call.args, self.remaining()), True, False
            except ToolError as exc:
                output, ok, denied = f"LỖI: {exc}", False, isinstance(exc, ToolDenied)
            results.append({"id": call.id, "name": call.name, "output": output})
            self.trace.write(
                "tool_result", f"Tool {call.name} {call.args}\n{_indent(output)}",
                turn=self.turns, tool=call.name, args=call.args, ok=ok, denied=denied, guard=asdict(self.tools.decision) if self.tools.decision else None,
                output=output,
            )
            if ok:
                self.errors_in_a_row = 0
                self.checkpoint()  # lưu sau mỗi tool, bị giết lúc nào cũng chỉ mất nhiều nhất một bước
            elif not denied:  # bị chặn là kết quả hợp lệ, không phải tool hỏng
                self.check_time()  # tool bị cắt vì hết giờ là timeout, không phải lỗi tool
                self.count_error(StopReason.TOOL_ERROR, output)

    def delegate_log(self, log: str, timeout: float) -> str | None:
        """Giao log dài cho subagent. Ngữ cảnh chính chỉ nhận lại vài dòng JSON."""
        self.logs += 1
        path = self.state_file.path.parent / f"log-{self.logs}.txt"
        path.write_text(log, encoding="utf-8")
        size = {"log_lines": len(log.splitlines()), "log_chars": len(log)}
        self.trace.write("subagent_start", f"Giao log {size['log_lines']} dòng, {size['log_chars']} ký tự cho {self.log_reader.name}",
                         turn=self.turns, agent=self.log_reader.name, log_file=path.name, **size)
        done = self.log_reader.run(log, timeout, self.budget.max_tokens - self.tokens - self.last_input)
        self.subagent_tokens += done.input_tokens + done.output_tokens
        self.trace.write(
            "subagent_end", f"{self.log_reader.name}: {done.detail}, {done.turns} lượt, "
            f"{done.input_tokens} vào + {done.output_tokens} ra, {done.seconds}s",
            turn=self.turns, agent=self.log_reader.name, **asdict(done),
        )
        if not done.ok:
            return None
        return f"Tóm tắt log {size['log_lines']} dòng do {self.log_reader.name} đọc:\n" + json.dumps(
            done.failures, ensure_ascii=False, indent=1)

    def verify(self) -> None:
        """[6] Model nói xong chưa phải là xong: code tự chạy lại pytest."""
        if self.plan_mode:
            if self.tools.state.steps:
                raise Stop(StopReason.PLAN_READY, f"Kế hoạch {len(self.tools.state.steps)} bước đã lưu, chờ người xem")
            self.context.add({"role": "user", "text": "Chưa có kế hoạch. Hãy gọi set_plan trước."})
            return
        self.check_time()
        try:
            passed, log = self.tools.run_tests(self.remaining())
            log = self.tools.shorten(passed, log, self.remaining())
        except ToolError as exc:
            passed, log = False, str(exc)
        self.trace.write(
            "verify", f"Code tự kiểm chứng: {'PASS' if passed else 'FAIL'}\n{_indent(log)}",
            turn=self.turns, passed=passed, output=log,
        )
        steps = self.tools.state.steps
        pending = [step.id for step in steps if step.status == "pending"]
        failed = [step.id for step in steps if step.status == "failed"]
        if passed and pending:
            text = f"Test đã pass nhưng các bước {pending} còn pending. Hãy update_step: done, hoặc failed nếu không làm được."
            self.context.add({"role": "user", "text": text})
            return
        if passed and failed:
            raise Stop(StopReason.PARTIAL, f"Test pass nhưng các bước {failed} không làm được")
        if passed:
            self.tools.state.status = "completed"
            self.checkpoint()
            raise Stop(StopReason.COMPLETED, "Model báo xong và pytest do code chạy lại đã pass")
        self.check_time()
        self.context.add({"role": "user", "text": f"Chưa xong, pytest vẫn fail:\n{log}"})

    def count_error(self, reason: StopReason, detail: str) -> None:
        self.errors_in_a_row += 1
        if self.errors_in_a_row >= MAX_ERRORS_IN_A_ROW:
            raise Stop(reason, f"{self.errors_in_a_row} lỗi liên tiếp, lỗi cuối: {detail}")

    def finish(self, reason: StopReason, detail: str) -> Result:
        """[8] Luôn ghi tổng kết, dù dừng vì lý do gì."""
        result = Result(
            reason, detail, self.turns, self.input_tokens, self.output_tokens,
            self.subagent_tokens, self.tokens, round(self.elapsed(), 2)
        )
        self.trace.write(
            "run_end",
            f"\n===== KẾT THÚC =====\nstop_reason : {reason}\nchi tiết    : {detail}\n"
            f"số lượt     : {self.turns}/{self.budget.max_turns}\n"
            f"token       : {self.tokens}/{self.budget.max_tokens} ({self.input_tokens} vào + {self.output_tokens} ra + {self.subagent_tokens} subagent)\n"
            f"thời gian   : {result.seconds}/{self.budget.max_seconds} giây\ntrace_id    : {self.trace.trace_id}",
            **asdict(result),
        )
        return result


def _indent(text: str) -> str:
    return "\n".join(f"    {line}" for line in text.splitlines())
