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


def score_prospect(prospect: Prospect) -> Prospect:
    has_web = bool(prospect.digital_presence.website)
    has_contact = bool(prospect.contact.phone or prospect.contact.email)
    potential = 45 + (20 if not has_web else 0) + (10 if has_contact else 0)
    potential += 10 if prospect.category not in (None, "business") else 0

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
            potential_score=min(potential, 100),
            data_confidence_score=confidence.score,
            recommended_services=tuple(services),
            opportunity_summary=summary,
            confidence=confidence,
        ),
    )
