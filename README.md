# A07: Subagents

Phát triển từ A06. Log test dài được giao cho subagent `log_reader`. Agent chính chỉ nhận lại vài dòng JSON đã kiểm tra.

## Cần nộp nằm ở đâu

| Phần | File |
|---|---|
| Mô tả subagent | [subagents/log_reader.json](subagents/log_reader.json) |
| Code của subagent | [agent/subagent.py](agent/subagent.py) |
| Code điều phối | [agent/loop.py](agent/loop.py): `delegate_log`, [agent/tools.py](agent/tools.py): `shorten` |
| Đầu vào thật: log 1525 dòng | [evidence/input-log-1.txt](evidence/input-log-1.txt) |
| Log giao việc và sửa code | [evidence/co-subagent.log](evidence/co-subagent.log) |
| So sánh có và không có subagent | [evidence/compare.md](evidence/compare.md) |

## Một lần giao việc thật

1. `run_tests` trả log **1525 dòng, 63531 ký tự**.
2. `log_reader` tìm và đọc log trong 3 lượt, trả về 3 lỗi. Ví dụ: `test_import_whole_price_list`, dòng log 883, `could not convert string to float: '1.200.50'`.
3. Agent chính nhận phần JSON đó, sửa đúng `shop/importer.py`, `shop/paging.py`, `shop/stock.py` và `completed`.

## Thiết kế

- **Phạm vi hẹp:** chỉ đọc đúng một file log. Tool: `search_log`, `read_log`, `report`. Không có tool sửa file hay chạy lệnh.
- **Ngữ cảnh tách biệt:** không thấy nhiệm vụ, lịch sử hay code của agent chính, và ngược lại.
- **Output kiểm tra bằng code:** đủ 5 trường, và `evidence` phải khớp nguyên văn đúng dòng log đã nêu. Sai thì trả lại cho subagent.
- **Giới hạn riêng:** 6 lượt, 40000 token. Token của subagent vẫn tính vào ngân sách chung.
- **Subagent hỏng** thì agent chính dùng 6000 ký tự cuối của log, không dừng cả tác vụ.
- **Song song:** ở đây không chạy song song, vì agent chính phải chờ kết quả mới sửa được. Chỉ nên song song khi có nhiều log độc lập.

## Có đáng dùng không

| Ca | Lượt | Input lớn nhất của agent chính | Token agent chính | Token subagent | Tổng | Giây |
|---|---|---|---|---|---|---|
| Có subagent | 7 | 5908 | 35126 | 10844 | 45970 | 49.3 |
| Không có | 8 | 7039 | 43789 | 0 | 43789 | 34.7 |

Mỗi ca chạy một lần. Ngữ cảnh chính gọn hơn, nhưng **tổng token không giảm và chậm hơn**.
Lý do: ca không có subagent đã được cắt log còn 6000 ký tự cuối, và lỗi ở đây đủ dễ để đoán ra khi đọc code.
Subagent đáng dùng khi nguyên nhân chỉ có trong log, hoặc tác vụ còn nhiều lượt phía sau phải mang theo log.

## Chạy

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python scripts\make_repo.py workspace\demo --task noisy-log
.venv\Scripts\python run.py --repo workspace\demo --provider claude --mode execute --max-turns 16   # thêm --no-subagent để so sánh
.venv\Scripts\python -m pytest -q
```
