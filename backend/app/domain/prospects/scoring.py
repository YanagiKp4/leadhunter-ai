from dataclasses import replace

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


BASE_POTENTIAL = 45


def evaluate_potential(prospect: Prospect) -> tuple[int, tuple[str, ...]]:
    """Rule-based commercial potential with one human-readable reason per rule."""
    potential = BASE_POTENTIAL
    reasons = [f"Base por ser un negocio con datos públicos (+{BASE_POTENTIAL})"]
    if prospect.digital_presence.website:
        reasons.append("Ya tiene sitio web registrado (sin bonificación; conviene auditarlo)")
    else:
        potential += 20
        reasons.append("Sin sitio web registrado: oportunidad digital clara (+20)")
    if prospect.contact.phone or prospect.contact.email:
        potential += 10
        reasons.append("Tiene teléfono o correo para contactarlo (+10)")
    else:
        reasons.append("Sin teléfono ni correo públicos (sin bonificación)")
    if prospect.category not in (None, "business"):
        potential += 10
        reasons.append("Rubro identificado (+10)")
    return min(potential, 100), tuple(reasons)


def score_prospect(prospect: Prospect) -> Prospect:
    has_web = bool(prospect.digital_presence.website)
    potential, potential_reasons = evaluate_potential(prospect)

    confidence = evaluate_confidence(prospect)
    if not has_web:
        services = ["Página web", "Catálogo digital"]
        summary = (
            "No se detectó un sitio web en los datos consultados; validar manualmente "
            "sus canales digitales y necesidades."
        )
    else:
        services = ["Auditoría de presencia digital"]
        summary = "Se encontró un sitio web registrado; conviene auditar su calidad y funcionamiento."
    if not prospect.contact.email and prospect.contact.phone:
        services.append("Atención y consultas por WhatsApp")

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
