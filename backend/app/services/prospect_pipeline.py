from datetime import UTC, datetime

from app.agents.graph import prospect_graph
from app.schemas.prospect import Prospect, SearchResponse, SourceEvidence
from app.services.discovery import DiscoveryProvider


async def run_prospect_pipeline(
    district: str,
    category: str,
    limit: int,
    provider: DiscoveryProvider,
) -> SearchResponse:
    raw = await provider.search(district=district, category=category, limit=limit)
    unique = {item["external_id"]: item for item in raw}
    result = prospect_graph.invoke({"raw_prospects": list(unique.values())})
    now = datetime.now(UTC)
    prospects = []
    for item in result.get("prospects", [])[:limit]:
        prospects.append(Prospect(
            external_id=item["external_id"], name=item["name"], category=item.get("category"),
            address=item.get("address"), district=district, latitude=item.get("latitude"),
            longitude=item.get("longitude"), phone=item.get("phone"), email=item.get("email"),
            website=item.get("website"), potential_score=item["potential_score"],
            data_confidence_score=item["data_confidence_score"],
            recommended_services=item["recommended_services"],
            opportunity_summary=item["opportunity_summary"],
            evidence=[SourceEvidence(source_name="OpenStreetMap", source_url=item.get("source_url"), observed_at=now)]
        ))
    return SearchResponse(district=district, category=category, total_found=len(prospects), prospects=prospects)
