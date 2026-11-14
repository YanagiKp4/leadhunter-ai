from functools import lru_cache

from app.integrations.osm import OSMDiscoveryProvider
from app.services.discovery import DiscoveryProvider


@lru_cache
def get_discovery_provider() -> DiscoveryProvider:
    return OSMDiscoveryProvider()
