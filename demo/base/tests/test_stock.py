from shop.stock import available, can_order


def test_available():
    assert available(10, 3) == 7


def test_available_never_negative():
    assert available(2, 5) == 0


def test_can_order_last_item():
    assert can_order(10, 3, 7)
    assert not can_order(10, 3, 8)
