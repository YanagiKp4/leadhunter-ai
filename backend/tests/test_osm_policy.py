import asyncio
import time

import pytest

from app.domain.geography import LIMA_DISTRICTS, resolve_lima_district
from app.integrations.osm import MinIntervalRateLimiter, OSMDiscoveryProvider
from app.services.discovery import DiscoveryNotFoundError

AREA = {"south": -12.0, "north": -11.9, "west": -77.1, "east": -77.0}


class FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


class CountingClient:
    gets = 0
    posts = 0

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    async def get(self, *args, **kwargs):
        CountingClient.gets += 1
        return FakeResponse([{"boundingbox": ["-12.0", "-11.9", "-77.1", "-77.0"]}])

    async def post(self, *args, **kwargs):
        CountingClient.posts += 1
        return FakeResponse({"elements": [
            {"type": "node", "id": 1, "lat": -11.95, "lon": -77.05, "tags": {"name": "Bodega", "shop": "convenience"}},
        ]})


@pytest.fixture
def counting_client(monkeypatch):
    CountingClient.gets = 0
    CountingClient.posts = 0
    monkeypatch.setattr("app.integrations.osm.httpx.AsyncClient", CountingClient)
    return CountingClient


def make_provider(tmp_path, ttl=3600):
    return OSMDiscoveryProvider(
        geocode_cache_path=tmp_path / "geocode.json",
        search_cache_ttl_seconds=ttl,
        nominatim_limiter=MinIntervalRateLimiter(0),
    )


def test_lima_has_43_districts_and_aliases_resolve():
    assert len(LIMA_DISTRICTS) == 43
    assert resolve_lima_district("  los   OLIVOS ") == "Los Olivos"
    assert resolve_lima_district("rimac") == "Rímac"
    assert resolve_lima_district("SJL") == "San Juan de Lurigancho"
    assert resolve_lima_district("Callao") is None


def test_unknown_district_fails_before_any_network_call(tmp_path, counting_client):
    with pytest.raises(DiscoveryNotFoundError):
        asyncio.run(make_provider(tmp_path).search(district="Narnia", category="all", limit=5))
    assert counting_client.gets == 0
    assert counting_client.posts == 0


def test_geocode_is_persisted_and_reused_across_providers(tmp_path, counting_client):
    first = asyncio.run(make_provider(tmp_path).geocode_district("Los Olivos"))
    second = asyncio.run(make_provider(tmp_path).geocode_district("los olivos"))

    assert first == second == {**AREA, "polygon": None}
    assert counting_client.gets == 1
    assert (tmp_path / "geocode.json").is_file()


def test_repeated_search_is_served_from_cache(tmp_path, counting_client):
    provider = make_provider(tmp_path)

    async def run_twice():
        await provider.search(district="Los Olivos", category="shop", limit=5)
        return await provider.search(district="Los Olivos", category="shop", limit=5)

    result = asyncio.run(run_twice())

    assert result[0]["name"] == "Bodega"
    assert counting_client.gets == 1
    assert counting_client.posts == 1


def test_search_cache_can_be_disabled(tmp_path, counting_client):
    provider = make_provider(tmp_path, ttl=0)

    async def run_twice():
        await provider.search(district="Los Olivos", category="shop", limit=5)
        await provider.search(district="Los Olivos", category="shop", limit=5)

    asyncio.run(run_twice())
    assert counting_client.posts == 2


def test_rate_limiter_spaces_calls():
    limiter = MinIntervalRateLimiter(0.2)

    async def three_calls():
        start = time.monotonic()
        for _ in range(3):
            await limiter.wait()
        return time.monotonic() - start

    assert asyncio.run(three_calls()) >= 0.39


def test_provider_error_log_names_host_and_status(caplog):
    import logging

    import httpx

    from app.integrations.osm import _log_provider_error

    request = httpx.Request("GET", "https://nominatim.openstreetmap.org/search")
    response = httpx.Response(403, request=request)
    error = httpx.HTTPStatusError("forbidden", request=request, response=response)
    with caplog.at_level(logging.WARNING, logger="app.integrations.osm"):
        _log_provider_error(error)
    assert "host=nominatim.openstreetmap.org status=403" in caplog.text
    assert "NOMINATIM_USER_AGENT" in caplog.text
