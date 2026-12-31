def available(on_hand: int, reserved: int) -> int:
    """Số lượng còn bán được, không bao giờ âm."""
    return max(on_hand - reserved, 0)


def can_order(on_hand: int, reserved: int, quantity: int) -> bool:
    """Đặt được khi số lượng là số dương và còn đủ hàng."""
    return 0 < quantity <= available(on_hand, reserved)
