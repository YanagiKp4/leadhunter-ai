"""LLM-written outreach drafts. Drafts are never sent: they wait for human approval."""

from app.schemas.prospect import OutreachDraftRequest, OutreachDraftResponse
from app.services.llm import LLMError, LLMProvider

OUTREACH_SYSTEM_PROMPT = (
    "Escribes primeros mensajes comerciales breves, respetuosos y personalizados para "
    "pequeños negocios de Lima, Perú. Usa solo los datos dados; no inventes cifras, "
    "clientes ni promesas. Tono cercano y profesional, sin presión. Incluye una forma "
    "fácil de decir que no. Máximo 120 palabras en el cuerpo. Responde solo con JSON: "
    '{"subject": "asunto corto", "body": "mensaje"}.'
)


def _prospect_brief(request: OutreachDraftRequest) -> str:
    prospect = request.prospect
    services = ", ".join(prospect.recommended_services) or "servicios digitales"
    return "\n".join([
        f"Negocio: {prospect.name} ({prospect.category or 'rubro desconocido'}) en {prospect.district}",
        f"Sitio web: {prospect.website or 'no registrado'}",
        f"Oportunidad detectada: {prospect.opportunity_summary}",
        f"Servicios a proponer: {services}",
        f"Canal: {request.channel}",
        f"Remitente: {request.sender_name}"
        + (f", de {request.sender_business}" if request.sender_business else ""),
    ])


async def generate_outreach_draft(
    request: OutreachDraftRequest,
    llm: LLMProvider,
) -> OutreachDraftResponse:
    answer = await llm.complete_json(
        system=OUTREACH_SYSTEM_PROMPT,
        user=_prospect_brief(request),
        max_tokens=700,
    )
    subject = answer.get("subject")
    body = answer.get("body")
    if not isinstance(body, str) or not body.strip():
        raise LLMError("Outreach draft body is empty")
    return OutreachDraftResponse(
        external_id=request.prospect.external_id,
        channel=request.channel,
        subject=subject.strip()[:150] if isinstance(subject, str) and subject.strip() else None,
        body=body.strip(),
    )


