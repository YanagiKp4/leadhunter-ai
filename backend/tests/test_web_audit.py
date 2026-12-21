import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.dependencies import get_lead_repository, get_web_auditor
from app.main import app
from app.repositories.leads import InMemoryLeadRepository
from app.services.web_audit import UnsafeUrlError, WebAuditor, ensure_public_url

PUBLIC_IP = "93.184.216.34"

GOOD_HTML = """<html><head><title>Pollería Don Pepe</title>
<meta name="viewport" content="width=device-width">
<meta name="description" content="Pollos a la brasa en Los Olivos">
<meta name="generator" content="WordPress 6.5"></head>
<body><a href="https://wa.me/51999999999">WhatsApp</a>
<a href="https://www.instagram.com/donpepe">IG</a><form></form></body></html>"""

BARE_HTML = "<html><head></head><body>Bienvenidos</body></html>"


async def public_resolver(host: str) -> list[str]:
    return {"intranet.test": ["10.0.0.5"]}.get(host, [PUBLIC_IP])


def auditor(handler, **kwargs) -> WebAuditor:
    return WebAuditor(transport=httpx.MockTransport(handler), resolver=public_resolver, **kwargs)


@pytest.mark.parametrize("url", [
    "http://localhost/", "http://127.0.0.1/", "http://10.1.2.3/", "http://169.254.169.254/latest/meta-data",
    "http://[::1]/", "ftp://example.pe/", "https://example.pe:8080/", "https://user:pw@example.pe/",
    "https://intranet.test/",
])
def test_unsafe_urls_are_rejected(url):
    with pytest.raises(UnsafeUrlError):
        asyncio.run(ensure_public_url(url, public_resolver))


def test_good_site_has_few_findings():
    result = asyncio.run(auditor(lambda request: httpx.Response(200, html=GOOD_HTML)).audit("donpepe.pe"))

    assert result.reachable and result.https
    assert result.final_url == "https://donpepe.pe"
    assert result.mobile_friendly is True
    assert result.has_whatsapp_link is True
    assert result.social_links == ["instagram"]
    assert result.title == "Pollería Don Pepe"
    assert result.platform == "WordPress 6.5"
    assert result.recommended_services == ["Ficha de Google Maps"]


def test_http_only_site_without_mobile_support_gets_concrete_services():
    def handler(request):
        if request.url.scheme == "https":
            raise httpx.ConnectError("no tls")
        return httpx.Response(200, html=BARE_HTML)

    result = asyncio.run(auditor(handler).audit("https://bodega.pe"))

    assert result.reachable and result.https is False
    assert result.recommended_services == ["Web empresarial renovada", "Ficha de Google Maps"]
    findings = " ".join(result.findings)
    assert all(problem in findings for problem in ("HTTPS", "celulares", "WhatsApp", "redes sociales"))


def test_redirects_are_followed_and_rechecked():
    def handler(request):
        if request.url.path == "/":
            return httpx.Response(301, headers={"location": "https://www.donpepe.pe/inicio"})
        return httpx.Response(200, html=GOOD_HTML)

    result = asyncio.run(auditor(handler).audit("http://donpepe.pe/"))
    assert result.final_url == "https://www.donpepe.pe/inicio"
    assert result.https is True


def test_redirect_to_internal_address_is_blocked():
    handler = lambda request: httpx.Response(302, headers={"location": "http://169.254.169.254/"})
    with pytest.raises(UnsafeUrlError):
        asyncio.run(auditor(handler).audit("https://trampa.pe"))


def test_unreachable_site_is_reported():
    def handler(request):
        raise httpx.ConnectError("down")

    result = asyncio.run(auditor(handler).audit("caido.pe"))
    assert result.reachable is False
    assert result.recommended_services == ["One page nueva"]


def test_pagespeed_score_is_used_when_enabled():
    def handler(request):
        if request.url.host == "www.googleapis.com":
            assert request.url.params["strategy"] == "mobile"
            return httpx.Response(200, json={"lighthouseResult": {"categories": {"performance": {"score": 0.31}}}})
        return httpx.Response(200, html=GOOD_HTML)

    result = asyncio.run(auditor(handler, pagespeed_enabled=True).audit("donpepe.pe"))
    assert result.pagespeed_mobile_score == 31
    assert result.recommended_services == ["Web empresarial renovada"]
    assert any("31/100" in finding for finding in result.findings)


@pytest.fixture
def client():
    repository = InMemoryLeadRepository()
    app.dependency_overrides[get_lead_repository] = lambda: repository
    app.dependency_overrides[get_web_auditor] = lambda: auditor(lambda request: httpx.Response(200, html=BARE_HTML))
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_audit_endpoint_rejects_internal_urls(client):
    assert client.post("/api/v1/prospects/audit", json={"website": "http://127.0.0.1:8000"}).status_code == 422
    ok = client.post("/api/v1/prospects/audit", json={"website": "bodega.pe"})
    assert ok.status_code == 200
    assert ok.json()["mobile_friendly"] is False


def test_lead_audit_is_stored_with_the_lead(client):
    lead = {
        "external_id": "osm:node:9", "name": "Bodega", "district": "Comas", "website": "bodega.pe",
        "potential_score": 60, "data_confidence_score": 70, "opportunity_summary": "x",
    }
    client.post("/api/v1/leads", json={"prospects": [lead, {**lead, "external_id": "osm:node:10", "website": None}]})

    audited = client.post("/api/v1/leads/osm:node:9/audit")
    assert audited.status_code == 200
    assert audited.json()["last_audit"]["reachable"] is True
    assert client.post("/api/v1/leads/osm:node:10/audit").status_code == 422
    assert client.post("/api/v1/leads/nope/audit").status_code == 404
    social = {**lead, "external_id": "overture:1", "website": "https://www.facebook.com/bodega"}
    client.post("/api/v1/leads", json={"prospects": [social]})
    assert client.post("/api/v1/leads/overture:1/audit").status_code == 422

    client.post("/api/v1/leads", json={"prospects": [lead]})
    listed = {item["external_id"]: item for item in client.get("/api/v1/leads").json()["leads"]}
    assert listed["osm:node:9"]["last_audit"] is not None
