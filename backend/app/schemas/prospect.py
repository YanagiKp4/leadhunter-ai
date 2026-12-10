from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field


class SearchRequest(BaseModel):
    district: str = Field(min_length=2, max_length=80, examples=["Los Olivos"])
    category: str = "all"
    limit: int = Field(default=30, ge=1, le=100)
    # Hide chains, franchises and corporate categories (banks, fuel, supermarkets...).
    independent_only: bool = True

class SourceEvidence(BaseModel):
    source_name: str
    source_url: str | None = None
    observed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

class Prospect(BaseModel):
    external_id: str
    name: str
    category: str | None = None
    address: str | None = None
    district: str
    latitude: float | None = None
    longitude: float | None = None
    phone: str | None = None
    email: str | None = None
    website: str | None = None
    potential_score: int = Field(ge=0, le=100)
    data_confidence_score: int = Field(ge=0, le=100)
    recommended_services: list[str] = Field(default_factory=list)
    opportunity_summary: str
    score_reasons: list[str] = Field(default_factory=list)
    missing_data: list[str] = Field(default_factory=list)
    is_chain: bool = False
    chain_reason: str | None = None
    evidence: list[SourceEvidence] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

class SearchResponse(BaseModel):
    district: str
    category: str
    total_found: int
    prospects: list[Prospect]
    excluded_chains: int = 0
    source: str = "OpenStreetMap / Overpass"
    notice: str = "Puntuaciones heurísticas iniciales; no representan probabilidades de contratación."


class OutreachDraftRequest(BaseModel):
    prospect: Prospect
    sender_name: str = Field(min_length=2, max_length=80)
    sender_business: str | None = Field(default=None, max_length=120)
    channel: Literal["whatsapp", "email"] = "whatsapp"


class OutreachDraftResponse(BaseModel):
    external_id: str
    channel: Literal["whatsapp", "email"]
    subject: str | None = None
    body: str
    approval_status: Literal["pending"] = "pending"
    notice: str = "Borrador generado con IA. Revísalo y apruébalo antes de enviarlo; no se envía automáticamente."
