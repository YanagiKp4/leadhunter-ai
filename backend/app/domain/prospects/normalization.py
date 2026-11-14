from collections.abc import Iterable, Mapping
from datetime import UTC, datetime

from app.domain.prospects.entities import Prospect
from app.domain.prospects.value_objects import (
    DigitalPresence,
    Evidence,
    Location,
    PublicContact,
)


def deduplicate_records(records: Iterable[Mapping[str, object]]) -> list[Mapping[str, object]]:
    """Keep the last record for each external ID, preserving dict order."""
    unique = {record["external_id"]: record for record in records}
    return list(unique.values())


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
            source_name=source_name,
            source_url=_optional_string(record.get("source_url")),
            observed_at=observed_at or datetime.now(UTC),
        ),),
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
