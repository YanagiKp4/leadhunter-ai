"""Overture Maps places: free open data (monthly GeoParquet on S3) with phones and social profiles.

License CDLA-Permissive-2.0 / Apache-2.0, no key needed: https://docs.overturemaps.org/guides/places
DuckDB reads only the parts of the files that cover the district; the result is kept on disk.
"""

import asyncio
import json
import logging
import re
import time
from collections.abc import Awaitable, Callable
from pathlib import Path

import duckdb
import httpx

from app.core.config import settings
from app.domain.geography import resolve_lima_district
from app.domain.geography.boundary import area_contains
from app.domain.prospects.contacts import is_social_profile, whatsapp_number
from app.services.discovery import (
    SUPPORTED_DISCOVERY_CATEGORIES,
    DiscoveryNotFoundError,
    DiscoveryProviderError,
    DiscoveryRecord,
)

logger = logging.getLogger(__name__)

SOURCE_NAME = "Overture Maps"
BUCKET = "overturemaps-us-west-2"
REGION = "us-west-2"

# First level of Overture's taxonomy -> search category. Groups that are not listed (schools,
# churches, parks, government...) are not businesses that buy a website, so they are left out.
GROUP_CATEGORIES = {
    "food_and_drink": "restaurant",
    "shopping": "shop",
    "health_care": "healthcare",
    "services_and_business": "office",
    "lodging": "hotel",
    "lifestyle_services": "other",
}
# Businesses inside groups that are otherwise left out.
EXTRA_CATEGORIES = frozenset({
    "automotive_service", "vehicle_service", "travel_service", "gym", "fitness_studio", "sport_or_fitness_facility",
})
# Overture names -> the OpenStreetMap words the rest of the app already understands (chains, offers).
CATEGORY_NAMES = {
    "casual_eatery": "restaurant", "food_and_drink": "restaurant", "fast_food_restaurant": "fast_food",
    "coffee_shop": "cafe", "smoothie_juice_bar": "cafe", "lounge": "bar",
    "personal_or_beauty_service": "beauty", "food_service": "restaurant",
    "fashion_and_apparel_store": "clothes", "hardware_home_and_garden_store": "hardware",
    "food_and_beverage_store": "convenience", "convenience_store": "convenience",
    "electronics_store": "electronics", "pharmacy_and_drug_store": "pharmacy", "shopping": "shop",
    "dental_clinic": "dentist", "vision_or_eye_care_clinic": "optician",
    "lodging": "hotel", "private_lodging": "guest_house", "bed_and_breakfast": "guest_house",
    "attorney_or_law_firm": "lawyer", "legal_service": "lawyer", "real_estate_service": "estate_agent",
    "professional_service": "company", "corporate_or_business_office": "company", "b2b_service": "company",
    "automotive_service": "car_repair",
    # corporate: chains.py hides these
    "bank_or_credit_union": "bank", "shopping_mall": "mall", "superstore": "supermarket",
    "warehouse_club_store": "supermarket", "vehicle_dealer": "car", "auto_dealer": "car",
    "telecommunications_service": "telecommunication", "wholesaler": "wholesale",
}

QUERY = """
select id, names.primary, basic_category, taxonomy.hierarchy[1], phones, websites, socials, emails,
       addresses[1].freeform, confidence, bbox.xmin, bbox.ymin, brand.names.primary, brand.wikidata,
       sources[1].dataset, sources[1].record_id
from read_parquet(?)
where bbox.xmin between ? and ? and bbox.ymin between ? and ?
  and confidence >= ? and names.primary is not null
  and coalesce(operating_status, 'open') = 'open'
order by confidence desc, id
"""


def latest_release() -> str:
    """Overture deletes old releases after a while, so the newest one is looked up every time."""
    response = httpx.get(
        f"https://{BUCKET}.s3.amazonaws.com/",
        params={"list-type": "2", "prefix": "release/", "delimiter": "/"}, timeout=30,
    )
    response.raise_for_status()
    releases = re.findall(r"<Prefix>release/([\w.-]+)/</Prefix>", response.text)
    if not releases:
        raise DiscoveryProviderError("no Overture release found")
    return max(releases)


