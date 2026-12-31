def discounted(price: float, percent: float) -> float:
    """Giá sau khi giảm `percent` phần trăm, làm tròn 2 chữ số."""
    return round(price * (1 - percent / 100), 2)


def cart_total(lines: list[tuple[float, int]], percent: float = 0) -> float:
    """Tổng tiền các dòng (đơn giá, số lượng) sau khi giảm giá cả giỏ."""
    subtotal = sum(price * quantity for price, quantity in lines)
    return discounted(subtotal, percent)
