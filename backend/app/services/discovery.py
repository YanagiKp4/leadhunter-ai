import logging
from typing import NotRequired, Protocol, TypedDict, runtime_checkable

logger = logging.getLogger(__name__)

SUPPORTED_DISCOVERY_CATEGORIES = frozenset({
    "all",
    "restaurant",
    "shop",
    "healthcare",
    "office",
    "hotel",
})


class DiscoveryRecord(TypedDict):
    external_id: str
    name: str
    category: str | None
    address: str | None
    latitude: float | None
    longitude: float | None
    phone: str | None
    email: str | None
    website: str | None
    source_url: str | None
    brand: NotRequired[str | None]
    brand_wikidata: NotRequired[str | None]
    operator: NotRequired[str | None]
    source_name: NotRequired[str]
    source_confidence: NotRequired[float | None]


class DiscoveryError(Exception):
    """Base error raised by a discovery provider."""


class DiscoveryNotFoundError(DiscoveryError):
    """The requested geographic area or resource was not found."""


class DiscoveryTimeoutError(DiscoveryError):
    """A discovery provider did not respond within its configured timeout."""


class DiscoveryProviderError(DiscoveryError):
    """A discovery provider failed while processing a request."""


@runtime_checkable
class DiscoveryProvider(Protocol):
    """Asynchronous port for business discovery providers.

    Implementations own provider-specific authentication, transport, rate limits,
    normalization, and error translation. Callers only depend on this method.
    Invalid search arguments may raise ValueError. Provider failures should use
    the DiscoveryError hierarchy above.
    """

    async def search(
        self,
        *,
        district: str,
        category: str,
        limit: int,
    ) -> list[DiscoveryRecord]:
        ...


class FallbackDiscoveryProvider:
    """Uses the backup when the main provider fails or knows no business in the district."""

    def __init__(self, primary: DiscoveryProvider, backup: DiscoveryProvider) -> None:
        self.primary = primary
        self.backup = backup

    async def search(self, *, district: str, category: str, limit: int) -> list[DiscoveryRecord]:
        try:
            records = await self.primary.search(district=district, category=category, limit=limit)
        except (DiscoveryProviderError, DiscoveryTimeoutError) as exc:
            logger.warning("Main discovery source failed, using the backup: error_type=%s", type(exc).__name__)
            records = []
        return records or await self.backup.search(district=district, category=category, limit=limit)
