import pytest
from fastapi.testclient import TestClient

from app.core.dependencies import get_discovery_provider
from app.main import app


class FakeDiscoveryProvider:
    async def search(self, district: str, category: str, limit: int) -> list[dict]:
        return [{
            "external_id": "fake:business:1",
            "name": "Negocio Simulado",
            "category": category,
            "address": "Av. Simulada 123",
            "latitude": -12.05,
            "longitude": -77.04,
            "phone": "+51000000000",
            "email": None,
            "website": None,
            "source_url": "https://example.test/business/1",
        }]


@pytest.fixture
def client():
    app.dependency_overrides[get_discovery_provider] = FakeDiscoveryProvider
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def test_health_contract(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "leadhunter-ai"}


def test_search_success_contract_with_simulated_provider(client):
    response = client.post(
        "/api/v1/prospects/search",
        json={"district": "Los Olivos", "category": "shop", "limit": 10},
    )

    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == {
        "district", "category", "total_found", "prospects", "excluded_chains", "source", "notice",
    }
    assert payload["district"] == "Los Olivos"
    assert payload["category"] == "shop"
    assert payload["total_found"] == 1
    assert payload["source"] == "OpenStreetMap / Overpass"
    assert len(payload["prospects"]) == 1

    prospect = payload["prospects"][0]
    assert prospect["external_id"] == "fake:business:1"
    assert prospect["name"] == "Negocio Simulado"
    assert prospect["district"] == "Los Olivos"
    assert 0 <= prospect["potential_score"] <= 100
    assert 0 <= prospect["data_confidence_score"] <= 100
    assert prospect["evidence"][0]["source_name"] == "OpenStreetMap"
    assert prospect["score_reasons"][0].startswith("Base por ser un negocio")
    assert prospect["missing_data"] == []


@pytest.mark.parametrize(
    ("payload", "field"),
    [
        ({"district": "L", "category": "all", "limit": 10}, "district"),
        ({"district": "Los Olivos", "category": "all", "limit": 0}, "limit"),
        ({"district": "Los Olivos", "category": "all", "limit": 101}, "limit"),
    ],
)
def test_search_request_validation(client, payload, field):
    response = client.post("/api/v1/prospects/search", json=payload)

    assert response.status_code == 422
    assert any(error["loc"][-1] == field for error in response.json()["detail"])
