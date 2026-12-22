import pytest
from fastapi.testclient import TestClient

from app.core.dependencies import get_lead_repository, get_supabase
from app.integrations.supabase_rest import SupabaseAuthError
from app.main import app
from app.repositories.leads import SupabaseLeadRepository

URL = "/api/v1/interesados"
TENANT = "11111111-1111-4111-8111-111111111111"
ROW_ID = "22222222-2222-4222-8222-222222222222"
HEADERS = {"Authorization": "Bearer user-jwt", "X-Tenant-Id": TENANT}
ROW = {
    "id": ROW_ID, "nombre": "Ana", "negocio": "Bodega Ana", "whatsapp": "51900000001", "distrito": "Comas",
    "servicio": "Landing page", "mensaje": None, "estado": "new", "created_at": "2026-12-21T22:14:00+00:00",
}


class FakeSupabase:
    def __init__(self):
        self.calls, self.rows, self.denied = [], [ROW], False

    async def rest(self, method, table, **kwargs):
        self.calls.append((method, table, kwargs))
        if self.denied:
            raise SupabaseAuthError("denied")
        return [{**row, **(kwargs.get("json") or {})} for row in self.rows]


@pytest.fixture
def world():
    fake = FakeSupabase()
    app.dependency_overrides[get_supabase] = lambda: fake
    app.dependency_overrides[get_lead_repository] = lambda: SupabaseLeadRepository(fake)
    yield TestClient(app), fake
    app.dependency_overrides.clear()


def test_list_uses_the_users_token_and_company(world):
    client, fake = world
    rows = client.get(URL, params={"estado": "new"}, headers=HEADERS).json()
    assert rows[0]["negocio"] == "Bodega Ana"
    method, table, call = fake.calls[0]
    assert (method, table, call["access_token"]) == ("GET", "interesados", "user-jwt")
    assert call["params"]["tenant_id"] == f"eq.{TENANT}" and call["params"]["estado"] == "eq.new"


def test_only_the_status_can_change(world):
    client, fake = world
    body = {"estado": "contacted", "whatsapp": "51999999998"}
    assert client.patch(f"{URL}/{ROW_ID}", json=body, headers=HEADERS).json()["estado"] == "contacted"
    call = fake.calls[0][2]
    assert call["json"] == {"estado": "contacted"}
    assert call["params"]["id"] == f"eq.{ROW_ID}" and call["params"]["tenant_id"] == f"eq.{TENANT}"
    for path, wrong in ((ROW_ID, {"estado": "maybe"}), ("not-an-id", {"estado": "won"})):
        assert client.patch(f"{URL}/{path}", json=wrong, headers=HEADERS).status_code == 422


def test_access_problems_are_reported(world):
    client, fake = world
    assert client.get(URL).status_code == 401
    fake.rows = []  # what the database answers when the row is another company's or the user only reads
    assert client.patch(f"{URL}/{ROW_ID}", json={"estado": "won"}, headers=HEADERS).status_code == 404
    fake.denied = True
    assert client.get(URL, headers=HEADERS).status_code == 403


def test_without_supabase_it_says_so(world):
    client, _ = world
    app.dependency_overrides[get_supabase] = lambda: None
    assert client.get(URL, headers=HEADERS).status_code == 503
