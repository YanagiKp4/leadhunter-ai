import asyncio

import httpx
import pytest

from app.core.dependencies import get_discovery_provider
from app.integrations.osm import OSMDiscoveryProvider
from app.integrations.overture import OvertureDiscoveryProvider
from app.services.discovery import (
    DiscoveryProvider,
    DiscoveryProviderError,
    DiscoveryTimeoutError,
    FallbackDiscoveryProvider,
)


def test_osm_provider_satisfies_discovery_protocol():
    assert isinstance(OSMDiscoveryProvider(), DiscoveryProvider)


def test_dependency_returns_configured_discovery_provider():
    provider = get_discovery_provider()

    assert isinstance(provider, DiscoveryProvider)
    assert isinstance(provider, FallbackDiscoveryProvider)
    assert isinstance(provider.primary, OvertureDiscoveryProvider)
    assert isinstance(provider.backup, OSMDiscoveryProvider)


def test_overture_can_be_switched_off(monkeypatch):
    monkeypatch.setattr("app.core.dependencies.settings.overture_enabled", False)
    get_discovery_provider.cache_clear()
    try:
        assert isinstance(get_discovery_provider(), OSMDiscoveryProvider)
    finally:
        get_discovery_provider.cache_clear()


def test_invalid_osm_category_fails_before_external_call(monkeypatch):
    class NoNetworkClient:
        def __init__(self, *args, **kwargs):
            raise AssertionError("external client must not be created")

    monkeypatch.setattr("app.integrations.osm.httpx.AsyncClient", NoNetworkClient)

    with pytest.raises(ValueError, match="Categoría no soportada"):
        asyncio.run(OSMDiscoveryProvider().search(
            district="Los Olivos",
            category="unsupported",
            limit=10,
        ))


class TimeoutClient:
    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    async def get(self, *args, **kwargs):
        raise httpx.TimeoutException("simulated timeout")


class ProviderErrorClient(TimeoutClient):
    async def get(self, *args, **kwargs):
        raise httpx.HTTPError("simulated provider failure")


def test_osm_translates_timeout_without_network(monkeypatch):
    monkeypatch.setattr("app.integrations.osm.httpx.AsyncClient", TimeoutClient)

    with pytest.raises(DiscoveryTimeoutError):
        asyncio.run(OSMDiscoveryProvider(geocode_cache_path=None).geocode_district("Los Olivos"))


def test_osm_translates_provider_error_without_network(monkeypatch):
    monkeypatch.setattr("app.integrations.osm.httpx.AsyncClient", ProviderErrorClient)

    with pytest.raises(DiscoveryProviderError):
        asyncio.run(OSMDiscoveryProvider(geocode_cache_path=None).geocode_district("Los Olivos"))
