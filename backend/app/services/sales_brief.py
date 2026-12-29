"""Sales brief per lead: what the business does, its digital situation, what to offer and how to open.

The AI (Groq/Ollama) writes it from the lead's public data. Without AI a template brief is built
from the same rules, so the feature still works. Nothing is ever sent: these are drafts.
"""

import logging
import re
from datetime import UTC, datetime

from app.domain.prospects.contacts import is_social_profile
from app.schemas.enrichment import (
    SITUATION_LABELS,
    LeadEnrichment,
    SalesBrief,
    SalesBriefRequest,
)
from app.schemas.lead import Lead
from app.services.llm import LLMError, LLMProvider

logger = logging.getLogger(__name__)

MAX_TALKING_POINTS = 4

# (keywords in the OSM/Google category, short business label, offer for a business without a website)
CATEGORY_OFFERS: tuple[tuple[tuple[str, ...], str, str], ...] = (
    (("restaurant", "cafe", "fast_food", "food", "bar", "pub", "ice_cream", "restaurante", "pollería", "cafetería"),
     "restaurante o café",
     "One page con carta digital y pedidos por WhatsApp"),
    (("bakery", "pastry", "confectionery", "panadería", "pastelería"),
     "panadería o pastelería",
     "Catálogo de productos y tortas con pedido por WhatsApp"),
    (("hairdresser", "beauty", "spa", "nail", "barber", "peluquería", "salón", "barbería",
      "barberia", "barbershop"),
     "salón de belleza o barbería",
     "One page con servicios, precios, galería y citas por WhatsApp"),
    (("dentist", "doctor", "clinic", "hospital", "health", "pharmacy", "optician", "veterinary",
      "health_care", "outpatient_care_facility", "medical_service", "specialized_health_care",
      "diagnostics_imaging_or_lab_service", "physical_medicine_and_rehabilitation",
      "reproductive_perinatal_and_womens_care",
      "dentista", "clínica", "farmacia", "veterinaria", "consultorio", "psicólogo", "psicóloga", "psicología"),
     "negocio de salud",
     "Web empresarial con especialidades y citas por WhatsApp"),
    (("car_repair", "vehicle_service"),
     "taller mecánico",
     "One page con servicios, ubicación y citas por WhatsApp"),
    (("gym", "sport_or_fitness_facility", "gimnasio"),
     "gimnasio o centro deportivo",
     "One page con horarios, planes y botón de WhatsApp"),
    (("laundry_service", "lavandería", "lavanderia"),
     "lavandería",
     "One page con servicios, horarios y recojo por WhatsApp"),
    (("event_or_party_service",),
     "servicio de eventos",
     "One page con galería, paquetes y consultas por WhatsApp"),
    (("home_service", "technical_service", "building_or_construction_service"),
     "servicio técnico o de construcción",
     "One page con trabajos realizados y pedidos de presupuesto por WhatsApp"),
    (("hotel", "hostel", "guest_house", "motel", "hospedaje", "hostal"),
     "hospedaje",
     "Web empresarial con galería de habitaciones y consultas por WhatsApp"),
    (("clothes", "shoes", "boutique", "fashion", "jewelry", "ropa", "zapatería"),
     "tienda de ropa o accesorios",
     "Catálogo con pedido por WhatsApp"),
    (("office", "lawyer", "accountant", "estate_agent", "insurance", "company", "abogado", "contador"),
     "empresa de servicios profesionales",
     "Web empresarial con servicios y formulario de contacto"),
    (("shop", "supermarket", "convenience", "hardware", "electronics", "mobile_phone", "store", "tienda", "ferretería"),
     "tienda",
     "Catálogo con pedido por WhatsApp y ficha de Google Maps"),
)
DEFAULT_BUSINESS = ("negocio local", "One page con sus servicios y botón de WhatsApp")

SITUATION_OFFERS = {
    "only_social": "One page propia conectada a sus redes y WhatsApp, para no depender solo de Facebook/Instagram",
    "website_down": "One page nueva, rápida y adaptada a celular, para reemplazar la web que no carga",
    "website_weak": "Web empresarial renovada, adaptada a celular, segura (HTTPS), rápida y con botón de WhatsApp",
    "website_ok": "Ficha de Google Maps completa o una automatización simple (por ejemplo, avisos de pedidos)",
    "not_audited": "Revisión gratuita de su web para ver si conviene renovarla",
}

