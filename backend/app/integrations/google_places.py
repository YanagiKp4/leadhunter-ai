"""Optional Google Places API (New) lookup: the business's Google Maps listing.

One Text Search call per lead. The field mask decides the billing SKU: contact fields
(phone, website, hours, rating) are "Text Search Enterprise", reviews make it
"Enterprise + Atmosphere". Both had a free cap of 1,000 calls per month in 2026-12
(https://developers.google.com/maps/billing-and-pricing/pricing). A local monthly
counter stops calls at GOOGLE_PLACES_MONTHLY_LIMIT so the free cap is not exceeded.
"""

import json
import logging
from datetime import UTC, datetime
from pathlib import Path

import httpx

from app.core.config import settings
from app.domain.prospects.normalization import _distance_meters, _name_key
from app.schemas.enrichment import PlaceInfo, PlaceReview

logger = logging.getLogger(__name__)

SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"
BASE_FIELDS = (
    "places.id", "places.displayName", "places.formattedAddress", "places.location",
    "places.googleMapsUri", "places.businessStatus", "places.primaryTypeDisplayName",
    "places.nationalPhoneNumber", "places.internationalPhoneNumber", "places.websiteUri",
    "places.regularOpeningHours", "places.rating", "places.userRatingCount",
)
REVIEW_FIELDS = ("places.reviews", "places.editorialSummary")
BIAS_RADIUS_METERS = 300.0
MAX_MATCH_METERS = 500.0
MAX_REVIEWS = 3


class PlacesError(Exception):
    """Google Places could not be queried."""


class PlacesLimitReachedError(PlacesError):
    """The local monthly limit was reached; no call was made."""


class MonthlyUsageCounter:
    """Counts calls per calendar month in a small JSON file (survives restarts)."""

    def __init__(self, path: str, limit: int) -> None:
        self._path = Path(path)
        self._limit = limit

    def _read(self) -> dict:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def used(self) -> int:
        data = self._read()
        return int(data.get("count", 0)) if data.get("month") == _month() else 0

    def take(self) -> None:
        used = self.used()
        if used >= self._limit:
            raise PlacesLimitReachedError(f"monthly limit of {self._limit} calls reached")
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps({"month": _month(), "count": used + 1}), encoding="utf-8")


def _month() -> str:
    return datetime.now(UTC).strftime("%Y-%m")


def _same_business(name: str, lat: float | None, lon: float | None, place: dict) -> bool:
    wanted = set(_name_key(name).split())
    found = set(_name_key((place.get("displayName") or {}).get("text")).split())
    if not wanted or not found:
        return False
    overlap = len(wanted & found) / min(len(wanted), len(found))
    location = place.get("location") or {}
    if lat is not None and lon is not None and "latitude" in location:
        distance = _distance_meters((lat, lon), (location["latitude"], location["longitude"]))
        return distance <= MAX_MATCH_METERS and overlap >= 0.5
    return overlap >= 0.75


def _to_place_info(place: dict) -> PlaceInfo:
    reviews = [
        PlaceReview(
            rating=review.get("rating"),
            text=((review.get("text") or {}).get("text") or "")[:500],
            when=review.get("relativePublishTimeDescription"),
        )
        for review in (place.get("reviews") or [])[:MAX_REVIEWS]
    ]
    return PlaceInfo(
        place_id=place["id"],
        name=(place.get("displayName") or {}).get("text"),
        address=place.get("formattedAddress"),
        phone=place.get("nationalPhoneNumber"),
        international_phone=place.get("internationalPhoneNumber"),
        website=place.get("websiteUri"),
        google_maps_url=place.get("googleMapsUri"),
        business_status=place.get("businessStatus"),
        primary_type=(place.get("primaryTypeDisplayName") or {}).get("text"),
        rating=place.get("rating"),
        user_rating_count=place.get("userRatingCount"),
        opening_hours=list((place.get("regularOpeningHours") or {}).get("weekdayDescriptions") or []),
        editorial_summary=(place.get("editorialSummary") or {}).get("text"),
        reviews=reviews,
    )


class GooglePlacesClient:
    def __init__(
        self,
        api_key: str,
        *,
        include_reviews: bool = False,
        counter: MonthlyUsageCounter | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout_seconds: float = 15,
    ) -> None:
        self._api_key = api_key
        self._fields = BASE_FIELDS + (REVIEW_FIELDS if include_reviews else ())
        self._counter = counter or MonthlyUsageCounter(
            settings.google_places_usage_path, settings.google_places_monthly_limit,
        )
        self._transport = transport
        self._timeout = timeout_seconds

    async def find_business(
        self, name: str, district: str, latitude: float | None = None, longitude: float | None = None,
    ) -> PlaceInfo | None:
        body: dict = {
            "textQuery": f"{name}, {district}, Lima, Perú",
            "languageCode": "es",
            "regionCode": "PE",
            "pageSize": 1,
        }
        if latitude is not None and longitude is not None:
            body["locationBias"] = {"circle": {
                "center": {"latitude": latitude, "longitude": longitude},
                "radius": BIAS_RADIUS_METERS,
            }}
        self._counter.take()
        headers = {"X-Goog-Api-Key": self._api_key, "X-Goog-FieldMask": ",".join(self._fields)}
        try:
            async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as client:
                response = await client.post(SEARCH_URL, json=body, headers=headers)
                response.raise_for_status()
                places = response.json().get("places") or []
        except httpx.HTTPStatusError as exc:
            logger.warning("Google Places error: status=%s", exc.response.status_code)
            raise PlacesError(f"Google Places answered {exc.response.status_code}") from exc
        except (httpx.HTTPError, ValueError, AttributeError) as exc:
            raise PlacesError("Google Places could not be reached") from exc
        if not places or not _same_business(name, latitude, longitude, places[0]):
            return None
        return _to_place_info(places[0])


def build_places_client() -> GooglePlacesClient | None:
    if settings.google_places_api_key is None:
        return None
    return GooglePlacesClient(
        settings.google_places_api_key.get_secret_value(),
        include_reviews=settings.google_places_include_reviews,
    )
