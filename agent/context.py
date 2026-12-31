"""Quản lý ngữ cảnh gửi cho model ở mỗi lượt.

Thứ tự cố định, phần ít đổi đứng trước để nhà cung cấp dùng lại được cache của đoạn đầu (KV-cache):
  1. system prompt và khai báo tool: giống hệt nhau ở mọi lượt
  2. nhiệm vụ, danh sách file, trạng thái khi resume: giống nhau trong cả phiên
  3. lịch sử: chỉ nối thêm vào cuối

Dọn tool_result cũ làm đoạn giữa thay đổi, tức là mất cache từ đó trở đi. Vì vậy chỉ dọn khi vượt ngưỡng,
dọn một lần nhiều kết quả, và bỏ qua nếu số ký tự tiết kiệm được quá ít.
"""

KEEP_LAST = 2  # số tool_result mới nhất luôn giữ nguyên
MIN_SIZE = 200  # ký tự: ngắn hơn thì không đáng dọn
MIN_SAVING = 1500  # ký tự: tổng tiết kiệm ít hơn thì không dọn, để giữ cache
MARK = "[Đã dọn"


class Context:
    def __init__(self, threshold: int | None):
        """`threshold`: số token input bắt đầu dọn. None là không bao giờ dọn."""
        self.threshold = threshold
        self.items: list[dict] = []

    def add(self, item: dict) -> None:
        self.items.append(item)

    def prune(self, last_input: int) -> dict | None:
        """Dọn nếu lượt vừa rồi vượt ngưỡng. Trả về số liệu để ghi trace, hoặc None nếu không dọn."""
        if self.threshold is None or last_input <= self.threshold:
            return None
        results = [result for item in self.items if item["role"] == "tool" for result in item["results"]]
        old = [r for r in results[:-KEEP_LAST] if len(r["output"]) > MIN_SIZE and not r["output"].startswith(MARK)]
        size = sum(len(r["output"]) for r in old)
        if size < MIN_SAVING:
            return None
        for result in old:
            result["output"] = f"{MARK} {len(result['output'])} ký tự kết quả cũ. Cần thì gọi lại {result['name']}.]"
        return {"results": len(old), "chars": size, "last_input": last_input}
