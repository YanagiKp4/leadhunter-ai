from urllib.parse import quote

import httpx

from app.core.config import settings
from app.services.discovery import (
    DiscoveryNotFoundError,
    DiscoveryProviderError,
    DiscoveryTimeoutError,
)

CATEGORY_FILTERS = {
    "all": ('nwr["shop"]["name"]; nwr["amenity"~"restaurant|cafe|fast_food|bar|pharmacy|clinic|doctors|dentist|bank|fuel|car_repair"]["name"]; ''nwr["office"]["name"]; nwr["craft"]["name"]; nwr["healthcare"]["name"]; ''nwr["tourism"~"hotel|guest_house|hostel"]["name"]; nwr["leisure"~"fitness_centre|sports_centre"]["name"]; '),
    "restaurant": 'nwr["amenity"~"restaurant|cafe|fast_food|bar"]["name"];',
    "shop": 'nwr["shop"]["name"];',
    "healthcare": 'nwr["amenity"~"clinic|doctors|dentist|pharmacy"]["name"];',
    "office": 'nwr["office"]["name"];',
    "hotel": 'nwr["tourism"~"hotel|guest_house|hostel"]["name"];',
}

class OSMDiscoveryProvider:
    async def geocode_district(self, district: str) -> dict:
        url = f"{settings.nominatim_base_url}/search?q={quote(district + ', Lima, Peru')}&format=jsonv2&limit=1"
        headers = {"User-Agent": settings.nominatim_user_agent}
        try:
            async with httpx.AsyncClient(timeout=settings.search_timeout_seconds) as client:
                response = await client.get(url, headers=headers)
                response.raise_for_status()
                results = response.json()
        except httpx.TimeoutException as exc:
            raise DiscoveryTimeoutError from exc
        except httpx.HTTPError as exc:
            raise DiscoveryProviderError from exc
        if not results:
            raise DiscoveryNotFoundError
        bbox = results[0].get("boundingbox")
        if not bbox or len(bbox) != 4:
            raise DiscoveryNotFoundError
        return {
            "south": float(bbox[0]), "north": float(bbox[1]),
            "west": float(bbox[2]), "east": float(bbox[3])
        }

    async def search(self, district: str, category: str, limit: int) -> list[dict]:
        if category not in CATEGORY_FILTERS:
            raise ValueError("Categoría no soportada: " + ", ".join(CATEGORY_FILTERS))
        area = await self.geocode_district(district)
        selector = CATEGORY_FILTERS[category]
        query = (
            "[out:json][timeout:35];( " + selector + " )"
            f'({area["south"]},{area["west"]},{area["north"]},{area["east"]});'
            f'out center tags {min(limit, settings.search_max_results)};'
        )
        headers = {"User-Agent": settings.nominatim_user_agent}
        try:
            async with httpx.AsyncClient(timeout=settings.search_timeout_seconds) as client:
                response = await client.post(settings.overpass_url, data={"data": query}, headers=headers)
                response.raise_for_status()
                payload = response.json()
        except httpx.TimeoutException as exc:
            raise DiscoveryTimeoutError from exc
        except httpx.HTTPError as exc:
            raise DiscoveryProviderError from exc

        found = []
        for item in payload.get("elements", []):
            tags = item.get("tags", {})
            center = item.get("center", {})
            lat = item.get("lat", center.get("lat"))
            lon = item.get("lon", center.get("lon"))
            found.append({
                "external_id": f'osm:{item.get("type")}:{item.get("id")}',
                "name": tags.get("name", "Negocio sin nombre registrado"),
                "category": tags.get("shop") or tags.get("amenity") or tags.get("office") or tags.get("tourism") or "business",
                "address": self._address(tags),
                "latitude": lat, "longitude": lon,
                "phone": tags.get("phone") or tags.get("contact:phone"),
                "email": tags.get("email") or tags.get("contact:email"),
                "website": tags.get("website") or tags.get("contact:website"),
                "source_url": f'https://www.openstreetmap.org/{item.get("type")}/{item.get("id")}'
            })
        return found

    @staticmethod
    def _address(tags: dict) -> str | None:
        parts = [tags.get("addr:street"), tags.get("addr:housenumber"), tags.get("addr:suburb"), tags.get("addr:city")]
        value = " ".join(str(part) for part in parts if part)
        return value or None
