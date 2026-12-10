from datetime import UTC, datetime

import pytest

from app.agents.graph import prospect_graph
from app.domain.prospects.normalization import normalize_discovery_record
from app.domain.prospects.scoring import score_prospect

OBSERVED = datetime(2026, 1, 1, tzinfo=UTC)


def record(**overrides):
    base = {
        "external_id": "osm:node:1", "name": "Tienda Demo", "category": "shop",
        "website": None, "phone": "+51000000000", "email": None,
        "latitude": -11.99, "longitude": -77.06, "address": "Av. Demo",
        "source_url": "https://www.openstreetmap.org/node/1",
    }
    return {**base, **overrides}


def normalized(**overrides):
    return normalize_discovery_record(record(**overrides), "Los Olivos", observed_at=OBSERVED)


def test_missing_website_is_flagged_as_opportunity():
    result = prospect_graph.invoke({"prospects": [normalized()]})
    evaluation = result["prospects"][0].evaluation
    assert "Página web" in evaluation.recommended_services
    assert evaluation.potential_score == 85
    assert 0 <= evaluation.data_confidence_score <= 100


def test_empty_input():
    assert prospect_graph.invoke({"prospects": []})["prospects"] == []


def test_graph_rejects_raw_records():
    with pytest.raises(ValueError, match="normalized domain prospects"):
        prospect_graph.invoke({"prospects": [record()]})


def test_potential_reasons_explain_every_point():
    evaluation = score_prospect(normalized()).evaluation
    assert evaluation.potential_reasons == (
        "Base por ser un negocio con datos públicos (+45)",
        "Sin sitio web registrado: oportunidad digital clara (+20)",
        "Tiene teléfono o correo para contactarlo (+10)",
        "Rubro identificado (+10)",
    )
    points = sum(int(r.rsplit("(+", 1)[1].rstrip(")")) for r in evaluation.potential_reasons if "(+" in r)
    assert points == evaluation.potential_score


def test_potential_reasons_with_website_and_no_contact():
    evaluation = score_prospect(normalized(website="https://demo.pe", phone=None, category=None)).evaluation
    assert evaluation.potential_score == 45
    assert "Ya tiene sitio web registrado (sin bonificación; conviene auditarlo)" in evaluation.potential_reasons
    assert "Sin teléfono ni correo públicos (sin bonificación)" in evaluation.potential_reasons
