from functools import lru_cache
from app.integrations.osm import OSMDiscoveryProvider

@lru_cache
def get_discovery_provider():
    return OSMDiscoveryProvider()
