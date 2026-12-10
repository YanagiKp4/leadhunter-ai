import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.dependencies import get_discovery_provider, get_llm_provider
from app.integrations.openai_compatible import (
    OpenAICompatibleLLMProvider,
    build_llm_provider,
)
from app.main import app
from app.services.llm import LLMError, LLMProvider, parse_json_object
from app.services.prospect_pipeline import run_prospect_pipeline


def raw(external_id: str, website: str | None = None) -> dict:
    return {
        "external_id": external_id, "name": f"Negocio {external_id}", "category": "shop",
        "address": "Av. Demo 123", "latitude": -12.05, "longitude": -77.04,
        "phone": "+51000000000", "email": None, "website": website,
        "source_url": f"https://example.test/{external_id}",
    }


class FakeDiscovery:
    def __init__(self, results):
        self.results = results

    async def search(self, district: str, category: str, limit: int) -> list[dict]:
        return self.results


class FakeLLM:
    def __init__(self, answer: dict | None = None, fail: bool = False):
        self.answer = answer or {
            "opportunity_summary": "Bodega sin web; validar si vende por WhatsApp.",
            "recommended_services": ["Catálogo en WhatsApp Business", "Página web simple"],
        }
        self.fail = fail
        self.calls: list[str] = []

    async def complete_json(self, *, system: str, user: str, max_tokens: int = 800) -> dict:
        self.calls.append(user)
        if self.fail:
            raise LLMError("simulated")
        return self.answer


def test_fake_llm_satisfies_protocol():
    assert isinstance(FakeLLM(), LLMProvider)


def test_parse_json_object_tolerates_fences_and_rejects_garbage():
    assert parse_json_object('```json\n{"a": 1}\n```') == {"a": 1}
    with pytest.raises(LLMError):
        parse_json_object("sin json")


def test_pipeline_without_llm_keeps_rule_based_output():
    result = asyncio.run(run_prospect_pipeline("Los Olivos", "shop", 10, FakeDiscovery([raw("a")])))
    assert "IA" not in result.notice
    assert "Página web" in result.prospects[0].recommended_services


def test_pipeline_enriches_only_top_prospects_with_llm(monkeypatch):
    monkeypatch.setattr("app.services.prospect_pipeline.settings.llm_max_prospects", 1)
    llm = FakeLLM()
    results = [raw("with-site", website="https://example.test"), raw("no-site")]

    result = asyncio.run(run_prospect_pipeline("Los Olivos", "shop", 10, FakeDiscovery(results), llm))

    by_id = {p.external_id: p for p in result.prospects}
    assert len(llm.calls) == 1
    assert by_id["no-site"].recommended_services == ["Catálogo en WhatsApp Business", "Página web simple"]
    assert by_id["with-site"].recommended_services == ["Auditoría de presencia digital", "Atención y consultas por WhatsApp"]
    assert "IA" in result.notice
    assert [p.external_id for p in result.prospects] == ["with-site", "no-site"]


def test_pipeline_falls_back_to_rules_when_llm_fails():
    result = asyncio.run(run_prospect_pipeline(
        "Los Olivos", "shop", 10, FakeDiscovery([raw("a")]), FakeLLM(fail=True),
    ))
    assert "Página web" in result.prospects[0].recommended_services
    assert "IA" not in result.notice


def test_invalid_llm_answer_is_ignored():
    llm = FakeLLM(answer={"opportunity_summary": "", "recommended_services": "texto"})
    result = asyncio.run(run_prospect_pipeline("Los Olivos", "shop", 10, FakeDiscovery([raw("a")]), llm))
    assert "Página web" in result.prospects[0].recommended_services


def make_settings(**values) -> Settings:
    return Settings(_env_file=None, **values)


def test_build_llm_provider_presets():
    assert build_llm_provider(make_settings()) is None
    groq = build_llm_provider(make_settings(llm_provider="groq", llm_api_key="gsk_test"))
    assert groq.base_url == "https://api.groq.com/openai/v1"
    assert groq.model == "openai/gpt-oss-120b"
    ollama = build_llm_provider(make_settings(llm_provider="ollama"))
    assert ollama.base_url == "http://localhost:11434/v1"
    with pytest.raises(ValueError):
        build_llm_provider(make_settings(llm_provider="groq"))


