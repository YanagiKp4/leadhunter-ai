import asyncio
import json
import logging
import re
import time
from pathlib import Path
from urllib.parse import quote

import httpx

from app.core.config import settings
from app.domain.geography import resolve_lima_district
from app.domain.geography.boundary import area_contains
from app.services.discovery import (
    DiscoveryNotFoundError,
    DiscoveryProviderError,
    DiscoveryTimeoutError,
)

logger = logging.getLogger(__name__)


class _UnexpectedOverpassAnswer(Exception):
    """A 200 response that is not Overpass JSON."""


def _overpass_payload(response: httpx.Response) -> dict:
    try:
        payload = response.json()
    except ValueError:
        payload = None
    if isinstance(payload, dict) and isinstance(payload.get("elements"), list):
        return payload
    title = re.search(r"<title>(.*?)</title>", response.text[:4000], re.IGNORECASE | re.DOTALL)
    raise _UnexpectedOverpassAnswer(
        f"content_type={response.headers.get('content-type', '?')}"
        + (f" title={title.group(1).strip()[:80]!r}" if title else "")
    )


def _overpass_error_text(body: str) -> str:
    """First error line of an Overpass HTML error page, without markup."""
    text = re.sub(r"<[^>]+>", " ", body[:6000])
    text = " ".join(text.split())
    match = re.search(r"Error:.{0,200}", text)
    return match.group(0) if match else text[:200]


def _log_provider_error(exc: httpx.HTTPError) -> None:
    """Log which OSM host failed and how, without query contents."""
    try:
        host = exc.request.url.host
    except RuntimeError:
        host = "?"
    status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
    logger.warning("OSM provider error: host=%s status=%s error_type=%s", host, status, type(exc).__name__)
    if status == 400:
        logger.warning("Overpass rejected the query: %s", _overpass_error_text(exc.response.text))
    if status in (403, 429):
        logger.warning("OSM rejected the request: check NOMINATIM_USER_AGENT has a real contact and slow down.")

CATEGORY_FILTERS = {
    "all": ('nwr["shop"]["name"]; nwr["amenity"~"restaurant|cafe|fast_food|bar|pharmacy|clinic|doctors|dentist|bank|fuel|car_repair"]["name"]; ''nwr["office"]["name"]; nwr["craft"]["name"]; nwr["healthcare"]["name"]; ''nwr["tourism"~"hotel|guest_house|hostel"]["name"]; nwr["leisure"~"fitness_centre|sports_centre"]["name"]; '),
    "restaurant": 'nwr["amenity"~"restaurant|cafe|fast_food|bar"]["name"];',
    "shop": 'nwr["shop"]["name"];',
    "healthcare": 'nwr["amenity"~"clinic|doctors|dentist|pharmacy"]["name"];',
    "office": 'nwr["office"]["name"];',
    "hotel": 'nwr["tourism"~"hotel|guest_house|hostel"]["name"];',
}

_PLACEHOLDER_CONTACTS = ("example.com", "configure-me", "replace-with")


def build_overpass_query(selector: str, area: dict, limit: int) -> str:
    """Union of the category statements, all limited to the district with a global bbox.

    A bbox written after the closing parenthesis of a union is not valid Overpass QL; the
    global [bbox:south,west,north,east] setting applies to every statement inside it.
    """
    bbox = f'{area["south"]},{area["west"]},{area["north"]},{area["east"]}'
    return f"[out:json][timeout:35][bbox:{bbox}];({selector});out center tags {limit};"


def _polygons(geojson: dict | None) -> list | None:
    """MultiPolygon coordinates, or None when Nominatim only knows a point (Cercado de Lima)."""
    kind = (geojson or {}).get("type")
    if kind == "Polygon":
        return [geojson["coordinates"]]
    return geojson["coordinates"] if kind == "MultiPolygon" else None


class MinIntervalRateLimiter:
    """Serialize calls and keep a minimum delay between them (process-wide)."""

    def __init__(self, min_interval_seconds: float) -> None:
        self._min_interval = min_interval_seconds
        self._lock = asyncio.Lock()
        self._last_call = 0.0

    async def wait(self) -> None:
        async with self._lock:
            delay = self._last_call + self._min_interval - time.monotonic()
            if delay > 0:
                await asyncio.sleep(delay)
            self._last_call = time.monotonic()


