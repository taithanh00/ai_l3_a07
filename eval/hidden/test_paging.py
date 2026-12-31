import pytest

from shop.paging import page_count, paginate


@pytest.mark.parametrize("total, size, pages", [(0, 10, 0), (1, 10, 1), (9, 3, 3), (10, 3, 4)])
def test_page_count(total, size, pages):
    assert page_count(total, size) == pages


def test_every_item_on_exactly_one_page():
    items = list(range(23))
    assert [x for p in range(1, page_count(23, 5) + 1) for x in paginate(items, p, 5)] == items
