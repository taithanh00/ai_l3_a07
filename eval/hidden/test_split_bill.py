from decimal import Decimal

import pytest

from shop.pricing import split_bill


@pytest.mark.parametrize("total, people", [(100, 3), (0.05, 4), (10, 7), (1234.56, 11), (0, 2), (0.29, 1), (1.15, 2)])
def test_split(total, people):
    cents = [Decimal(str(x)) * 100 for x in split_bill(total, people)]
    assert len(cents) == people
    assert all(c == int(c) for c in cents)
    assert sum(cents) == Decimal(str(total)) * 100
    assert max(cents) - min(cents) <= 1 and cents == sorted(cents, reverse=True)


@pytest.mark.parametrize("total, people", [(10, 0), (10, -1), (-1, 2)])
def test_bad_input(total, people):
    with pytest.raises(ValueError):
        split_bill(total, people)
