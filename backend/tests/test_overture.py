import asyncio

import duckdb
import pytest

from app.domain.geography.boundary import area_contains
from app.domain.prospects.normalization import deduplicate_records
from app.integrations.overture import OvertureDiscoveryProvider, to_record
from app.services.discovery import (
    DiscoveryNotFoundError,
    DiscoveryProviderError,
    FallbackDiscoveryProvider,
)

# An L-shaped district: the north-east quarter of its bounding box belongs to a neighbour.
AREA = {
    "south": -12.0, "north": -11.0, "west": -78.0, "east": -77.0,
    "polygon": [[[[-78, -12], [-77, -12], [-77, -11.5], [-77.5, -11.5], [-77.5, -11], [-78, -11], [-78, -12]]]],
}


def row(place_id="1", name="Pollería Demo", category="restaurant", group="food_and_drink", phones=None,
        websites=None, socials=None, lon=-77.9, lat=-11.9, dataset="meta", record_id="123"):
    return (place_id, name, category, group, phones, websites, socials, None, "Av. Demo 1", 0.95,
            lon, lat, None, None, dataset, record_id)


def test_boundary_uses_the_polygon_and_falls_back_to_the_box():
    assert area_contains(AREA, -11.9, -77.1)
    assert not area_contains(AREA, -11.1, -77.1)  # inside the box, outside the district
    assert not area_contains(AREA, -10.0, -77.9)
    assert not area_contains(AREA, None, -77.9)
    assert area_contains({**AREA, "polygon": None}, -11.1, -77.1)
    hole = [[-77.95, -11.95], [-77.85, -11.95], [-77.85, -11.85], [-77.95, -11.85], [-77.95, -11.95]]
    assert not area_contains({**AREA, "polygon": [[AREA["polygon"][0][0], hole]]}, -11.9, -77.9)


def test_row_prefers_mobile_and_real_site():
    record = to_record(row(
        phones=["+5115234567", "+51987654321"],
        websites=["https://wa.me/51987654321", "https://demo.pe"], socials=["https://www.facebook.com/123"],
    ))
    assert record["phone"] == "+51987654321"
    assert record["website"] == "https://demo.pe"
    assert record["source_url"] == "https://www.facebook.com/123"
    assert record["search_category"] == "restaurant"

    only_social = to_record(row(socials=["https://www.facebook.com/123"], dataset="other"))
    assert only_social["website"] == "https://www.facebook.com/123"
    assert only_social["phone"] is None and only_social["source_url"] is None


def test_schools_and_churches_are_not_targets_but_workshops_are():
    assert to_record(row(category="school", group="education")) is None
    assert to_record(row(name=" ")) is None
    assert to_record(row(category="automotive_service", group="travel_and_transportation"))["category"] == "car_repair"


def make_provider(tmp_path, query):
    async def geocode(district):
        return AREA

    return OvertureDiscoveryProvider(geocode, cache_dir=tmp_path, query=query)


def test_search_keeps_the_district_filters_category_and_uses_the_disk_cache(tmp_path):
    calls = []

    def query(area):
        calls.append(area)
        return [row("1"), row("2", lat=-11.1, lon=-77.1), row("3", category="shopping", group="shopping")]

    def search(category):
        return asyncio.run(make_provider(tmp_path, query).search(district="comas", category=category, limit=10))

    assert [item["external_id"] for item in search("all")] == ["overture:1", "overture:3"]
    assert [item["external_id"] for item in search("shop")] == ["overture:3"]
    assert len(calls) == 1
    with pytest.raises(DiscoveryNotFoundError):
        asyncio.run(make_provider(tmp_path, query).search(district="Narnia", category="all", limit=1))


def test_backup_source_is_used_when_overture_fails_or_is_empty(tmp_path):
    class Backup:
        async def search(self, *, district, category, limit):
            return [{"external_id": "osm:node:1"}]

    def broken(area):
        raise duckdb.IOException("no network")

    with pytest.raises(DiscoveryProviderError):
        asyncio.run(make_provider(tmp_path, broken).search(district="Comas", category="all", limit=5))
    for query in (broken, lambda area: []):
        provider = FallbackDiscoveryProvider(make_provider(tmp_path, query), Backup())
        found = asyncio.run(provider.search(district="Comas", category="all", limit=5))
        assert found == [{"external_id": "osm:node:1"}]


def test_merging_duplicates_keeps_the_real_site():
    base = {"name": "Demo", "latitude": -11.9, "longitude": -77.9}
    merged = deduplicate_records([
        {**base, "external_id": "a", "phone": "1", "website": "https://facebook.com/demo"},
        {**base, "external_id": "b", "website": "https://demo.pe"},
    ])
    assert [item["website"] for item in merged] == ["https://demo.pe"]