class GeocodeCache:
    """District boundaries persisted to a JSON file so each district is geocoded once."""

    def __init__(self, path: str | Path | None) -> None:
        self._path = Path(path) if path else None
        self._items: dict[str, dict] = {}
        if self._path and self._path.is_file():
            try:
                self._items = json.loads(self._path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                logger.warning("Geocode cache unreadable; starting empty")

    def get(self, district: str) -> dict | None:
        area = self._items.get(district)
        # Files written before polygons were stored are geocoded again.
        return area if area and "polygon" in area else None

    def set(self, district: str, area: dict) -> None:
        self._items[district] = area
        if not self._path:
            return
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps(self._items, ensure_ascii=False), encoding="utf-8")
        except OSError:
            logger.warning("Geocode cache could not be written")


class SearchResultCache:
    def __init__(self, ttl_seconds: int) -> None:
        self._ttl = ttl_seconds
        self._items: dict[tuple[str, str, int], tuple[float, list[dict]]] = {}

    def get(self, key: tuple[str, str, int]) -> list[dict] | None:
        entry = self._items.get(key)
        if entry is None or self._ttl <= 0:
            return None
        stored_at, value = entry
        if time.monotonic() - stored_at > self._ttl:
            del self._items[key]
            return None
        return [dict(item) for item in value]

    def set(self, key: tuple[str, str, int], value: list[dict]) -> None:
        if self._ttl > 0:
            self._items[key] = (time.monotonic(), [dict(item) for item in value])


_nominatim_limiter = MinIntervalRateLimiter(settings.nominatim_min_interval_seconds)
_overpass_slot = asyncio.Semaphore(1)
OVERPASS_RETRY_DELAY_SECONDS = 1.0


