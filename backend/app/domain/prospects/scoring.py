from dataclasses import replace

from app.domain.prospects.contacts import is_social_profile, whatsapp_number
from app.domain.prospects.entities import CommercialEvaluation, Prospect
from app.domain.prospects.value_objects import ConfidenceEvaluation

DEFAULT_PROSPECT_NAME = "Negocio sin nombre registrado"


def evaluate_confidence(prospect: Prospect) -> ConfidenceEvaluation:
    """Apply the existing confidence heuristic with an explicit audit trail."""
    score = 35
    reasons: list[str] = []
    missing: list[str] = []
    evidence_considered: list[str] = []

    if prospect.name != DEFAULT_PROSPECT_NAME:
        score += 20
        reasons.append("Nombre identificado")
    else:
        missing.append("nombre identificado")
    evidence_considered.append("name")

    if prospect.location.latitude is not None and prospect.location.longitude is not None:
        score += 20
        reasons.append("Coordenadas disponibles")
    else:
        missing.append("coordenadas completas")
    evidence_considered.extend(("latitude", "longitude"))

    if prospect.location.address:
        score += 10
        reasons.append("Dirección disponible")
    else:
        missing.append("dirección")
    evidence_considered.append("address")

    if prospect.contact.phone:
        score += 10
        reasons.append("Teléfono disponible")
    else:
        missing.append("teléfono")
    evidence_considered.append("phone")

    if any(evidence.source_url for evidence in prospect.evidence):
        score += 5
        reasons.append("URL de fuente disponible")
    else:
        missing.append("URL de fuente")
    evidence_considered.append("source_url")

    return ConfidenceEvaluation(
        score=min(score, 100),
        evidence_considered=tuple(evidence_considered),
        reasons=tuple(reasons),
        missing_information=tuple(missing),
    )


BASE_POTENTIAL = 25
# Food, beauty and shops: the agency has a demo to show them (OpenStreetMap words).
DEMO_CATEGORIES = frozenset({
    "restaurant", "cafe", "fast_food", "bar", "ice_cream", "bakery", "pastry", "confectionery",
    "beauty", "hairdresser", "cosmetics", "wellness_service",
    "shop", "clothes", "shoes", "boutique", "jewelry", "convenience", "hardware", "electronics", "gift", "florist",
})


def evaluate_potential(prospect: Prospect) -> tuple[int, tuple[str, ...]]:
    """Rule-based commercial potential with one human-readable reason per rule."""
    potential = BASE_POTENTIAL
    reasons = [f"Base por ser un negocio con datos públicos (+{BASE_POTENTIAL})"]

    def add(points: int, reason: str) -> None:
        nonlocal potential
        potential += points
        reasons.append(f"{reason} (+{points})")

    website = prospect.digital_presence.website
    if is_social_profile(website):
        add(30, "Solo se le conocen redes sociales o enlaces de contacto, sin web propia")
    elif not website:
        add(25, "Sin sitio web registrado, por verificar")
    else:
        reasons.append("Ya tiene sitio web registrado (sin bonificación; conviene auditarlo)")
    if whatsapp_number(prospect.contact.phone or ""):
        add(20, "Tiene celular: se le puede escribir por WhatsApp")
    elif prospect.contact.phone or prospect.contact.email:
        add(10, "Tiene teléfono fijo o correo para contactarlo")
    else:
        reasons.append("Sin teléfono ni correo públicos (sin bonificación)")
    if prospect.category in DEMO_CATEGORIES:
        add(10, "Rubro con demo para mostrar")
    elif prospect.category not in (None, "business"):
        add(5, "Rubro identificado")
    if prospect.location.address:
        add(5, "Tiene dirección")
    confidence = prospect.source_confidence or 0
    if confidence >= 0.9:
        add(10, "La fuente está muy segura de que el negocio existe")
    elif confidence >= 0.8:
        add(5, "La fuente está bastante segura de que el negocio existe")
    return min(potential, 100), tuple(reasons)


def score_prospect(prospect: Prospect) -> Prospect:
    website = prospect.digital_presence.website
    potential, potential_reasons = evaluate_potential(prospect)

    confidence = evaluate_confidence(prospect)
    if is_social_profile(website):
        services = ["One page", "Catálogo con pedido por WhatsApp"]
        summary = "Solo se encontraron sus redes sociales; validar si tiene página web propia."
    elif not website:
        services = ["One page", "Catálogo con pedido por WhatsApp"]
        summary = (
            "No se detectó un sitio web en los datos consultados; validar manualmente "
            "sus canales digitales y necesidades."
        )
    else:
        services = ["Web empresarial", "Ficha de Google Maps"]
        summary = "Se encontró un sitio web registrado; conviene auditar su calidad y funcionamiento."

    return replace(
        prospect,
        evaluation=CommercialEvaluation(
            potential_score=potential,
            data_confidence_score=confidence.score,
            recommended_services=tuple(services),
            opportunity_summary=summary,
            confidence=confidence,
            potential_reasons=potential_reasons,
        ),
    )
