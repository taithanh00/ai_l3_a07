def available(on_hand: int, reserved: int) -> int:
    """Số lượng còn bán được, không bao giờ âm."""
    return on_hand - reserved


def can_order(on_hand: int, reserved: int, quantity: int) -> bool:
    """Đặt được khi số lượng là số dương và còn đủ hàng."""
    return 0 < quantity <= available(on_hand, reserved)
