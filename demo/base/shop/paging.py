def page_count(total: int, size: int) -> int:
    """Số trang cần để hiện hết `total` phần tử."""
    return (total + size - 1) // size


def paginate(items: list, page: int, size: int) -> list:
    """Lấy một trang. Trang đầu tiên là trang 1."""
    start = (page - 1) * size
    return items[start:start + size]
