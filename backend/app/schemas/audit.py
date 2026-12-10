from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.enrichment import WebsiteContacts


class WebAuditRequest(BaseModel):
    website: str = Field(min_length=4, max_length=500, examples=["https://ejemplo.pe"])


class WebAuditResult(BaseModel):
    website: str
    final_url: str | None = None
    reachable: bool = False
    status_code: int | None = None
    https: bool | None = None
    response_ms: int | None = None
    mobile_friendly: bool | None = None
    title: str | None = None
    has_meta_description: bool | None = None
    has_whatsapp_link: bool | None = None
    has_contact_form: bool | None = None
    social_links: list[str] = Field(default_factory=list)
    platform: str | None = None
    contacts: WebsiteContacts = Field(default_factory=WebsiteContacts)
    pagespeed_mobile_score: int | None = None
    findings: list[str] = Field(default_factory=list)
    recommended_services: list[str] = Field(default_factory=list)
    checked_at: datetime
    auditor_version: str
