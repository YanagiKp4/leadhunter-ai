from datetime import UTC, datetime
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from app.agents.state import AgentState, ScoredProspect
from app.domain.prospects.entities import Prospect
from app.domain.prospects.normalization import normalize_discovery_record
from app.domain.prospects.scoring import score_prospect
from app.services.ai_insights import enrich_top_prospects
from app.services.discovery import DiscoveryRecord
from app.services.llm import LLMProvider


# Legacy export retained for callers that imported the original state contract.
class ProspectState(TypedDict, total=False):
    raw_prospects: list[DiscoveryRecord]
    prospects: list[Prospect] | list[ScoredProspect]
    status: str


def _to_legacy_record(prospect: Prospect) -> ScoredProspect:
    evaluation = prospect.evaluation
    if evaluation is None:
        raise ValueError("Scored prospect evaluation is required")
    return {
        "external_id": prospect.external_id,
        "name": prospect.name,
        "category": prospect.category,
        "address": prospect.location.address,
        "district": prospect.location.district,
        "latitude": prospect.location.latitude,
        "longitude": prospect.location.longitude,
        "phone": prospect.contact.phone,
        "email": prospect.contact.email,
        "website": prospect.digital_presence.website,
        "potential_score": evaluation.potential_score,
        "data_confidence_score": evaluation.data_confidence_score,
        "recommended_services": list(evaluation.recommended_services),
        "opportunity_summary": evaluation.opportunity_summary,
        "source_url": prospect.evidence[0].source_url if prospect.evidence else None,
    }


def scoring_node(state: AgentState) -> AgentState:
    if "prospects" in state:
        prospects = state["prospects"]
        if not prospects:
            return {"prospects": [], "status": "scored"}
    else:
        now = datetime.now(UTC)
        prospects = [
            normalize_discovery_record(source, "", observed_at=now)
            for source in state.get("raw_prospects", [])
        ]
        scored = [_to_legacy_record(score_prospect(prospect)) for prospect in prospects]
        scored.sort(key=lambda p: (p["potential_score"], p["data_confidence_score"]), reverse=True)
        return {"prospects": scored, "status": "scored"}

    if not all(isinstance(prospect, Prospect) for prospect in prospects):
        raise ValueError("Prospect state must contain domain prospects")
    scored = [score_prospect(prospect) for prospect in prospects]
    return {"prospects": scored, "status": "scored"}

def make_insights_node(llm: LLMProvider, max_prospects: int):
    async def insights_node(state: AgentState) -> AgentState:
        prospects = state.get("prospects", [])
        if not prospects or not all(isinstance(prospect, Prospect) for prospect in prospects):
            return {}
        enriched, enriched_count, failed_count = await enrich_top_prospects(
            list(prospects), llm, max_prospects,
        )
        errors = list(state.get("errors", []))
        if failed_count:
            errors.append({
                "agent": "insights",
                "code": "llm_enrichment_failed",
                "message": f"{failed_count} prospect(s) kept the rule-based evaluation",
                "retryable": True,
            })
        return {"prospects": enriched, "ai_enriched_count": enriched_count, "errors": errors}

    return insights_node


def build_graph(llm: LLMProvider | None = None, *, max_ai_prospects: int = 5):
    builder = StateGraph(AgentState)
    builder.add_node("scoring", scoring_node)
    builder.add_edge(START, "scoring")
    if llm is None:
        builder.add_edge("scoring", END)
    else:
        builder.add_node("insights", make_insights_node(llm, max_ai_prospects))
        builder.add_edge("scoring", "insights")
        builder.add_edge("insights", END)
    return builder.compile()

prospect_graph = build_graph()
