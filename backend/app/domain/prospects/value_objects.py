from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class PublicContact:
    phone: str | None = None
    email: str | None = None


@dataclass(frozen=True, slots=True)
class Location:
    district: str
    address: str | None = None
    latitude: float | None = None
    longitude: float | None = None


@dataclass(frozen=True, slots=True)
class DigitalPresence:
    website: str | None = None


@dataclass(frozen=True, slots=True)
class Evidence:
    source_name: str
    source_url: str | None
    observed_at: datetime


@dataclass(frozen=True, slots=True)
class ConfidenceEvaluation:
    score: int
    evidence_considered: tuple[str, ...]
    reasons: tuple[str, ...]
    missing_information: tuple[str, ...]

    def __post_init__(self) -> None:
        if not 0 <= self.score <= 100:
            raise ValueError("Confidence score must be between 0 and 100")
