from datetime import UTC, datetime
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from app.agents.state import AgentState, ScoredProspect
from app.domain.prospects.entities import Prospect
from app.domain.prospects.normalization import normalize_discovery_record
from app.domain.prospects.scoring import score_prospect
from app.services.discovery import DiscoveryRecord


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

def build_graph():
    builder = StateGraph(AgentState)
    builder.add_node("scoring", scoring_node)
    builder.add_edge(START, "scoring")
    builder.add_edge("scoring", END)
    return builder.compile()

prospect_graph = build_graph()
