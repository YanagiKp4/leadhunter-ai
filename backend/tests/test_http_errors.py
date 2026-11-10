import logging

import httpx
from fastapi.testclient import TestClient

from app.main import app
from app.routers import prospects as prospects_router

client = TestClient(app, raise_server_exceptions=False)


def test_internal_exception_is_not_exposed(monkeypatch, caplog):
    secret_message = "DB_PASSWORD=fake-internal-secret"

    async def failing_pipeline(*args, **kwargs):
        raise RuntimeError(secret_message)

    monkeypatch.setattr(prospects_router, "run_prospect_pipeline", failing_pipeline)
    caplog.set_level(logging.ERROR, logger=prospects_router.__name__)

    response = client.post(
        "/api/v1/prospects/search",
        json={"district": "Los Olivos", "category": "all", "limit": 3},
    )

    assert response.status_code == 500
    assert response.json() == {"detail": "No se pudo completar la búsqueda."}
    assert secret_message not in response.text
    assert secret_message not in caplog.text
    assert "Traceback" not in response.text


def test_provider_http_error_returns_safe_502(monkeypatch):
    async def failing_pipeline(*args, **kwargs):
        raise httpx.HTTPError("Authorization: Bearer fake-provider-secret")

    monkeypatch.setattr(prospects_router, "run_prospect_pipeline", failing_pipeline)

    response = client.post(
        "/api/v1/prospects/search",
        json={"district": "Los Olivos", "category": "all", "limit": 3},
    )

    assert response.status_code == 502
    assert response.json() == {"detail": "No se pudo completar la consulta al proveedor externo."}
    assert "fake-provider-secret" not in response.text


def test_invalid_category_returns_422(monkeypatch):
    async def unexpected_pipeline(*args, **kwargs):
        raise AssertionError("the pipeline must not run for an invalid category")

    monkeypatch.setattr(prospects_router, "run_prospect_pipeline", unexpected_pipeline)

    response = client.post(
        "/api/v1/prospects/search",
        json={"district": "Los Olivos", "category": "unknown", "limit": 3},
    )

    assert response.status_code == 422
    assert response.json() == {"detail": "La categoría solicitada no es válida."}


def test_district_not_found_returns_404(monkeypatch):
    async def failing_pipeline(*args, **kwargs):
        raise ValueError("No se encontró el distrito: Distrito Ficticio")

    monkeypatch.setattr(prospects_router, "run_prospect_pipeline", failing_pipeline)

    response = client.post(
        "/api/v1/prospects/search",
        json={"district": "Distrito Ficticio", "category": "all", "limit": 3},
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "No se encontró el distrito solicitado."}


def test_unclassified_value_error_returns_500_without_details(monkeypatch):
    secret_message = "internal-parser-key=fake-secret"

    async def failing_pipeline(*args, **kwargs):
        raise ValueError(secret_message)

    monkeypatch.setattr(prospects_router, "run_prospect_pipeline", failing_pipeline)

    response = client.post(
        "/api/v1/prospects/search",
        json={"district": "Los Olivos", "category": "all", "limit": 3},
    )

    assert response.status_code == 500
    assert response.json() == {"detail": "No se pudo completar la búsqueda."}
    assert secret_message not in response.text


def test_timeout_returns_504(monkeypatch):
    async def failing_pipeline(*args, **kwargs):
        raise TimeoutError("internal timeout detail")

    monkeypatch.setattr(prospects_router, "run_prospect_pipeline", failing_pipeline)

    response = client.post(
        "/api/v1/prospects/search",
        json={"district": "Los Olivos", "category": "all", "limit": 3},
    )

    assert response.status_code == 504
    assert response.json() == {"detail": "El proveedor externo tardó demasiado en responder."}


def test_validation_errors_remain_client_visible():
    response = client.post(
        "/api/v1/prospects/search",
        json={"district": "L", "category": "all", "limit": 0},
    )

    assert response.status_code == 422
    assert "detail" in response.json()
    assert "Traceback" not in response.text
