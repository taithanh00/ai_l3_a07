import pytest

from shop.pricing import cart_total, discounted


@pytest.mark.parametrize("price, percent, expected", [(200, 25, 150), (99.99, 10, 89.99), (80, 100, 0), (0, 50, 0)])
def test_discounted(price, percent, expected):
    assert discounted(price, percent) == expected


def test_empty_cart():
    assert cart_total([], 10) == 0