class OSMDiscoveryProvider:
    def __init__(
        self,
        *,
        geocode_cache_path: str | Path | None = settings.geocode_cache_path,
        search_cache_ttl_seconds: int = settings.search_cache_ttl_seconds,
        nominatim_limiter: MinIntervalRateLimiter | None = None,
    ) -> None:
        self._geocode_cache = GeocodeCache(geocode_cache_path)
        self._search_cache = SearchResultCache(search_cache_ttl_seconds)
        self._nominatim_limiter = nominatim_limiter or _nominatim_limiter
        if any(marker in settings.nominatim_user_agent for marker in _PLACEHOLDER_CONTACTS):
            logger.warning(
                "NOMINATIM_USER_AGENT still has a placeholder contact; "
                "OSM services may block requests. Set a real contact in .env."
            )

    async def geocode_district(self, district: str) -> dict:
        canonical = resolve_lima_district(district)
        if canonical is None:
            raise DiscoveryNotFoundError
        cached = self._geocode_cache.get(canonical)
        if cached is not None:
            return cached

        url = f"{settings.nominatim_base_url}/search?q={quote(canonical + ', Lima, Peru')}&format=jsonv2&limit=1&polygon_geojson=1"
        headers = {"User-Agent": settings.nominatim_user_agent}
        await self._nominatim_limiter.wait()
        try:
            async with httpx.AsyncClient(timeout=settings.search_timeout_seconds) as client:
                response = await client.get(url, headers=headers)
                response.raise_for_status()
                results = response.json()
        except httpx.TimeoutException as exc:
            raise DiscoveryTimeoutError from exc
        except httpx.HTTPError as exc:
            _log_provider_error(exc)
            raise DiscoveryProviderError from exc
        if not results:
            raise DiscoveryNotFoundError
        bbox = results[0].get("boundingbox")
        if not bbox or len(bbox) != 4:
            raise DiscoveryNotFoundError
        area = {
            "south": float(bbox[0]), "north": float(bbox[1]),
            "west": float(bbox[2]), "east": float(bbox[3]),
            "polygon": _polygons(results[0].get("geojson")),
        }
        if area["polygon"] is None:
            logger.warning("No boundary for %s: using its bounding box, neighbours may appear", canonical)
        self._geocode_cache.set(canonical, area)
        return area

    async def _query_overpass(self, query: str) -> dict:
        """POST the query to each Overpass endpoint in turn until one answers.

        A mirror is skipped when it fails in any way: timeouts, connection errors, any HTTP error
        (a 400 also, since mirrors differ in limits), or a 200 answer that is not Overpass JSON
        (for example an HTML anti-bot or maintenance page). Every endpoint is tried once.
        """
        headers = {"User-Agent": settings.nominatim_user_agent}
        endpoints = settings.overpass_endpoints
        last_error: Exception | None = None
        for attempt, url in enumerate(endpoints):
            if attempt:
                await asyncio.sleep(OVERPASS_RETRY_DELAY_SECONDS)
            try:
                async with httpx.AsyncClient(timeout=settings.search_timeout_seconds) as client:
                    response = await client.post(url, data={"data": query}, headers=headers)
                    response.raise_for_status()
                    return _overpass_payload(response)
            except httpx.HTTPStatusError as exc:
                _log_provider_error(exc)
                last_error = exc
            except httpx.TimeoutException as exc:
                logger.warning("OSM provider timeout: host=%s", httpx.URL(url).host)
                last_error = exc
            except httpx.HTTPError as exc:
                _log_provider_error(exc)
                last_error = exc
            except _UnexpectedOverpassAnswer as exc:
                logger.warning("OSM provider answered without Overpass JSON: host=%s %s", httpx.URL(url).host, exc)
                last_error = exc
            if attempt + 1 < len(endpoints):
                logger.info("Trying the next Overpass endpoint: host=%s", httpx.URL(endpoints[attempt + 1]).host)
        if isinstance(last_error, httpx.TimeoutException):
            raise DiscoveryTimeoutError from last_error
        raise DiscoveryProviderError from last_error

    async def search(self, district: str, category: str, limit: int) -> list[dict]:
        if category not in CATEGORY_FILTERS:
            raise ValueError("Categoría no soportada: " + ", ".join(CATEGORY_FILTERS))
        canonical = resolve_lima_district(district)
        if canonical is None:
            raise DiscoveryNotFoundError
        cache_key = (canonical, category, limit)
        cached = self._search_cache.get(cache_key)
        if cached is not None:
            return cached

        area = await self.geocode_district(canonical)
        selector = CATEGORY_FILTERS[category]
        query = build_overpass_query(selector, area, limit)
        async with _overpass_slot:
            payload = await self._query_overpass(query)

        found = []
        for item in payload.get("elements", []):
            tags = item.get("tags", {})
            center = item.get("center", {})
            lat = item.get("lat", center.get("lat"))
            lon = item.get("lon", center.get("lon"))
            if not area_contains(area, lat, lon):
                continue
            found.append({
                "external_id": f'osm:{item.get("type")}:{item.get("id")}',
                "name": tags.get("name", "Negocio sin nombre registrado"),
                "category": tags.get("shop") or tags.get("amenity") or tags.get("office") or tags.get("tourism")
                or tags.get("craft") or tags.get("healthcare") or tags.get("leisure") or "business",
                "address": self._address(tags),
                "latitude": lat, "longitude": lon,
                "phone": tags.get("phone") or tags.get("contact:phone"),
                "email": tags.get("email") or tags.get("contact:email"),
                "website": tags.get("website") or tags.get("contact:website")
                or tags.get("contact:facebook") or tags.get("contact:instagram"),
                "brand": tags.get("brand"),
                "brand_wikidata": tags.get("brand:wikidata"),
                "operator": tags.get("operator"),
                "source_url": f'https://www.openstreetmap.org/{item.get("type")}/{item.get("id")}'
            })
        self._search_cache.set(cache_key, found)
        return found

    @staticmethod
    def _address(tags: dict) -> str | None:
        parts = [tags.get("addr:street"), tags.get("addr:housenumber"), tags.get("addr:suburb"), tags.get("addr:city")]
        value = " ".join(str(part) for part in parts if part)
        return value or None