def query_places(area: dict) -> list[tuple]:
    path = f"s3://{BUCKET}/release/{latest_release()}/theme=places/type=place/*"
    with duckdb.connect() as connection:
        connection.execute(f"install httpfs; load httpfs; set s3_region='{REGION}'")
        return connection.execute(QUERY, [
            path, area["west"], area["east"], area["south"], area["north"], settings.overture_min_confidence,
        ]).fetchall()


def _search_category(group: str | None, category: str | None) -> str | None:
    if group in GROUP_CATEGORIES:
        return GROUP_CATEGORIES[group]
    return "other" if category in EXTRA_CATEGORIES else None


def to_record(row: tuple) -> dict | None:
    """Overture row -> discovery record plus its search category; None if it is not a target business."""
    (place_id, name, category, group, phones, websites, socials, emails,
     address, confidence, lon, lat, brand, brand_wikidata, dataset, record_id) = row
    search_category = _search_category(group, category)
    if search_category is None or not name.strip():
        return None
    phones = phones or []
    links = [*(websites or []), *(socials or [])]
    return {
        "external_id": f"overture:{place_id}",
        "name": name.strip(),
        "category": CATEGORY_NAMES.get(category, category),
        "address": address,
        "latitude": lat, "longitude": lon,
        "phone": next((phone for phone in phones if whatsapp_number(phone)), phones[0] if phones else None),
        "email": emails[0] if emails else None,
        # A social profile is kept as the website only when there is no site: the app reads it as "only social".
        "website": next((url for url in links if not is_social_profile(url)), links[0] if links else None),
        "brand": brand, "brand_wikidata": brand_wikidata, "operator": None,
        "source_name": SOURCE_NAME,
        "source_url": f"https://www.facebook.com/{record_id}" if dataset == "meta" and record_id else None,
        "source_confidence": confidence,
        "search_category": search_category,
    }


class OvertureDiscoveryProvider:
    def __init__(
        self,
        geocode: Callable[[str], Awaitable[dict]],
        *,
        cache_dir: str | Path | None = None,
        query: Callable[[dict], list[tuple]] = query_places,
    ) -> None:
        self._geocode = geocode
        self._cache_dir = Path(cache_dir or settings.overture_cache_dir)
        self._query = query
        self._lock = asyncio.Lock()

    def _cache_path(self, district: str) -> Path:
        return self._cache_dir / f"{district}_{settings.overture_min_confidence}.json"

    def _read_cache(self, district: str) -> list[dict] | None:
        path = self._cache_path(district)
        try:
            if time.time() - path.stat().st_mtime > settings.overture_cache_days * 86400:
                return None
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def _write_cache(self, district: str, records: list[dict]) -> None:
        try:
            self._cache_dir.mkdir(parents=True, exist_ok=True)
            self._cache_path(district).write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
        except OSError:
            logger.warning("Overture cache could not be written")

    async def _district_records(self, district: str) -> list[dict]:
        async with self._lock:
            cached = self._read_cache(district)
            if cached is not None:
                return cached
            area = await self._geocode(district)
            try:
                rows = await asyncio.to_thread(self._query, area)
            except (duckdb.Error, httpx.HTTPError) as exc:
                logger.warning("Overture query failed: error_type=%s", type(exc).__name__)
                raise DiscoveryProviderError from exc
            records = [
                record for record in map(to_record, rows)
                if record and area_contains(area, record["latitude"], record["longitude"])
            ]
            if records:
                self._write_cache(district, records)
            return records

    async def search(self, *, district: str, category: str, limit: int) -> list[DiscoveryRecord]:
        if category not in SUPPORTED_DISCOVERY_CATEGORIES:
            raise ValueError("Categoría no soportada: " + ", ".join(sorted(SUPPORTED_DISCOVERY_CATEGORIES)))
        canonical = resolve_lima_district(district)
        if canonical is None:
            raise DiscoveryNotFoundError
        records = await self._district_records(canonical)
        return [item for item in records if category in ("all", item["search_category"])][:limit]
