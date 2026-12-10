"""Public business contact data (enrichment) and AI sales briefs for saved leads.

Only data the business itself publishes (its website, its Google Maps listing) is collected,
and it is used for B2B contact (Ley 29733 de Protección de Datos Personales, Perú).
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class WebsiteContacts(BaseModel):
    """Contacts published on the business website."""

    emails: list[str] = Field(default_factory=list)
    phones: list[str] = Field(default_factory=list)
    whatsapp_numbers: list[str] = Field(default_factory=list)
    social_links: dict[str, str] = Field(default_factory=dict)


class PlaceReview(BaseModel):
    rating: float | None = None
    text: str = ""
    when: str | None = None


class PlaceInfo(BaseModel):
    """What the Google Maps listing (Places API) says about the business."""

    place_id: str
    name: str | None = None
    address: str | None = None
    phone: str | None = None
    international_phone: str | None = None
    website: str | None = None
    google_maps_url: str | None = None
    business_status: str | None = None
    primary_type: str | None = None
    rating: float | None = None
    user_rating_count: int | None = None
    opening_hours: list[str] = Field(default_factory=list)
    editorial_summary: str | None = None
    reviews: list[PlaceReview] = Field(default_factory=list)


class LeadEnrichment(BaseModel):
    """Merged contact data for one lead, with the sources it came from."""

    phones: list[str] = Field(default_factory=list)
    whatsapp_numbers: list[str] = Field(default_factory=list)
    emails: list[str] = Field(default_factory=list)
    website: str | None = None
    social_links: dict[str, str] = Field(default_factory=dict)
    place: PlaceInfo | None = None
    sources: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    enriched_at: datetime


SalesSituation = Literal["no_website", "only_social", "website_down", "website_weak", "website_ok", "not_audited"]

SITUATION_LABELS: dict[str, str] = {
    "no_website": "Sin página web",
    "only_social": "Solo tiene redes sociales",
    "website_down": "Su web no funciona",
    "website_weak": "Tiene web, pero con problemas",
    "website_ok": "Tiene una web aceptable",
    "not_audited": "Tiene web (aún sin auditar)",
}


class SalesBriefRequest(BaseModel):
    sender_name: str | None = Field(default=None, max_length=80)
    sender_business: str | None = Field(default=None, max_length=100)


class SalesBrief(BaseModel):
    business_summary: str
    situation: SalesSituation
    situation_label: str
    recommended_offer: str
    talking_points: list[str] = Field(default_factory=list)
    whatsapp_message: str
    email_subject: str
    email_body: str
    call_opener: str
    generated_by: Literal["ia", "plantilla"]
    created_at: datetime
    notice: str = "Borrador: revísalo y envíalo tú mismo. LeadHunter AI no envía mensajes."
