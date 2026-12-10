from functools import lru_cache

from app.integrations.openai_compatible import build_llm_provider
from app.integrations.osm import OSMDiscoveryProvider
from app.services.discovery import DiscoveryProvider
from app.services.llm import LLMProvider


@lru_cache
def get_discovery_provider() -> DiscoveryProvider:
    return OSMDiscoveryProvider()


@lru_cache
def get_llm_provider() -> LLMProvider | None:
    return build_llm_provider()
