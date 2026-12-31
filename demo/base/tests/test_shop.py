from shop.paging import page_count, paginate
from shop.pricing import cart_total, discounted


def test_page_count_exact():
    assert page_count(20, 10) == 2


def test_page_count_has_partial_page():
    assert page_count(21, 10) == 3


def test_paginate_starts_at_page_one():
    assert paginate([1, 2, 3, 4, 5], page=1, size=2) == [1, 2]
    assert paginate([1, 2, 3, 4, 5], page=3, size=2) == [5]


def test_no_discount():
    assert discounted(50, 0) == 50


def test_cart_total_with_discount():
    assert cart_total([(100, 2), (50, 1)], percent=10) == 225
