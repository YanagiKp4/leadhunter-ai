from datetime import UTC, datetime

import pytest

from app.agents.graph import prospect_graph
from app.domain.prospects.contacts import profile_network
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
    assert "One page" in evaluation.recommended_services
    assert evaluation.potential_score == 75
    assert 0 <= evaluation.data_confidence_score <= 100


def test_empty_input():
    assert prospect_graph.invoke({"prospects": []})["prospects"] == []


def test_graph_rejects_raw_records():
    with pytest.raises(ValueError, match="normalized domain prospects"):
        prospect_graph.invoke({"prospects": [record()]})


def test_potential_reasons_explain_every_point():
    evaluation = score_prospect(normalized()).evaluation
    assert evaluation.potential_reasons == (
        "Base por ser un negocio con datos públicos (+25)",
        "Sin sitio web registrado, por verificar (+25)",
        "Tiene teléfono fijo o correo para contactarlo (+10)",
        "Rubro con demo para mostrar (+10)",
        "Tiene dirección (+5)",
    )
    points = sum(int(r.rsplit("(+", 1)[1].rstrip(")")) for r in evaluation.potential_reasons if "(+" in r)
    assert points == evaluation.potential_score


def test_potential_reasons_with_website_and_no_contact():
    evaluation = score_prospect(normalized(website="https://demo.pe", phone=None, category=None)).evaluation
    assert evaluation.potential_score == 30
    assert "Ya tiene sitio web registrado (sin bonificación; conviene auditarlo)" in evaluation.potential_reasons
    assert "Sin teléfono ni correo públicos (sin bonificación)" in evaluation.potential_reasons


def test_a_reachable_business_with_only_social_networks_scores_highest():
    evaluation = score_prospect(normalized(
        website="https://www.facebook.com/demo", phone="+51987654321", source_confidence=0.95,
    )).evaluation
    assert evaluation.potential_score == 100
    assert "One page" in evaluation.recommended_services
    assert any("WhatsApp" in reason for reason in evaluation.potential_reasons)


@pytest.mark.parametrize(("url", "network"), [
    ("https://www.facebook.com/demo", "facebook"),
    ("m.facebook.com/demo", "facebook"),
    ("https://wa.me/51987654321", "whatsapp"),
    ("https://api.whatsapp.com/send?phone=51987654321", "whatsapp"),
    ("https://www.google.com.pe/search?q=demo", "google"),
    ("https://www.google.com/maps/place/Demo", "google"),
    ("https://sites.google.com/view/demo", None),
    ("https://notfacebook.com", None),
    ("https://demo.pe/?ref=facebook.com", None),
    ("http://[roto", None),
    (None, None),
])
def test_profiles_and_chats_are_not_a_website(url, network):
    assert profile_network(url) == network
