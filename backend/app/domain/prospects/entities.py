from dataclasses import dataclass

from app.domain.prospects.value_objects import (
    ConfidenceEvaluation,
    DigitalPresence,
    Evidence,
    Location,
    PublicContact,
)


@dataclass(frozen=True, slots=True)
class CommercialEvaluation:
    potential_score: int
    data_confidence_score: int
    recommended_services: tuple[str, ...]
    opportunity_summary: str
    confidence: ConfidenceEvaluation
    potential_reasons: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not 0 <= self.potential_score <= 100:
            raise ValueError("Potential score must be between 0 and 100")
        if not 0 <= self.data_confidence_score <= 100:
            raise ValueError("Data confidence score must be between 0 and 100")
        if self.data_confidence_score != self.confidence.score:
            raise ValueError("Confidence scores must match")


@dataclass(frozen=True, slots=True)
class Prospect:
    external_id: str
    name: str
    category: str | None
    contact: PublicContact
    location: Location
    digital_presence: DigitalPresence
    evidence: tuple[Evidence, ...]
    evaluation: CommercialEvaluation | None = None
    source_confidence: float | None = None  # 0-1, how sure the source is that the business exists

    def __post_init__(self) -> None:
        if not self.external_id.strip():
            raise ValueError("Prospect external_id cannot be empty")
        if not self.name.strip():
            raise ValueError("Prospect name cannot be empty")
