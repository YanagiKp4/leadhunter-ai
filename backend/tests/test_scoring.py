from app.agents.graph import prospect_graph


def test_missing_website_is_flagged_as_opportunity():
    result = prospect_graph.invoke({"raw_prospects": [{
        "external_id": "osm:node:1", "name": "Tienda Demo", "category": "shop",
        "website": None, "phone": "+51000000000", "email": None,
        "latitude": -11.99, "longitude": -77.06, "address": "Av. Demo",
        "source_url": "https://www.openstreetmap.org/node/1"
    }]})
    prospect = result["prospects"][0]
    assert "Página web" in prospect["recommended_services"]
    assert 0 <= prospect["potential_score"] <= 100
    assert 0 <= prospect["data_confidence_score"] <= 100

def test_empty_input():
    assert prospect_graph.invoke({"raw_prospects": []})["prospects"] == []