BRIEF_SYSTEM_PROMPT = (
    "Eres un vendedor consultivo que ofrece SOLO estos servicios: one page, catálogo con pedido "
    "por WhatsApp, web empresarial, ficha de Google Maps y automatizaciones simples. Nunca ofrezcas bots "
    "de WhatsApp ni otros servicios. Les escribes a pequeños negocios de Lima, Perú. Con SOLO los datos públicos que te doy: explica de qué trata "
    "el negocio, propone la oferta más adecuada a su situación digital y escribe el primer contacto. "
    "No inventes datos (precios, clientes, cifras, reseñas, nombres de dueños). Si algo no se sabe, no "
    "lo afirmes. Tono peruano cercano y profesional, de usted, sin presión, sin promesas exageradas; "
    "menciona un detalle concreto del negocio y ofrece algo de valor gratis (por ejemplo, un boceto o "
    "una revisión sin costo). Termina con una pregunta fácil de responder y deja claro que pueden "
    "decir que no. Responde solo con JSON con estas claves: "
    '{"business_summary": "2-3 frases sobre qué hace el negocio y a quién atiende", '
    '"recommended_offer": "producto concreto a ofrecer, 1 frase", '
    '"talking_points": ["2 a 4 argumentos breves basados en los datos"], '
    '"whatsapp_message": "máximo 70 palabras, saludo + motivo + valor + pregunta", '
    '"email_subject": "asunto corto", "email_body": "máximo 130 palabras", '
    '"call_opener": "2-3 frases para empezar una llamada"}'
)


def business_profile(lead: Lead, enrichment: LeadEnrichment | None) -> tuple[str, str]:
    """(business label, offer for a business without website) from the category keywords."""
    text = " ".join(filter(None, [
        lead.category, enrichment.place.primary_type if enrichment and enrichment.place else None, lead.name,
    ])).lower()
    # "fast_food" is a keyword by itself; "flowers_and_gifts_store" is recognized by its last word.
    tokens = set(re.split(r"\W+", text)) | {word.rsplit("_", 1)[-1] for word in re.split(r"\W+", text)}
    for keywords, label, offer in CATEGORY_OFFERS:
        if tokens.intersection(keywords):
            return label, offer
    return DEFAULT_BUSINESS


def detect_situation(lead: Lead, enrichment: LeadEnrichment | None) -> str:
    website = (enrichment.website if enrichment else None) or lead.website
    if not website:
        has_social = bool(enrichment and enrichment.social_links)
        return "only_social" if has_social else "no_website"
    if is_social_profile(website):
        return "only_social"
    audit = lead.last_audit
    if audit is None:
        return "not_audited"
    if not audit.reachable:
        return "website_down"
    if is_social_profile(audit.final_url):  # a short link that ends in WhatsApp or a social profile
        return "only_social"
    weak = (
        audit.mobile_friendly is False
        or audit.https is False
        or (audit.response_ms or 0) > 3000
        or (audit.pagespeed_mobile_score is not None and audit.pagespeed_mobile_score < 50)
    )
    return "website_weak" if weak else "website_ok"


def recommended_offer(lead: Lead, enrichment: LeadEnrichment | None, situation: str) -> str:
    if situation == "no_website":
        return business_profile(lead, enrichment)[1]
    return SITUATION_OFFERS[situation]


def describe_lead(
    lead: Lead, enrichment: LeadEnrichment | None, situation: str, offer: str, request: SalesBriefRequest,
) -> str:
    label, _ = business_profile(lead, enrichment)
    place = enrichment.place if enrichment else None
    lines = [
        f"Nombre: {lead.name}",
        f"Rubro (etiqueta del mapa): {lead.category or 'desconocido'} → parece {label}",
        f"Distrito: {lead.district}. Dirección: {lead.address or (place.address if place else None) or 'no registrada'}",
        f"Situación digital: {SITUATION_LABELS[situation]}",
        f"Sitio web: {(enrichment.website if enrichment else None) or lead.website or 'no tiene'}",
    ]
    if enrichment:
        lines.append("Redes: " + (", ".join(enrichment.social_links) or "no se encontraron"))
        lines.append(f"WhatsApp publicado: {'sí' if enrichment.whatsapp_numbers else 'no detectado'}")
        lines.append(f"Correo publicado: {'sí' if enrichment.emails else 'no'}")
    if place:
        if place.primary_type:
            lines.append(f"Tipo en Google Maps: {place.primary_type}")
        if place.rating is not None:
            lines.append(f"Google Maps: {place.rating} estrellas ({place.user_rating_count or 0} reseñas)")
        if place.opening_hours:
            lines.append("Horario: " + "; ".join(place.opening_hours[:7]))
        if place.editorial_summary:
            lines.append(f"Resumen de Google: {place.editorial_summary}")
        for review in place.reviews:
            lines.append(f"Reseña ({review.rating or '?'}★): {review.text[:200]}")
    if lead.last_audit and lead.last_audit.findings:
        lines.append("Hallazgos de la auditoría web: " + " ".join(lead.last_audit.findings))
    if lead.opportunity_summary:
        lines.append(f"Nota previa: {lead.opportunity_summary}")
    lines.append(f"Oferta sugerida por reglas: {offer}")
    sender = request.sender_name or "[Tu nombre]"
    lines.append(f"Remitente: {sender}" + (f", de {request.sender_business}" if request.sender_business else ""))
    return "\n".join(lines)


