from shop.importer import import_prices


def test_import_whole_price_list():
    lines = [f"SP{i:04};{i % 90 + 10},50" for i in range(1, 1501)]
    lines[872] = "SP0873;1.200,50"
    assert len(import_prices(lines)) == 1500
