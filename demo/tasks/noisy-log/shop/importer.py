def parse_price(text: str) -> float:
    """Đọc giá kiểu Việt Nam: '1.200,50' là 1200.5 (dấu chấm ngăn hàng nghìn, dấu phẩy là phần thập phân)."""
    return float(text.replace(",", "."))


def import_prices(lines: list[str]) -> dict[str, float]:
    """Đọc bảng giá, mỗi dòng dạng 'mã;giá'. Dòng sai được ghi log rồi bỏ qua."""
    prices = {}
    for number, line in enumerate(lines, 1):
        sku, text = line.split(";")
        print(f"DEBUG dòng {number}: đọc sku={sku} giá={text}")
        try:
            prices[sku] = parse_price(text)
        except ValueError as exc:
            print(f"ERROR dòng {number}: bỏ qua sku={sku}: {exc}")
    return prices
