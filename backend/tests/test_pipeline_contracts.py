import asyncio

import pytest

from app.agents.graph import ProspectState
from app.schemas.prospect import Prospect, SearchRequest, SearchResponse
from app.services.prospect_pipeline import run_prospect_pipeline


class FakeProvider:
    def __init__(self, results: list[dict] | None = None, error: Exception | None = None):
        self.results = results or []
        self.error = error
        self.calls = []

    async def search(self, district: str, category: str, limit: int) -> list[dict]:
        self.calls.append((district, category, limit))
        if self.error:
            raise self.error
        return self.results


def raw_prospect(external_id: str, name: str = "Negocio Demo", website: str | None = None) -> dict:
    return {
        "external_id": external_id,
        "name": name,
        "category": "shop",
        "address": "Av. Demo 123",
        "latitude": -12.05,
        "longitude": -77.04,
        "phone": "+51000000000",
        "email": None,
        "website": website,
        "source_url": f"https://example.test/{external_id}",
    }


def run_pipeline(provider: FakeProvider):
    return asyncio.run(run_prospect_pipeline("Los Olivos", "shop", 30, provider))


def test_pipeline_normalizes_and_preserves_expected_fields():
    result = run_pipeline(FakeProvider([raw_prospect("fake:1")]))

    assert isinstance(result, SearchResponse)
    assert result.district == "Los Olivos"
    assert result.category == "shop"
    assert result.total_found == 1
    prospect = result.prospects[0]
    assert isinstance(prospect, Prospect)
    assert prospect.external_id == "fake:1"
    assert prospect.district == "Los Olivos"
    assert prospect.address == "Av. Demo 123"
    assert prospect.evidence[0].source_url == "https://example.test/fake:1"
    assert prospect.recommended_services
    assert prospect.opportunity_summary


def test_pipeline_deduplicates_by_external_id_using_last_record():
    results = [
        raw_prospect("fake:duplicate", name="Primero"),
        raw_prospect("fake:duplicate", name="Último", website="https://example.test/site"),
        raw_prospect("fake:unique", name="Único"),
    ]

    result = run_pipeline(FakeProvider(results))

    assert result.total_found == 2
    by_id = {prospect.external_id: prospect for prospect in result.prospects}
    assert by_id["fake:duplicate"].name == "Último"
    assert by_id["fake:duplicate"].website == "https://example.test/site"


def test_pipeline_returns_empty_response_without_results():
    result = run_pipeline(FakeProvider())

    assert result.total_found == 0
    assert result.prospects == []


def test_pipeline_executes_scoring_graph():
    result = run_pipeline(FakeProvider([raw_prospect("fake:no-site")]))

    prospect = result.prospects[0]
    assert prospect.potential_score == 85
    assert "Página web" in prospect.recommended_services
    assert 0 <= prospect.data_confidence_score <= 100


def test_pipeline_propagates_provider_errors():
    provider_error = RuntimeError("simulated provider failure")

    with pytest.raises(RuntimeError, match="simulated provider failure"):
        run_pipeline(FakeProvider(error=provider_error))


def test_current_typed_contract_fields():
    assert set(SearchRequest.model_fields) == {"district", "category", "limit"}
    assert set(Prospect.model_fields) == {
        "external_id", "name", "category", "address", "district",
        "latitude", "longitude", "phone", "email", "website",
        "potential_score", "data_confidence_score", "recommended_services",
        "opportunity_summary", "evidence", "created_at",
    }
    assert set(SearchResponse.model_fields) == {
        "district", "category", "total_found", "prospects", "source", "notice",
    }
    assert set(ProspectState.__annotations__) == {"raw_prospects", "prospects", "status"}
