"""Optional LLM enrichment of scored prospects (summary and recommended services)."""

import logging
from dataclasses import replace

from app.domain.prospects.entities import Prospect
from app.services.llm import LLMError, LLMProvider

logger = logging.getLogger(__name__)

MAX_SUMMARY_CHARS = 400
MAX_SERVICES = 4
MAX_SERVICE_CHARS = 80

INSIGHTS_SYSTEM_PROMPT = (
    "Eres un consultor comercial que vende SOLO estos servicios: one page, catálogo con pedido por "
    "WhatsApp, web empresarial, ficha de Google Maps y automatizaciones simples (nunca bots de WhatsApp), a pequeños negocios "
    "de Lima, Perú. Usa SOLO los datos que te doy; no inventes datos del negocio. "
    "Si falta información, dilo como algo a validar. Responde en español y únicamente con "
    'un objeto JSON: {"opportunity_summary": "máximo 2 frases", '
    '"recommended_services": ["servicio 1", "servicio 2"]} con 1 a 4 servicios.'
)


def describe_prospect(prospect: Prospect) -> str:
    evaluation = prospect.evaluation
    lines = [
        f"Nombre: {prospect.name}",
        f"Rubro: {prospect.category or 'desconocido'}",
        f"Distrito: {prospect.location.district}",
        f"Dirección: {prospect.location.address or 'no registrada'}",
        f"Sitio web: {prospect.digital_presence.website or 'no registrado'}",
        f"Teléfono: {'sí' if prospect.contact.phone else 'no registrado'}",
        f"Correo: {'sí' if prospect.contact.email else 'no registrado'}",
    ]
    if evaluation is not None:
        lines.append(f"Puntaje heurístico de potencial: {evaluation.potential_score}/100")
        lines.append("Servicios sugeridos por reglas: " + ", ".join(evaluation.recommended_services))
    return "\n".join(lines)


def _clean_services(value: object) -> tuple[str, ...]:
    if not isinstance(value, list):
        raise LLMError("recommended_services must be a list")
    services = [
        item.strip()[:MAX_SERVICE_CHARS]
        for item in value
        if isinstance(item, str) and item.strip()
    ]
    if not services:
        raise LLMError("recommended_services is empty")
    return tuple(services[:MAX_SERVICES])


def _clean_summary(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise LLMError("opportunity_summary is empty")
    return value.strip()[:MAX_SUMMARY_CHARS]


async def enrich_prospect(prospect: Prospect, llm: LLMProvider) -> Prospect:
    if prospect.evaluation is None:
        raise ValueError("Prospect must be scored before AI enrichment")
    answer = await llm.complete_json(
        system=INSIGHTS_SYSTEM_PROMPT,
        user=describe_prospect(prospect),
        max_tokens=600,
    )
    evaluation = replace(
        prospect.evaluation,
        opportunity_summary=_clean_summary(answer.get("opportunity_summary")),
        recommended_services=_clean_services(answer.get("recommended_services")),
    )
    return replace(prospect, evaluation=evaluation)


async def enrich_top_prospects(
    prospects: list[Prospect],
    llm: LLMProvider,
    max_prospects: int,
) -> tuple[list[Prospect], int, int]:
    """Enrich the highest-potential prospects one at a time (free tiers have low RPM).

    Returns the prospects in their original order, plus enriched and failed counts.
    A failure keeps the rule-based evaluation for that prospect.
    """
    ranked = sorted(
        range(len(prospects)),
        key=lambda index: (
            prospects[index].evaluation.potential_score if prospects[index].evaluation else -1
        ),
        reverse=True,
    )
    result = list(prospects)
    enriched = failed = 0
    for index in ranked[:max(max_prospects, 0)]:
        try:
            result[index] = await enrich_prospect(prospects[index], llm)
            enriched += 1
        except LLMError as exc:
            failed += 1
            logger.warning("AI enrichment skipped: error_type=%s", type(exc).__name__)
    return result, enriched, failed