def test_api_key_is_not_exposed_in_settings():
    config = make_settings(llm_provider="groq", llm_api_key="gsk_secret_value")
    assert "gsk_secret_value" not in repr(config)
    assert "gsk_secret_value" not in str(config.safe_summary())


class RecordingClient:
    last_request: dict | None = None
    response = httpx.Response(200, json={"choices": [{"message": {"content": '{"ok": true}'}}]})

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    async def post(self, url, json=None, headers=None):
        RecordingClient.last_request = {"url": url, "json": json, "headers": headers}
        response = RecordingClient.response
        response.request = httpx.Request("POST", url)
        return response


def test_groq_request_shape(monkeypatch):
    monkeypatch.setattr("app.integrations.openai_compatible.httpx.AsyncClient", RecordingClient)
    RecordingClient.response = httpx.Response(200, json={"choices": [{"message": {"content": '{"ok": true}'}}]})
    llm = OpenAICompatibleLLMProvider(
        provider="groq", base_url="https://api.groq.com/openai/v1/",
        model="openai/gpt-oss-120b", api_key="gsk_test",
    )

    assert asyncio.run(llm.complete_json(system="s", user="u")) == {"ok": True}
    request = RecordingClient.last_request
    assert request["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert request["headers"] == {"Authorization": "Bearer gsk_test"}
    assert request["json"]["include_reasoning"] is False
    assert request["json"]["response_format"] == {"type": "json_object"}


def test_ollama_request_has_no_groq_only_fields_and_errors_are_translated(monkeypatch):
    monkeypatch.setattr("app.integrations.openai_compatible.httpx.AsyncClient", RecordingClient)
    RecordingClient.response = httpx.Response(429, json={"error": "rate limited"})
    llm = OpenAICompatibleLLMProvider(provider="ollama", base_url="http://localhost:11434/v1", model="llama3.2")

    with pytest.raises(LLMError, match="429"):
        asyncio.run(llm.complete_json(system="s", user="u"))
    assert "include_reasoning" not in RecordingClient.last_request["json"]
    assert RecordingClient.last_request["headers"] == {}


PROSPECT = {
    "external_id": "osm:node:1", "name": "Bodega Demo", "category": "convenience",
    "district": "Los Olivos", "potential_score": 85, "data_confidence_score": 80,
    "recommended_services": ["Página web"], "opportunity_summary": "Sin web registrada.",
}


@pytest.fixture
def client():
    app.dependency_overrides[get_discovery_provider] = lambda: FakeDiscovery([raw("a")])
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_outreach_draft_requires_configured_llm(client):
    app.dependency_overrides[get_llm_provider] = lambda: None
    response = client.post("/api/v1/prospects/outreach-draft", json={"prospect": PROSPECT, "sender_name": "Jack"})
    assert response.status_code == 503


def test_outreach_draft_is_pending_approval(client):
    llm = FakeLLM(answer={"subject": "Hola", "body": "Hola, vi su bodega en Los Olivos..."})
    app.dependency_overrides[get_llm_provider] = lambda: llm
    response = client.post("/api/v1/prospects/outreach-draft", json={"prospect": PROSPECT, "sender_name": "Jack"})

    assert response.status_code == 200
    body = response.json()
    assert body["approval_status"] == "pending"
    assert body["channel"] == "whatsapp"
    assert body["body"].startswith("Hola")
    assert "Bodega Demo" in llm.calls[0]


def test_outreach_draft_llm_failure_returns_502(client):
    app.dependency_overrides[get_llm_provider] = lambda: FakeLLM(fail=True)
    response = client.post("/api/v1/prospects/outreach-draft", json={"prospect": PROSPECT, "sender_name": "Jack"})
    assert response.status_code == 502


def test_search_endpoint_uses_llm_dependency(client):
    app.dependency_overrides[get_llm_provider] = lambda: FakeLLM()
    response = client.post("/api/v1/prospects/search", json={"district": "Los Olivos", "category": "shop", "limit": 5})
    assert response.status_code == 200
    assert response.json()["prospects"][0]["recommended_services"][0] == "Catálogo en WhatsApp Business"
