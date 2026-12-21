import logging
from functools import lru_cache
from uuid import UUID

from fastapi import Depends, Header, HTTPException

from app.core.config import settings
from app.integrations.google_places import GooglePlacesClient, build_places_client
from app.integrations.openai_compatible import build_llm_provider
from app.integrations.osm import OSMDiscoveryProvider
from app.integrations.overture import OvertureDiscoveryProvider
from app.integrations.supabase_rest import SupabaseRest
from app.repositories.leads import (
    AccessContext,
    InMemoryLeadRepository,
    LeadRepository,
    SupabaseLeadRepository,
)
from app.services.discovery import DiscoveryProvider, FallbackDiscoveryProvider
from app.services.llm import LLMProvider
from app.services.web_audit import WebAuditor

logger = logging.getLogger(__name__)

LOCAL_TENANT_ID = "local"


@lru_cache
def get_discovery_provider() -> DiscoveryProvider:
    osm = OSMDiscoveryProvider()
    if not settings.overture_enabled:
        return osm
    return FallbackDiscoveryProvider(OvertureDiscoveryProvider(osm.geocode_district), osm)


@lru_cache
def get_llm_provider() -> LLMProvider | None:
    return build_llm_provider()


@lru_cache
def get_places_client() -> GooglePlacesClient | None:
    return build_places_client()


@lru_cache
def get_web_auditor() -> WebAuditor:
    return WebAuditor()


@lru_cache
def get_supabase() -> SupabaseRest | None:
    if not settings.supabase_url or not settings.supabase_anon_key:
        return None
    service_key = (
        settings.supabase_service_role_key.get_secret_value()
        if settings.supabase_service_role_key else None
    )
    return SupabaseRest(settings.supabase_url, settings.supabase_anon_key, service_key=service_key)


@lru_cache
def _memory_lead_repository() -> InMemoryLeadRepository:
    logger.warning("Supabase is not configured: leads are kept in memory and lost on restart")
    return InMemoryLeadRepository()


def get_lead_repository(supabase=Depends(get_supabase)) -> LeadRepository:  # noqa: B008
    if supabase is None:
        return _memory_lead_repository()
    return SupabaseLeadRepository(supabase)


def get_access_context(
    repository=Depends(get_lead_repository),  # noqa: B008
    authorization: str | None = Header(default=None),
    x_tenant_id: str | None = Header(default=None),
) -> AccessContext:
    """Supabase mode needs the user's access token and tenant; memory mode uses one local tenant."""
    if repository.storage == "memory":
        return AccessContext(tenant_id=LOCAL_TENANT_ID)
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Falta el token de acceso (Authorization: Bearer ...).")
    if not x_tenant_id:
        raise HTTPException(status_code=400, detail="Falta el encabezado X-Tenant-Id.")
    try:
        tenant_id = str(UUID(x_tenant_id))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="X-Tenant-Id debe ser un UUID.") from exc
    return AccessContext(tenant_id=tenant_id, access_token=authorization.split(" ", 1)[1].strip())
