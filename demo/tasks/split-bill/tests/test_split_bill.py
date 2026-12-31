from shop.pricing import split_bill


def test_even_split():
    assert split_bill(90, 3) == [30, 30, 30]


def test_remainder_goes_first():
    assert split_bill(100, 3) == [33.34, 33.33, 33.33]
