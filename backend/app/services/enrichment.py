"""Gather a lead's public business contacts: Google Maps listing (optional) and its own website."""

import logging
from datetime import UTC, datetime

from app.integrations.google_places import (
    GooglePlacesClient,
    PlacesError,
    PlacesLimitReachedError,
)
from app.schemas.audit import WebAuditResult
from app.schemas.enrichment import LeadEnrichment, WebsiteContacts
from app.schemas.lead import Lead
from app.services.contact_extraction import (
    normalize_pe_phone,
    unique_items,
    whatsapp_number,
)
from app.services.web_audit import UnsafeUrlError, WebAuditor

logger = logging.getLogger(__name__)

SOCIAL_HOSTS = ("facebook.com", "instagram.com", "tiktok.com", "linktr.ee")


def is_social_profile(url: str | None) -> bool:
    return bool(url) and any(host in url.lower() for host in SOCIAL_HOSTS)


async def enrich_lead(
    lead: Lead,
    *,
    places: GooglePlacesClient | None,
    auditor: WebAuditor,
) -> tuple[LeadEnrichment, WebAuditResult | None]:
    """Return merged contacts and, when the website was checked, its fresh audit."""
    notes: list[str] = []
    sources: list[str] = []
    place = None
    if places is None:
        notes.append("Google Places no está configurado (GOOGLE_PLACES_API_KEY); solo se revisó la web.")
    else:
        try:
            place = await places.find_business(lead.name, lead.district, lead.latitude, lead.longitude)
        except PlacesLimitReachedError:
            notes.append("Se alcanzó el límite mensual de Google Places configurado; no se consultó.")
        except PlacesError:
            notes.append("Google Places no respondió; inténtalo más tarde.")
        else:
            if place is None:
                notes.append("No se encontró este negocio en Google Maps con suficiente coincidencia.")
            else:
                sources.append("Google Maps")

    website = lead.website or (place.website if place else None)
    audit: WebAuditResult | None = None
    web_contacts = WebsiteContacts()
    if website and not is_social_profile(website):
        try:
            audit = await auditor.audit(website)
        except UnsafeUrlError:
            notes.append("La web registrada no es una URL pública válida.")
        else:
            web_contacts = audit.contacts
            if audit.reachable:
                sources.append("Sitio web")
            else:
                notes.append("La web no respondió; no se pudieron leer sus contactos.")
    elif not website:
        notes.append("El negocio no tiene web registrada.")

    phones = [lead.phone and normalize_pe_phone(lead.phone)]
    if place:
        phones += [normalize_pe_phone(place.international_phone or place.phone or "")]
    phones += web_contacts.phones
    whatsapp = list(web_contacts.whatsapp_numbers) + [whatsapp_number(phone or "") for phone in phones]
    social = dict(web_contacts.social_links)
    for candidate in (lead.website, place.website if place else None):
        if is_social_profile(candidate):
            key = next(host.split(".")[0] for host in SOCIAL_HOSTS if host in candidate.lower())
            social.setdefault(key, candidate)
    if lead.phone or lead.email or lead.website:
        sources.insert(0, "OpenStreetMap")

    enrichment = LeadEnrichment(
        phones=unique_items(phones),
        whatsapp_numbers=unique_items(whatsapp),
        emails=unique_items([lead.email.lower() if lead.email else None, *web_contacts.emails]),
        website=website,
        social_links=social,
        place=place,
        sources=sources,
        notes=notes,
        enriched_at=datetime.now(UTC),
    )
    return enrichment, audit
