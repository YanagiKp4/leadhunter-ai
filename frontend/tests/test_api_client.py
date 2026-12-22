import json

import httpx
import pytest

from api_client import ApiError, LeadHunterClient


def make_client(handler, **kwargs):
    return LeadHunterClient("http://api.test/", transport=httpx.MockTransport(handler), **kwargs)


def test_sends_token_and_tenant_headers_and_query_params():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["tenant"] = request.headers.get("x-tenant-id")
        return httpx.Response(200, json={"total": 0, "leads": [], "storage": "supabase"})

    client = make_client(handler, access_token="tok", tenant_id="t-1")
    client.list_leads(status="won", district="Lince", limit=10)

    assert seen["url"] == "http://api.test/api/v1/leads?limit=10&status=won&district=Lince"
    assert seen["auth"] == "Bearer tok"
    assert seen["tenant"] == "t-1"


def test_no_auth_headers_in_memory_mode():
    def handler(request: httpx.Request) -> httpx.Response:
        assert "authorization" not in request.headers
        assert "x-tenant-id" not in request.headers
        return httpx.Response(200, json={"districts": []})

    assert make_client(handler).meta() == {"districts": []}


def test_update_lead_only_sends_given_fields_and_escapes_id():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.raw_path.decode()
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"external_id": "osm:node:1"})

    make_client(handler).update_lead("osm:node:1/x", lead_status="contacted")

    assert seen["path"] == "/api/v1/leads/osm:node:1%2Fx"
    assert seen["body"] == {"lead_status": "contacted"}


def test_error_detail_is_surfaced():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"detail": "No se encontró el distrito solicitado."})

    with pytest.raises(ApiError) as info:
        make_client(handler).search("Narnia")
    assert info.value.status_code == 404
    assert str(info.value) == "No se encontró el distrito solicitado."


def test_validation_error_list_is_readable():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(422, json={"detail": [{"msg": "String should have at least 2 characters"}]})

    with pytest.raises(ApiError, match="Datos no válidos"):
        make_client(handler).create_tenant("x", "x")


def test_connection_error_is_wrapped():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(ApiError, match="No se pudo conectar"):
        make_client(handler).meta()


def test_a_web_page_instead_of_the_backend_is_explained():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, html="<!doctype html><title>Streamlit</title>")

    with pytest.raises(ApiError, match="no el backend"):
        make_client(handler).meta()


def test_login_returns_token():
    def handler(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content) == {"email": "a@b.pe", "password": "pw"}
        return httpx.Response(200, json={"access_token": "jwt", "token_type": "bearer"})

    assert make_client(handler).login("a@b.pe", "pw") == "jwt"


def test_enrich_and_sales_brief_calls():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.raw_path.decode(), request.content and json.loads(request.content)))
        return httpx.Response(200, json={"external_id": "osm:node:1"})

    client = make_client(handler)
    client.enrich_lead("osm:node:1")
    client.sales_brief("osm:node:1", "Ana", "")

    assert seen[0] == ("/api/v1/leads/osm:node:1/enrich", b"")
    assert seen[1] == ("/api/v1/leads/osm:node:1/sales-brief", {"sender_name": "Ana", "sender_business": None})


def test_search_sends_independent_only():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={})

    make_client(handler).search("Lince", independent_only=False)
    assert seen["body"]["independent_only"] is False


def test_interesados_calls():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, str(request.url), request.content))
        return httpx.Response(200, json=[])

    client = make_client(handler)
    client.list_interesados("new")
    client.update_interesado("id-1", "won")
    assert seen[0][:2] == ("GET", "http://api.test/api/v1/interesados?estado=new")
    assert seen[1][:2] == ("PATCH", "http://api.test/api/v1/interesados/id-1")
    assert json.loads(seen[1][2]) == {"estado": "won"}
