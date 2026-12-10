from langgraph.graph import END, START, StateGraph

from app.agents.state import AgentState
from app.domain.prospects.entities import Prospect
from app.domain.prospects.scoring import score_prospect
from app.services.ai_insights import enrich_top_prospects
from app.services.llm import LLMProvider


def scoring_node(state: AgentState) -> AgentState:
    """Score normalized domain prospects with the transparent rule-based heuristic."""
    prospects = state.get("prospects", [])
    if not all(isinstance(prospect, Prospect) for prospect in prospects):
        raise ValueError("Prospect state must contain normalized domain prospects")
    return {"prospects": [score_prospect(prospect) for prospect in prospects], "status": "scored"}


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
