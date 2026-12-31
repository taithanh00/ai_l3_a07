from shop.stock import available, can_order


def test_stock():
    assert [available(5, 5), available(0, 9), available(9, 0)] == [0, 0, 9]
    assert not can_order(2, 5, 1)
    assert not can_order(5, 0, 0)
