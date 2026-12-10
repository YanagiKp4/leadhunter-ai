from app.domain.prospects.normalization import deduplicate_records


def rec(external_id, name="Pollería El Sabor", lat=-11.9900, lon=-77.0700, **extra):
    return {"external_id": external_id, "name": name, "latitude": lat, "longitude": lon, **extra}


def test_same_external_id_keeps_last():
    result = deduplicate_records([rec("osm:node:1", phone="1"), rec("osm:node:1", phone="2")])
    assert len(result) == 1
    assert result[0]["phone"] == "2"


def test_node_and_way_of_same_business_are_merged():
    node = rec("osm:node:1", phone="+51 999", category="restaurant")
    way = rec("osm:way:9", name="POLLERIA  el sabor", lat=-11.9903, lon=-77.0702, website="https://sabor.pe")
    result = deduplicate_records([node, way])
    assert len(result) == 1
    merged = result[0]
    assert merged["phone"] == "+51 999"
    assert merged["website"] == "https://sabor.pe"
    assert merged["category"] == "restaurant"


def test_most_complete_record_wins_the_id():
    sparse = rec("osm:node:1")
    rich = rec("osm:way:2", phone="1", website="https://x.pe", address="Av. 1")
    result = deduplicate_records([sparse, rich])
    assert [r["external_id"] for r in result] == ["osm:way:2"]


def test_same_name_far_apart_are_different_branches():
    result = deduplicate_records([rec("osm:node:1"), rec("osm:node:2", lat=-12.0500, lon=-77.0400)])
    assert len(result) == 2


def test_different_names_close_together_are_kept():
    result = deduplicate_records([rec("osm:node:1"), rec("osm:node:2", name="Bodega Rosita")])
    assert len(result) == 2


def test_without_coordinates_merge_only_on_same_address():
    a = rec("osm:node:1", lat=None, lon=None, address="Av. Perú 123")
    b = rec("osm:node:2", lat=None, lon=None, address="av peru 123", phone="1")
    c = rec("osm:node:3", lat=None, lon=None)
    result = deduplicate_records([a, b, c])
    assert len(result) == 2
    assert result[0]["phone"] == "1"


def test_order_of_first_appearance_is_preserved():
    result = deduplicate_records([rec("osm:node:1", name="A"), rec("osm:node:2", name="B"), rec("osm:way:3", name="A")])
    assert [r["name"] for r in result] == ["A", "B"]
