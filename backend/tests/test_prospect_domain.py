from datetime import UTC, datetime

import pytest

from app.domain.prospects.entities import Prospect
from app.domain.prospects.normalization import (
    deduplicate_records,
    normalize_discovery_record,
)
from app.domain.prospects.scoring import (
    DEFAULT_PROSPECT_NAME,
    evaluate_confidence,
    score_prospect,
)
from app.domain.prospects.value_objects import (
    DigitalPresence,
    Evidence,
    Location,
    PublicContact,
)

OBSERVED_AT = datetime(2026, 1, 1, tzinfo=UTC)


def record(**overrides) -> dict:
    value = {
        "external_id": "osm:node:1",
        "name": "Negocio Demo",
        "category": "shop",
        "address": "Av. Demo 123",
        "latitude": -12.05,
        "longitude": -77.04,
        "phone": "+51000000000",
        "email": None,
        "website": None,
        "source_url": "https://example.test/1",
    }
    value.update(overrides)
    return value


def test_prospect_entity_validates_identity_and_scores():
    prospect = normalize_discovery_record(record(), "Los Olivos", observed_at=OBSERVED_AT)
    scored = score_prospect(prospect)

    assert isinstance(scored, Prospect)
    assert scored.external_id == "osm:node:1"
    assert scored.evaluation is not None
    assert scored.evaluation.potential_score == 85
    assert scored.evaluation.data_confidence_score == 100


def test_prospect_entity_rejects_empty_identity():
    with pytest.raises(ValueError, match="external_id"):
        normalize_discovery_record(record(external_id=""), "Los Olivos", observed_at=OBSERVED_AT)


def test_normalization_is_deterministic_and_keeps_evidence():
    first = normalize_discovery_record(record(), "Los Olivos", observed_at=OBSERVED_AT)
    second = normalize_discovery_record(record(), "Los Olivos", observed_at=OBSERVED_AT)

    assert first == second
    assert first.location.district == "Los Olivos"
    assert first.contact.phone == "+51000000000"
    assert first.evidence[0].source_name == "OpenStreetMap"
    assert first.evidence[0].observed_at == OBSERVED_AT


def test_deduplication_keeps_last_record_for_each_external_id():
    records = [record(name="First"), record(name="Last"), record(external_id="osm:node:2")]

    result = deduplicate_records(records)

    assert [item["external_id"] for item in result] == ["osm:node:1", "osm:node:2"]
    assert result[0]["name"] == "Last"


def test_scoring_explanation_matches_existing_rules():
    prospect = normalize_discovery_record(record(website="https://example.test"), "Los Olivos", observed_at=OBSERVED_AT)
    scored = score_prospect(prospect)

    assert scored.evaluation is not None
    assert scored.evaluation.potential_score == 65
    assert scored.evaluation.data_confidence_score == 100
    assert scored.evaluation.recommended_services == (
        "Auditoría de presencia digital",
        "Atención y consultas por WhatsApp",
    )
    assert "sitio web registrado" in scored.evaluation.opportunity_summary
    assert "Nombre identificado" in scored.evaluation.confidence.reasons


def test_confidence_reports_missing_considered_information_without_inventing_facts():
    prospect = normalize_discovery_record(
        record(
            name=DEFAULT_PROSPECT_NAME,
            address=None,
            latitude=None,
            longitude=None,
            phone=None,
            source_url=None,
        ),
        "Los Olivos",
        observed_at=OBSERVED_AT,
    )

    confidence = evaluate_confidence(prospect)

    assert confidence.score == 35
    assert confidence.reasons == ()
    assert set(confidence.missing_information) == {
        "nombre identificado",
        "coordenadas completas",
        "dirección",
        "teléfono",
        "URL de fuente",
    }
    assert "website" not in confidence.missing_information


def test_value_objects_are_independent_from_http_and_integrations():
    prospect = Prospect(
        external_id="manual:1",
        name="Negocio Manual",
        category=None,
        contact=PublicContact(),
        location=Location(district="Los Olivos"),
        digital_presence=DigitalPresence(),
        evidence=(Evidence("manual", None, OBSERVED_AT),),
    )

    assert prospect.location.district == "Los Olivos"
    assert prospect.evaluation is None
