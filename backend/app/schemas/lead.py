from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.audit import WebAuditResult
from app.schemas.enrichment import LeadEnrichment, SalesBrief
from app.schemas.prospect import Prospect

LeadStatus = Literal["new", "contacted", "no_response", "interested", "proposal_sent", "won", "lost", "discarded"]

LEAD_STATUS_LABELS: dict[str, str] = {
    "new": "Nuevo",
    "contacted": "Contactado",
    "no_response": "No hay respuesta",
    "interested": "Interesado",
    "proposal_sent": "Propuesta enviada",
    "won": "Ganado",
    "lost": "Perdido",
    "discarded": "Descartado",
}


class SaveLeadsRequest(BaseModel):
    prospects: list[Prospect] = Field(min_length=1, max_length=100)


class SaveLeadsResponse(BaseModel):
    saved: int
    storage: Literal["supabase", "memory"]


class Lead(BaseModel):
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
    lead_status: LeadStatus = "new"
    lead_status_label: str = "Nuevo"
    lead_notes: str | None = None
    lead_status_updated_at: datetime | None = None
    potential_score: int | None = None
    data_confidence_score: int | None = None
    recommended_services: list[str] = Field(default_factory=list)
    opportunity_summary: str | None = None
    last_audit: WebAuditResult | None = None
    enrichment: LeadEnrichment | None = None
    sales_brief: SalesBrief | None = None


class LeadListResponse(BaseModel):
    total: int
    leads: list[Lead]
    storage: Literal["supabase", "memory"]


class LeadUpdate(BaseModel):
    lead_status: LeadStatus | None = None
    lead_notes: str | None = Field(default=None, max_length=2000)


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=200)


class LoginResponse(BaseModel):
    access_token: str
    expires_in: int | None = None
    token_type: str = "bearer"


class TenantCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    slug: str = Field(min_length=2, max_length=60, pattern=r"^[a-z0-9][a-z0-9-]*$")


class Tenant(BaseModel):
    id: str
    name: str
    slug: str
