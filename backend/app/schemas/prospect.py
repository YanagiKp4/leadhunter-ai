from datetime import datetime, timezone
from pydantic import BaseModel, Field

class SearchRequest(BaseModel):
    district: str = Field(min_length=2, max_length=80, examples=["Los Olivos"])
    category: str = "all"
    limit: int = Field(default=30, ge=1, le=100)

class SourceEvidence(BaseModel):
    source_name: str
    source_url: str | None = None
    observed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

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
    evidence: list[SourceEvidence] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class SearchResponse(BaseModel):
    district: str
    category: str
    total_found: int
    prospects: list[Prospect]
    source: str = "OpenStreetMap / Overpass"
    notice: str = "Puntuaciones heurísticas iniciales; no representan probabilidades de contratación."
