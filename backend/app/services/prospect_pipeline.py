from datetime import UTC, datetime

from app.agents.graph import prospect_graph
from app.domain.prospects.entities import Prospect as DomainProspect
from app.domain.prospects.normalization import (
    deduplicate_records,
    normalize_discovery_record,
)
from app.schemas.prospect import Prospect, SearchResponse, SourceEvidence
from app.services.discovery import DiscoveryProvider


async def run_prospect_pipeline(
    district: str,
    category: str,
    limit: int,
    provider: DiscoveryProvider,
) -> SearchResponse:
    raw = await provider.search(district=district, category=category, limit=limit)
    now = datetime.now(UTC)
    unique = deduplicate_records(raw)
    normalized = [
        normalize_discovery_record(item, district, observed_at=now)
        for item in unique
    ]
    result = prospect_graph.invoke({
        "raw_prospects": unique,
        "prospects": normalized,
    })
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
            evidence=[
                SourceEvidence(
                    source_name=evidence.source_name,
                    source_url=evidence.source_url,
                    observed_at=evidence.observed_at,
                )
                for evidence in item.evidence
            ],
        ))
    return SearchResponse(district=district, category=category, total_found=len(prospects), prospects=prospects)
