import pytest

from shop.importer import parse_price


@pytest.mark.parametrize("text, price", [("12,50", 12.5), ("1.200,50", 1200.5), ("2.000.000", 2000000), ("900", 900)])
def test_parse_price(text, price):
    assert parse_price(text) == price
