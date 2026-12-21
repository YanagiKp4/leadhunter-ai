import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.dependencies import (
    get_lead_repository,
    get_llm_provider,
    get_places_client,
    get_supabase,
    get_web_auditor,
)
from app.integrations.google_places import (
    GooglePlacesClient,
    MonthlyUsageCounter,
    PlacesLimitReachedError,
)
from app.main import app
from app.repositories.leads import SupabaseLeadRepository
from app.schemas.enrichment import (
    LeadEnrichment,
    PlaceInfo,
    SalesBriefRequest,
    WebsiteContacts,
)
from app.schemas.lead import Lead
from app.services.contact_extraction import (
    extract_contacts,
    find_contact_page,
    normalize_pe_phone,
    whatsapp_number,
)
from app.services.llm import LLMError
from app.services.sales_brief import build_sales_brief, detect_situation
from app.services.web_audit import WebAuditor

PUBLIC_IP = "93.184.216.34"

HOME_HTML = """<html><head><title>Pollería Don Pepe</title>
<meta name="viewport" content="width=device-width"></head><body>
<a href="https://api.whatsapp.com/send?phone=51987654321&amp;text=Hola">Pedir</a>
<a href="tel:+51 1 523-4567">Llámanos</a>
<a href="https://www.facebook.com/polleriadonpepe">FB</a>
<a href="https://www.facebook.com/sharer/sharer.php?u=x">Compartir</a>
<a href="https://instagram.com/donpepe.pe/">IG</a>
<img src="logo@2x.png"> <a href="/contacto">Contacto</a></body></html>"""
CONTACT_HTML = '<p>Escríbenos a <a href="mailto:Pedidos@DonPepe.pe">Pedidos@DonPepe.pe</a> o info@example.com</p>'


async def public_resolver(host: str) -> list[str]:
    return [PUBLIC_IP]


