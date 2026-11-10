from typing import TypedDict
from langgraph.graph import StateGraph, START, END

class ProspectState(TypedDict, total=False):
    raw_prospects: list[dict]
    prospects: list[dict]
    status: str

def scoring_node(state: ProspectState) -> dict:
    scored = []
    for source in state.get("raw_prospects", []):
        has_web = bool(source.get("website"))
        has_contact = bool(source.get("phone") or source.get("email"))
        potential = 45 + (20 if not has_web else 0) + (10 if has_contact else 0)
        potential += 10 if source.get("category") not in (None, "business") else 0
        confidence = 35
        confidence += 20 if source.get("name") != "Negocio sin nombre registrado" else 0
        confidence += 20 if source.get("latitude") is not None and source.get("longitude") is not None else 0
        confidence += 10 if source.get("address") else 0
        confidence += 10 if source.get("phone") else 0
        confidence += 5 if source.get("source_url") else 0
        services = ["Auditoría de presencia digital"]
        if not has_web:
            services = ["Página web", "Catálogo digital"]
        if not source.get("email") and source.get("phone"):
            services.append("Atención y consultas por WhatsApp")
        scored.append({
            **source,
            "potential_score": min(potential, 100),
            "data_confidence_score": min(confidence, 100),
            "recommended_services": services,
            "opportunity_summary": (
                "No se detectó un sitio web en los datos consultados; validar manualmente "
                "sus canales digitales y necesidades."
                if not has_web else
                "Se encontró un sitio web registrado; conviene auditar su calidad y funcionamiento."
            )
        })
    scored.sort(key=lambda p: (p["potential_score"], p["data_confidence_score"]), reverse=True)
    return {"prospects": scored, "status": "scored"}

def build_graph():
    builder = StateGraph(ProspectState)
    builder.add_node("scoring", scoring_node)
    builder.add_edge(START, "scoring")
    builder.add_edge("scoring", END)
    return builder.compile()

prospect_graph = build_graph()
