import math
import re
import unicodedata
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime

from app.domain.prospects.contacts import is_social_profile
from app.domain.prospects.entities import Prospect
from app.domain.prospects.value_objects import (
    DigitalPresence,
    Evidence,
    Location,
    PublicContact,
)

# OSM often maps the same business twice (a node for the shop and a way for its building).
SAME_PLACE_MAX_METERS = 75.0
_MERGEABLE_FIELDS = ("category", "address", "phone", "email", "website", "source_url")


def deduplicate_records(records: Iterable[Mapping[str, object]]) -> list[Mapping[str, object]]:
    """Drop repeated external IDs (last wins), then merge records of the same named place.

    Two records are the same place when their normalized names match and their coordinates are
    within SAME_PLACE_MAX_METERS (or, without coordinates, when their normalized addresses match).
    The most complete record is kept and its empty fields are filled from the duplicate.
    """
    by_id = {record["external_id"]: record for record in records}
    merged: list[dict[str, object]] = []
    by_name: dict[str, list[int]] = {}
    for record in by_id.values():
        same_name = by_name.setdefault(_name_key(record.get("name")), [])
        match = next((index for index in same_name if _same_place(merged[index], record)), None)
        if match is None:
            same_name.append(len(merged))
            merged.append(dict(record))
        else:
            merged[match] = _merge(merged[match], record)
    return merged


def _name_key(value: object) -> str:
    if not isinstance(value, str):
        return ""
    decomposed = unicodedata.normalize("NFKD", value)
    plain = "".join(char for char in decomposed if not unicodedata.combining(char)).casefold()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", plain).split())


def _coords(record: Mapping[str, object]) -> tuple[float, float] | None:
    lat, lon = record.get("latitude"), record.get("longitude")
    if isinstance(lat, (int, float)) and isinstance(lon, (int, float)):
        return float(lat), float(lon)
    return None


def _distance_meters(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6_371_000 * math.asin(math.sqrt(h))


def _same_place(a: Mapping[str, object], b: Mapping[str, object]) -> bool:
    name = _name_key(a.get("name"))
    if not name or name != _name_key(b.get("name")):
        return False
    coords_a, coords_b = _coords(a), _coords(b)
    if coords_a and coords_b:
        return _distance_meters(coords_a, coords_b) <= SAME_PLACE_MAX_METERS
    address = _name_key(a.get("address"))
    return bool(address) and coords_a is None and coords_b is None and address == _name_key(b.get("address"))


def _completeness(record: Mapping[str, object]) -> int:
    return sum(1 for field in (*_MERGEABLE_FIELDS, "latitude") if record.get(field))


def _merge(kept: dict[str, object], other: Mapping[str, object]) -> dict[str, object]:
    primary, secondary = (kept, other) if _completeness(kept) >= _completeness(other) else (dict(other), kept)
    for field in (*_MERGEABLE_FIELDS, "latitude", "longitude"):
        if primary.get(field) in (None, "") and secondary.get(field) not in (None, ""):
            primary[field] = secondary[field]
    if is_social_profile(primary.get("website")) and secondary.get("website"):
        primary["website"] = secondary["website"]  # a real site beats a social profile
    return primary


def normalize_discovery_record(
    record: Mapping[str, object],
    district: str,
    *,
    source_name: str = "OpenStreetMap",
    observed_at: datetime | None = None,
) -> Prospect:
    return Prospect(
        external_id=_required_string(record, "external_id"),
        name=_required_string(record, "name"),
        category=_optional_string(record.get("category")),
        contact=PublicContact(
            phone=_optional_string(record.get("phone")),
            email=_optional_string(record.get("email")),
        ),
        location=Location(
            district=district,
            address=_optional_string(record.get("address")),
            latitude=_optional_float(record.get("latitude")),
            longitude=_optional_float(record.get("longitude")),
        ),
        digital_presence=DigitalPresence(website=_optional_string(record.get("website"))),
        evidence=(Evidence(
            source_name=_optional_string(record.get("source_name")) or source_name,
            source_url=_optional_string(record.get("source_url")),
            observed_at=observed_at or datetime.now(UTC),
        ),),
        source_confidence=_optional_float(record.get("source_confidence")),
    )


def _required_string(record: Mapping[str, object], field: str) -> str:
    value = record.get(field)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Discovery record requires a non-empty {field}")
    return value


def _optional_string(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _optional_float(value: object) -> float | None:
    return float(value) if isinstance(value, (int, float)) else None
