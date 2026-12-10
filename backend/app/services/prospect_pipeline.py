from datetime import UTC, datetime

from app.agents.graph import build_graph, prospect_graph
from app.core.config import settings
from app.domain.prospects.entities import Prospect as DomainProspect
from app.domain.prospects.normalization import (
    deduplicate_records,
    normalize_discovery_record,
)
from app.schemas.prospect import Prospect, SearchResponse, SourceEvidence
from app.services.discovery import DiscoveryProvider
from app.services.llm import LLMProvider


async def run_prospect_pipeline(
    district: str,
    category: str,
    limit: int,
    provider: DiscoveryProvider,
    llm: LLMProvider | None = None,
) -> SearchResponse:
    raw = await provider.search(district=district, category=category, limit=limit)
    now = datetime.now(UTC)
    unique = deduplicate_records(raw)
    normalized = [
        normalize_discovery_record(item, district, observed_at=now)
        for item in unique
    ]
    graph = prospect_graph if llm is None else build_graph(
        llm, max_ai_prospects=min(settings.llm_max_prospects, limit),
    )
    result = await graph.ainvoke({"prospects": normalized})
    prospects = []
    for item in result.get("prospects", [])[:limit]:
        if not isinstance(item, DomainProspect) or item.evaluation is None:
            raise ValueError("Scored domain prospect is required")
        prospects.append(Prospect(
            external_id=item.external_id,
            name=item.name,
            category=item.category,
            address=item.location.address,
            district=item.location.district,
            latitude=item.location.latitude,
            longitude=item.location.longitude,
            phone=item.contact.phone,
            email=item.contact.email,
            website=item.digital_presence.website,
            potential_score=item.evaluation.potential_score,
            data_confidence_score=item.evaluation.data_confidence_score,
            recommended_services=list(item.evaluation.recommended_services),
            opportunity_summary=item.evaluation.opportunity_summary,
            score_reasons=list(item.evaluation.potential_reasons),
            missing_data=list(item.evaluation.confidence.missing_information),
            evidence=[
                SourceEvidence(
                    source_name=evidence.source_name,
                    source_url=evidence.source_url,
                    observed_at=evidence.observed_at,
                )
                for evidence in item.evidence
            ],
        ))
    response = SearchResponse(district=district, category=category, total_found=len(prospects), prospects=prospects)
    ai_count = result.get("ai_enriched_count", 0)
    if ai_count:
        response.notice += (
            f" Resumen y servicios de los {ai_count} prospectos con más potencial redactados con IA;"
            " verifícalos antes de usarlos."
        )
    return response
