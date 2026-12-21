import logging

from fastapi import APIRouter, Depends, HTTPException, Query

from app.core.dependencies import (
    get_access_context,
    get_lead_repository,
    get_llm_provider,
    get_places_client,
    get_web_auditor,
)
from app.domain.prospects.contacts import is_social_profile
from app.integrations.supabase_rest import SupabaseAuthError, SupabaseError
from app.repositories.errors import RepositoryNotFoundError
from app.schemas.enrichment import SalesBriefRequest
from app.schemas.lead import (
    Lead,
    LeadListResponse,
    LeadStatus,
    LeadUpdate,
    SaveLeadsRequest,
    SaveLeadsResponse,
)
from app.services.enrichment import enrich_lead, without_google_content
from app.services.sales_brief import build_sales_brief
from app.services.web_audit import UnsafeUrlError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/leads", tags=["leads"])


def _storage_error(exc: Exception) -> HTTPException:
    if isinstance(exc, SupabaseAuthError):
        return HTTPException(status_code=403, detail="Sin permiso para esta empresa o el token venció.")
    logger.warning("Lead storage failed: error_type=%s", type(exc).__name__)
    return HTTPException(status_code=502, detail="No se pudo acceder a la base de datos.")


@router.post("", response_model=SaveLeadsResponse)
async def save_leads(
    payload: SaveLeadsRequest,
    repository=Depends(get_lead_repository),  # noqa: B008
    ctx=Depends(get_access_context),  # noqa: B008
):
    try:
        saved = await repository.save(ctx, payload.prospects)
    except SupabaseError as exc:
        raise _storage_error(exc) from exc
    return SaveLeadsResponse(saved=saved, storage=repository.storage)


@router.get("", response_model=LeadListResponse)
async def list_leads(
    status: LeadStatus | None = None,
    district: str | None = Query(default=None, max_length=80),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    repository=Depends(get_lead_repository),  # noqa: B008
    ctx=Depends(get_access_context),  # noqa: B008
):
    try:
        leads = await repository.list(ctx, status=status, district=district, limit=limit, offset=offset)
    except SupabaseError as exc:
        raise _storage_error(exc) from exc
    return LeadListResponse(total=len(leads), leads=leads, storage=repository.storage)


@router.patch("/{external_id}", response_model=Lead)
async def update_lead(
    external_id: str,
    changes: LeadUpdate,
    repository=Depends(get_lead_repository),  # noqa: B008
    ctx=Depends(get_access_context),  # noqa: B008
):
    if not changes.model_fields_set:
        raise HTTPException(status_code=422, detail="Indica lead_status o lead_notes.")
    try:
        return await repository.update(ctx, external_id, changes)
    except RepositoryNotFoundError as exc:
        raise HTTPException(status_code=404, detail="No existe ese lead o no tienes permiso para editarlo.") from exc
    except SupabaseError as exc:
        raise _storage_error(exc) from exc


@router.post("/{external_id}/audit", response_model=Lead)
async def audit_lead_website(
    external_id: str,
    repository=Depends(get_lead_repository),  # noqa: B008
    ctx=Depends(get_access_context),  # noqa: B008
    auditor=Depends(get_web_auditor),  # noqa: B008
):
    """Audit the lead's website and store the result with the lead."""
    try:
        lead = await repository.get(ctx, external_id)
        if lead is None:
            raise HTTPException(status_code=404, detail="No existe ese lead.")
        if not lead.website:
            raise HTTPException(status_code=422, detail="Este lead no tiene sitio web registrado.")
        if is_social_profile(lead.website):
            raise HTTPException(status_code=422, detail="Este lead solo tiene redes sociales; no hay web que auditar.")
        try:
            audit = await auditor.audit(lead.website)
        except UnsafeUrlError as exc:
            raise HTTPException(status_code=422, detail="El sitio web del lead no es una URL pública válida.") from exc
        return await repository.save_audit(ctx, external_id, audit)
    except RepositoryNotFoundError as exc:
        raise HTTPException(status_code=404, detail="No existe ese lead.") from exc
    except SupabaseError as exc:
        raise _storage_error(exc) from exc


@router.post("/{external_id}/enrich", response_model=Lead)
async def enrich_lead_contacts(
    external_id: str,
    repository=Depends(get_lead_repository),  # noqa: B008
    ctx=Depends(get_access_context),  # noqa: B008
    auditor=Depends(get_web_auditor),  # noqa: B008
    places=Depends(get_places_client),  # noqa: B008
):
    """Find the lead's public contacts (Google Maps listing if configured, and its website)."""
    try:
        lead = await repository.get(ctx, external_id)
        if lead is None:
            raise HTTPException(status_code=404, detail="No existe ese lead.")
        enrichment, audit = await enrich_lead(lead, places=places, auditor=auditor)
        stored, stored_audit = without_google_content(lead, enrichment, audit)
        if stored_audit is not None:
            await repository.save_audit(ctx, external_id, stored_audit)
        saved = await repository.save_enrichment(ctx, external_id, stored)
        # The person sees everything now; only what may be kept was stored.
        return saved.model_copy(update={"enrichment": enrichment})
    except RepositoryNotFoundError as exc:
        raise HTTPException(status_code=404, detail="No existe ese lead.") from exc
    except SupabaseError as exc:
        raise _storage_error(exc) from exc


@router.post("/{external_id}/sales-brief", response_model=Lead)
async def create_sales_brief(
    external_id: str,
    payload: SalesBriefRequest | None = None,
    repository=Depends(get_lead_repository),  # noqa: B008
    ctx=Depends(get_access_context),  # noqa: B008
    llm=Depends(get_llm_provider),  # noqa: B008
):
    """Explain the business and draft an opening message (never sent automatically)."""
    try:
        lead = await repository.get(ctx, external_id)
        if lead is None:
            raise HTTPException(status_code=404, detail="No existe ese lead.")
        brief = await build_sales_brief(lead, lead.enrichment, payload or SalesBriefRequest(), llm)
        return await repository.save_sales_brief(ctx, external_id, brief)
    except RepositoryNotFoundError as exc:
        raise HTTPException(status_code=404, detail="No existe ese lead.") from exc
    except SupabaseError as exc:
        raise _storage_error(exc) from exc