def site_handler(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/contacto":
        return httpx.Response(200, html=CONTACT_HTML)
    return httpx.Response(200, html=HOME_HTML)


def test_extract_contacts_from_html():
    contacts = extract_contacts(HOME_HTML + CONTACT_HTML)

    assert contacts.whatsapp_numbers == ["51987654321"]
    assert contacts.phones == ["+51 1 523 4567"]
    assert contacts.emails == ["pedidos@donpepe.pe"]
    assert contacts.social_links == {
        "facebook": "https://www.facebook.com/polleriadonpepe",
        "instagram": "https://instagram.com/donpepe.pe/",
    }


@pytest.mark.parametrize(("raw", "readable", "wa"), [
    ("987654321", "+51 987 654 321", "51987654321"),
    ("+51 987-654-321", "+51 987 654 321", "51987654321"),
    ("(01) 523 4567", "+51 1 523 4567", None),
    ("hola", None, None),
])
def test_peruvian_phone_helpers(raw, readable, wa):
    assert normalize_pe_phone(raw) == readable
    assert whatsapp_number(raw) == wa


def test_contact_page_must_be_same_site():
    assert find_contact_page('<a href="/contacto">c</a>', "https://donpepe.pe/") == "https://donpepe.pe/contacto"
    assert find_contact_page('<a href="https://otro.pe/contact">c</a>', "https://donpepe.pe/") is None


def test_audit_reads_contacts_from_home_and_contact_page():
    auditor = WebAuditor(transport=httpx.MockTransport(site_handler), resolver=public_resolver)
    result = asyncio.run(auditor.audit("donpepe.pe"))

    assert result.contacts.emails == ["pedidos@donpepe.pe"]
    assert result.contacts.whatsapp_numbers == ["51987654321"]


# -- Google Places -----------------------------------------------------------------------
PLACE = {
    "id": "ChIJ123",
    "displayName": {"text": "Pollería Don Pepe"},
    "formattedAddress": "Av. Carlos Izaguirre 123, Los Olivos",
    "location": {"latitude": -11.9901, "longitude": -77.0701},
    "googleMapsUri": "https://maps.google.com/?cid=1",
    "nationalPhoneNumber": "987 654 321",
    "internationalPhoneNumber": "+51 987 654 321",
    "rating": 4.5,
    "userRatingCount": 230,
    "regularOpeningHours": {"weekdayDescriptions": ["lunes: 12:00–22:00"]},
    "primaryTypeDisplayName": {"text": "Restaurante de pollo"},
    "reviews": [{"rating": 5, "text": {"text": "Muy rico"}, "relativePublishTimeDescription": "hace 1 mes",
                 "authorAttribution": {"displayName": "Persona"}}],
}


def places_client(tmp_path, answer: dict, *, limit: int = 10, include_reviews: bool = False, seen=None):
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return httpx.Response(200, json=answer)

    return GooglePlacesClient(
        "test-key",
        include_reviews=include_reviews,
        counter=MonthlyUsageCounter(str(tmp_path / "usage.json"), limit),
        transport=httpx.MockTransport(handler),
    )


def test_places_returns_matching_business_without_reviewer_names(tmp_path):
    seen: list[httpx.Request] = []
    client = places_client(tmp_path, {"places": [PLACE]}, include_reviews=True, seen=seen)
    place = asyncio.run(client.find_business("Pollería Don Pepe", "Los Olivos", -11.99, -77.07))

    assert place.phone == "987 654 321"
    assert place.rating == 4.5
    assert place.reviews[0].text == "Muy rico"
    assert "Persona" not in place.model_dump_json()
    request = seen[0]
    assert request.headers["X-Goog-Api-Key"] == "test-key"
    assert "places.reviews" in request.headers["X-Goog-FieldMask"]
    body = json.loads(request.content)
    assert body["locationBias"]["circle"]["radius"] == 300.0
    assert body["regionCode"] == "PE"


def test_places_rejects_a_different_or_distant_business(tmp_path):
    other = {**PLACE, "displayName": {"text": "Chifa Dragón"}}
    far = {**PLACE, "location": {"latitude": -12.10, "longitude": -77.03}}
    assert asyncio.run(places_client(tmp_path, {"places": [other]}).find_business(
        "Pollería Don Pepe", "Los Olivos", -11.99, -77.07)) is None
    assert asyncio.run(places_client(tmp_path, {"places": [far]}).find_business(
        "Pollería Don Pepe", "Los Olivos", -11.99, -77.07)) is None


def test_places_field_mask_without_reviews_by_default(tmp_path):
    seen: list[httpx.Request] = []
    asyncio.run(places_client(tmp_path, {}, seen=seen).find_business("X", "Los Olivos"))
    assert "places.reviews" not in seen[0].headers["X-Goog-FieldMask"]


def test_places_monthly_limit_stops_calls(tmp_path):
    seen: list[httpx.Request] = []
    client = places_client(tmp_path, {}, limit=1, seen=seen)
    asyncio.run(client.find_business("X", "Los Olivos"))
    with pytest.raises(PlacesLimitReachedError):
        asyncio.run(client.find_business("X", "Los Olivos"))
    assert len(seen) == 1


# -- endpoints (memory mode) -------------------------------------------------------------
class FakePlaces:
    def __init__(self, place: PlaceInfo | None):
        self.place = place

    async def find_business(self, name, district, latitude=None, longitude=None):
        return self.place


class FakeLLM:
    def __init__(self, answer: dict | None = None, fail: bool = False):
        self.answer = answer or {}
        self.fail = fail
        self.prompts: list[str] = []

    async def complete_json(self, *, system: str, user: str, max_tokens: int = 800) -> dict:
        self.prompts.append(user)
        if self.fail:
            raise LLMError("down")
        return self.answer


LLM_ANSWER = {
    "business_summary": "Pollería de barrio en Los Olivos con buena reputación.",
    "recommended_offer": "One page con carta digital y pedidos por WhatsApp",
    "talking_points": ["4.5 estrellas en Google", "Sin web propia"],
    "whatsapp_message": "Hola, soy Ana...",
    "email_subject": "Idea para Don Pepe",
    "email_body": "Hola...",
    "call_opener": "Buenos días...",
}


def lead_payload(website: str | None = None) -> dict:
    return {
        "external_id": "osm:node:1", "name": "Pollería Don Pepe", "category": "restaurant",
        "district": "Los Olivos", "latitude": -11.99, "longitude": -77.07, "website": website,
        "potential_score": 80, "data_confidence_score": 60,
        "recommended_services": ["Página web"], "opportunity_summary": "Sin web registrada.",
    }


@pytest.fixture
def app_client():
    from app.repositories.leads import InMemoryLeadRepository

    repository = InMemoryLeadRepository()
    overrides = {
        get_lead_repository: lambda: repository,
        get_web_auditor: lambda: WebAuditor(transport=httpx.MockTransport(site_handler), resolver=public_resolver),
        get_places_client: lambda: None,
        get_llm_provider: lambda: None,
    }
    app.dependency_overrides.update(overrides)
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_enrich_uses_places_website_and_saves_audit(app_client):
    app.dependency_overrides[get_places_client] = lambda: FakePlaces(PlaceInfo(
        place_id="ChIJ123", name="Pollería Don Pepe", phone="987 654 321",
        international_phone="+51 987 654 321", website="https://donpepe.pe", rating=4.5, user_rating_count=230,
    ))
    app_client.post("/api/v1/leads", json={"prospects": [lead_payload()]})

    lead = app_client.post("/api/v1/leads/osm:node:1/enrich").json()

    enrichment = lead["enrichment"]
    assert enrichment["website"] == "https://donpepe.pe"
    assert enrichment["phones"][0] == "+51 987 654 321"
    assert enrichment["whatsapp_numbers"] == ["51987654321"]
    assert enrichment["emails"] == ["pedidos@donpepe.pe"]
    assert enrichment["sources"] == ["Google Maps", "Sitio web"]
    assert lead["last_audit"]["reachable"] is True

    # Google's policy: of the listing only the place_id may stay in our storage.
    stored = app_client.get("/api/v1/leads").json()["leads"][0]
    place = stored["enrichment"]["place"]
    assert place.pop("place_id") == "ChIJ123"
    assert not any(place.values())
    assert stored["enrichment"]["website"] == "https://donpepe.pe"  # we reached it ourselves
    assert stored["enrichment"]["whatsapp_numbers"] == ["51987654321"]  # published on that site
    assert "4.5" not in json.dumps(stored["enrichment"])


def test_google_phone_and_dead_site_are_shown_but_not_stored(app_client):
    def down(request):
        raise httpx.ConnectError("down")

    app.dependency_overrides[get_web_auditor] = lambda: WebAuditor(
        transport=httpx.MockTransport(down), resolver=public_resolver)
    app.dependency_overrides[get_places_client] = lambda: FakePlaces(PlaceInfo(
        place_id="ChIJ123", international_phone="+51 912 345 678", website="https://caido.pe",
    ))
    app_client.post("/api/v1/leads", json={"prospects": [lead_payload()]})

    shown = app_client.post("/api/v1/leads/osm:node:1/enrich").json()["enrichment"]
    assert shown["whatsapp_numbers"] == ["51912345678"]
    stored = app_client.get("/api/v1/leads").text
    assert "912 345 678" not in stored and "51912345678" not in stored
    assert "caido.pe" not in stored


def test_enrich_without_places_or_website_explains_why(app_client):
    app_client.post("/api/v1/leads", json={"prospects": [lead_payload()]})
    enrichment = app_client.post("/api/v1/leads/osm:node:1/enrich").json()["enrichment"]

    assert enrichment["phones"] == []
    assert any("GOOGLE_PLACES_API_KEY" in note for note in enrichment["notes"])
    assert any("no tiene web" in note for note in enrichment["notes"])
    assert app_client.post("/api/v1/leads/nope/enrich").status_code == 404


def test_sales_brief_with_ai_and_template_fallback(app_client):
    app_client.post("/api/v1/leads", json={"prospects": [lead_payload()]})

    template = app_client.post("/api/v1/leads/osm:node:1/sales-brief", json={"sender_name": "Ana"}).json()
    brief = template["sales_brief"]
    assert brief["generated_by"] == "plantilla"
    assert brief["situation"] == "no_website"
    assert "carta digital" in brief["recommended_offer"]
    assert "Ana" in brief["whatsapp_message"]

    llm = FakeLLM(LLM_ANSWER)
    app.dependency_overrides[get_llm_provider] = lambda: llm
    brief = app_client.post("/api/v1/leads/osm:node:1/sales-brief").json()["sales_brief"]
    assert brief["generated_by"] == "ia"
    assert brief["business_summary"].startswith("Pollería de barrio")
    assert "Situación digital: Sin página web" in llm.prompts[0]

    app.dependency_overrides[get_llm_provider] = lambda: FakeLLM(fail=True)
    brief = app_client.post("/api/v1/leads/osm:node:1/sales-brief").json()["sales_brief"]
    assert brief["generated_by"] == "plantilla"

    listed = app_client.get("/api/v1/leads").json()["leads"][0]
    assert listed["sales_brief"]["generated_by"] == "plantilla"


def test_situation_rules():
    base = Lead(external_id="x", name="Tienda X", district="Comas", category="clothes")
    social = LeadEnrichment(social_links={"facebook": "https://facebook.com/x"}, enriched_at="2026-12-10T00:00:00Z")
    assert detect_situation(base, None) == "no_website"
    assert detect_situation(base, social) == "only_social"
    assert detect_situation(base.model_copy(update={"website": "https://facebook.com/x"}), None) == "only_social"
    assert detect_situation(base.model_copy(update={"website": "https://x.pe"}), None) == "not_audited"

    brief = asyncio.run(build_sales_brief(base, None, SalesBriefRequest(), None))
    assert "Catálogo" in brief.recommended_offer
    assert "[Tu nombre]" in brief.whatsapp_message


# -- Supabase storage ---------------------------------------------------------------------
class FakeSupabase:
    def __init__(self):
        self.calls: list[dict] = []

    async def rest(self, method, table, *, access_token, params=None, json=None, prefer=None):
        self.calls.append({"method": method, "table": table, "params": params, "json": json})
        if table == "prospects" and params.get("select") == "id":
            return [{"id": "uuid-1"}]
        if table == "prospects":
            return [{
                "external_id": "osm:node:1", "name": "Pollería Don Pepe", "district": "Los Olivos",
                "lead_status": "new", "prospect_scores": [], "digital_audits": [],
                "prospect_sources": [{"metadata": {
                    "phones": ["+51 987 654 321"], "enriched_at": "2026-12-10T10:00:00+00:00"}}],
                "research_observations": [{"metadata": {"broken": True}}],
            }]
        return None


def test_supabase_stores_enrichment_and_brief_in_existing_tables():
    fake = FakeSupabase()
    app.dependency_overrides[get_supabase] = lambda: fake
    app.dependency_overrides[get_lead_repository] = lambda: SupabaseLeadRepository(fake)
    app.dependency_overrides[get_llm_provider] = lambda: None
    app.dependency_overrides[get_places_client] = lambda: None
    headers = {"Authorization": "Bearer jwt", "X-Tenant-Id": "a0000000-0000-4000-8000-000000000001"}
    try:
        client = TestClient(app)
        lead = client.post("/api/v1/leads/osm:node:1/sales-brief", headers=headers).json()
        client.post("/api/v1/leads/osm:node:1/enrich", headers=headers)
    finally:
        app.dependency_overrides.clear()

    assert lead["enrichment"]["phones"] == ["+51 987 654 321"]
    assert lead["sales_brief"] is None  # stored metadata that does not parse is ignored
    get = fake.calls[0]
    assert get["params"]["prospect_sources.source_name"] == "eq.lead_enrichment"
    assert get["params"]["research_observations.source_name"] == "eq.ai_sales_brief"
    observation = next(c for c in fake.calls if c["table"] == "research_observations")
    assert observation["json"]["source_name"] == "ai_sales_brief"
    assert observation["json"]["prospect_id"] == "uuid-1"
    assert observation["json"]["metadata"]["generated_by"] == "plantilla"
    source = next(c for c in fake.calls if c["table"] == "prospect_sources")
    assert source["json"]["source_name"] == "lead_enrichment"
    assert WebsiteContacts()  # schema default sanity
