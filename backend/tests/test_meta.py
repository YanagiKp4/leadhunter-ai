from fastapi.testclient import TestClient

from app.core.dependencies import get_supabase
from app.main import app


def test_meta_lists_catalogs_in_memory_mode():
    app.dependency_overrides[get_supabase] = lambda: None
    try:
        with TestClient(app) as client:
            response = client.get("/api/v1/meta")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    assert len(body["districts"]) == 43
    assert "Los Olivos" in body["districts"]
    assert body["categories"][0] == {"value": "all", "label": "Todas"}
    assert {c["value"] for c in body["categories"]} >= {"restaurant", "shop", "hotel"}
    assert body["lead_statuses"][0] == {"value": "new", "label": "Nuevo"}
    assert body["storage"] == "memory"
    assert isinstance(body["llm_enabled"], bool)
