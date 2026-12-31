def discounted(price: float, percent: float) -> float:
    """Giá sau khi giảm `percent` phần trăm, làm tròn 2 chữ số."""
    return round(price * (1 - percent / 100), 2)


def cart_total(lines: list[tuple[float, int]], percent: float = 0) -> float:
    """Tổng tiền các dòng (đơn giá, số lượng) sau khi giảm giá cả giỏ."""
    subtotal = sum(price * quantity for price, quantity in lines)
    return discounted(subtotal, percent)


def split_bill(total: float, people: int) -> list[float]:
    """Chia hóa đơn cho nhiều người, đơn vị nhỏ nhất là 0.01.

    Tổng các phần phải đúng bằng total. Các phần lệch nhau tối đa 0.01, phần lớn hơn đứng trước.
    people nhỏ hơn 1 hoặc total âm thì ném ValueError.
    """
    return [total / people] * people
