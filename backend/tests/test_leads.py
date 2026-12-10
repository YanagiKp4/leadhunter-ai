import asyncio

import pytest
from fastapi.testclient import TestClient

from app.core.dependencies import get_lead_repository, get_supabase
from app.integrations.supabase_rest import SupabaseAuthError
from app.main import app
from app.repositories.leads import (
    AccessContext,
    InMemoryLeadRepository,
    SupabaseLeadRepository,
)

TENANT = "a0000000-0000-4000-8000-000000000001"


def prospect(external_id: str, score: int = 80) -> dict:
    return {
        "external_id": external_id, "name": f"Negocio {external_id}", "category": "shop",
        "district": "Los Olivos", "phone": "+51000000000",
        "potential_score": score, "data_confidence_score": 70,
        "recommended_services": ["Página web"], "opportunity_summary": "Sin web registrada.",
    }


@pytest.fixture
def memory_client():
    repository = InMemoryLeadRepository()
    app.dependency_overrides[get_lead_repository] = lambda: repository
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_memory_mode_save_list_update_flow(memory_client):
    saved = memory_client.post("/api/v1/leads", json={"prospects": [prospect("a"), prospect("b", 60)]})
    assert saved.json() == {"saved": 2, "storage": "memory"}

    updated = memory_client.patch("/api/v1/leads/a", json={"lead_status": "contacted", "lead_notes": "Llamar jueves"})
    assert updated.status_code == 200
    assert updated.json()["lead_status_label"] == "Contactado"

    memory_client.post("/api/v1/leads", json={"prospects": [prospect("a", 95)]})
    listed = memory_client.get("/api/v1/leads", params={"status": "contacted"}).json()
    assert listed["total"] == 1
    lead = listed["leads"][0]
    assert lead["external_id"] == "a"
    assert lead["lead_notes"] == "Llamar jueves"
    assert lead["potential_score"] == 95

    assert memory_client.get("/api/v1/leads").json()["total"] == 2


def test_update_validation_and_not_found(memory_client):
    assert memory_client.patch("/api/v1/leads/x", json={"lead_status": "contacted"}).status_code == 404
    assert memory_client.patch("/api/v1/leads/x", json={}).status_code == 422
    assert memory_client.patch("/api/v1/leads/x", json={"lead_status": "maybe"}).status_code == 422
    assert memory_client.get("/api/v1/leads", params={"status": "maybe"}).status_code == 422


class FakeSupabase:
    def __init__(self, fail_auth: bool = False):
        self.calls: list[dict] = []
        self.fail_auth = fail_auth

    async def rest(self, method, table, *, access_token, params=None, json=None, prefer=None):
        self.calls.append({"method": method, "table": table, "token": access_token,
                           "params": params, "json": json, "prefer": prefer})
        if self.fail_auth:
            raise SupabaseAuthError("denied")
        if table == "prospects" and method == "POST":
            return [{"id": f"id-{row['external_id']}", "external_id": row["external_id"]} for row in json]
        if table == "prospects" and method in ("GET", "PATCH"):
            return [{
                "external_id": "a", "name": "Negocio a", "district": "Los Olivos",
                "lead_status": "interested", "lead_notes": None,
                "lead_status_updated_at": "2026-12-10T10:00:00+00:00",
                "prospect_scores": [{"potential_score": 88, "data_confidence_score": 70,
                                     "recommended_services": ["Página web"], "opportunity_summary": "x",
                                     "evaluated_at": "2026-12-10T10:00:00+00:00"}],
            }]
        return None


@pytest.fixture
def supabase_client():
    fake = FakeSupabase()
    app.dependency_overrides[get_supabase] = lambda: fake
    app.dependency_overrides[get_lead_repository] = lambda: SupabaseLeadRepository(fake)
    yield TestClient(app), fake
    app.dependency_overrides.clear()


def test_supabase_mode_requires_token_and_tenant(supabase_client):
    client, _ = supabase_client
    assert client.get("/api/v1/leads").status_code == 401
    assert client.get("/api/v1/leads", headers={"Authorization": "Bearer t"}).status_code == 400
    bad_tenant = client.get("/api/v1/leads", headers={"Authorization": "Bearer t", "X-Tenant-Id": "nope"})
    assert bad_tenant.status_code == 400


def test_supabase_save_upserts_with_user_token_then_records_scores(supabase_client):
    client, fake = supabase_client
    headers = {"Authorization": "Bearer user-jwt", "X-Tenant-Id": TENANT}
    response = client.post("/api/v1/leads", json={"prospects": [prospect("a")]}, headers=headers)

    assert response.json() == {"saved": 1, "storage": "supabase"}
    upsert, scores = fake.calls
    assert upsert["token"] == "user-jwt"
    assert upsert["params"]["on_conflict"] == "tenant_id,external_id"
    assert "merge-duplicates" in upsert["prefer"]
    assert upsert["json"][0]["tenant_id"] == TENANT
    assert "lead_status" not in upsert["json"][0]
    assert scores["table"] == "prospect_scores"
    assert scores["json"][0]["prospect_id"] == "id-a"


def test_supabase_list_and_update_map_rows(supabase_client):
    client, fake = supabase_client
    headers = {"Authorization": "Bearer user-jwt", "X-Tenant-Id": TENANT}

    listed = client.get("/api/v1/leads", params={"status": "interested"}, headers=headers).json()
    assert listed["leads"][0]["potential_score"] == 88
    assert listed["leads"][0]["lead_status_label"] == "Interesado"
    assert fake.calls[0]["params"]["lead_status"] == "eq.interested"
    assert fake.calls[0]["params"]["tenant_id"] == f"eq.{TENANT}"

    client.patch("/api/v1/leads/a", json={"lead_notes": "Nota"}, headers=headers)
    patch = fake.calls[-1]
    assert patch["method"] == "PATCH"
    assert patch["json"] == {"lead_notes": "Nota"}
    assert patch["params"]["external_id"] == "eq.a"


def test_supabase_permission_error_returns_403():
    fake = FakeSupabase(fail_auth=True)
    app.dependency_overrides[get_supabase] = lambda: fake
    app.dependency_overrides[get_lead_repository] = lambda: SupabaseLeadRepository(fake)
    try:
        response = TestClient(app).get(
            "/api/v1/leads", headers={"Authorization": "Bearer t", "X-Tenant-Id": TENANT},
        )
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 403


def test_account_endpoints_need_supabase():
    app.dependency_overrides[get_supabase] = lambda: None
    try:
        client = TestClient(app)
        assert client.post("/api/v1/auth/login", json={"email": "a@b.c", "password": "x"}).status_code == 503
        assert client.get("/health/db").json()["storage"] == "memory"
    finally:
        app.dependency_overrides.clear()


def test_in_memory_repository_isolates_tenants():
    from app.schemas.prospect import Prospect

    repository = InMemoryLeadRepository()
    asyncio.run(repository.save(AccessContext("t1"), [Prospect(**prospect("a"))]))
    assert asyncio.run(repository.list(AccessContext("t2"))) == []