def _text(answer: dict, key: str, limit: int) -> str:
    value = answer.get(key)
    if not isinstance(value, str) or not value.strip():
        raise LLMError(f"{key} is empty")
    return value.strip()[:limit]


def template_brief(
    lead: Lead, enrichment: LeadEnrichment | None, situation: str, offer: str, request: SalesBriefRequest,
) -> SalesBrief:
    label, _ = business_profile(lead, enrichment)
    sender = request.sender_name or "[Tu nombre]"
    signature = sender + (f", de {request.sender_business}" if request.sender_business else "")
    place = enrichment.place if enrichment else None
    summary = f"{lead.name} es un {label} en {lead.district}."
    if place and place.rating is not None:
        summary += f" En Google Maps tiene {place.rating} estrellas con {place.user_rating_count or 0} reseñas."
    hooks = {
        "no_website": "No encontré una página web suya",
        "only_social": "Vi sus redes sociales, pero no encontré una página propia",
        "website_down": "Intenté entrar a su página web y no está cargando",
        "website_weak": "Revisé su página web y encontré algunos detalles que les pueden estar quitando clientes",
        "website_ok": "Revisé su página web y tengo un par de ideas para que les escriban más clientes",
        "not_audited": "Estuve viendo su presencia en internet",
    }
    hook = hooks[situation]
    points = [f"Situación: {SITUATION_LABELS[situation].lower()}."]
    if lead.last_audit:
        points += lead.last_audit.findings[:2]
    if place and place.rating is not None and (place.user_rating_count or 0) >= 10:
        points.append("Ya tiene clientes que lo recomiendan en Google: la web puede convertir esas visitas.")
    whatsapp = (
        f"Hola, buen día. Soy {signature}. Encontré {lead.name} en {lead.district}. {hook}. "
        f"Puedo ayudarle con esto: {offer[0].lower() + offer[1:]}. "
        "¿Le puedo enviar un boceto gratis, sin compromiso? Si no le interesa, no hay problema."
    )
    email_body = (
        f"Hola, equipo de {lead.name}:\n\nSoy {signature}. {hook}.\n\n"
        f"Les propongo: {offer}. Puedo prepararles un boceto o una revisión gratuita para que vean "
        "cómo quedaría, sin compromiso.\n\n¿Les parece si se lo envío esta semana? Si no es el "
        f"momento, me lo dicen y no vuelvo a escribir.\n\nSaludos,\n{signature}"
    )
    return SalesBrief(
        business_summary=summary,
        situation=situation,
        situation_label=SITUATION_LABELS[situation],
        recommended_offer=offer,
        talking_points=points[:MAX_TALKING_POINTS],
        whatsapp_message=whatsapp,
        email_subject=f"Idea para {lead.name}",
        email_body=email_body,
        call_opener=(
            f"Buenos días, ¿hablo con {lead.name}? Soy {signature}. {hook}. "
            "¿Tiene dos minutos para contarle una idea?"
        ),
        generated_by="plantilla",
        created_at=datetime.now(UTC),
    )


async def build_sales_brief(
    lead: Lead,
    enrichment: LeadEnrichment | None,
    request: SalesBriefRequest,
    llm: LLMProvider | None,
) -> SalesBrief:
    situation = detect_situation(lead, enrichment)
    offer = recommended_offer(lead, enrichment, situation)
    if llm is None:
        return template_brief(lead, enrichment, situation, offer, request)
    try:
        answer = await llm.complete_json(
            system=BRIEF_SYSTEM_PROMPT,
            user=describe_lead(lead, enrichment, situation, offer, request),
            max_tokens=1200,
        )
        points = answer.get("talking_points")
        return SalesBrief(
            business_summary=_text(answer, "business_summary", 600),
            situation=situation,
            situation_label=SITUATION_LABELS[situation],
            recommended_offer=_text(answer, "recommended_offer", 250),
            talking_points=[
                item.strip()[:200] for item in (points if isinstance(points, list) else [])
                if isinstance(item, str) and item.strip()
            ][:MAX_TALKING_POINTS],
            whatsapp_message=_text(answer, "whatsapp_message", 1000),
            email_subject=_text(answer, "email_subject", 150),
            email_body=_text(answer, "email_body", 2000),
            call_opener=_text(answer, "call_opener", 600),
            generated_by="ia",
            created_at=datetime.now(UTC),
        )
    except LLMError as exc:
        logger.warning("AI sales brief failed, using template: error_type=%s", type(exc).__name__)
        return template_brief(lead, enrichment, situation, offer, request)
