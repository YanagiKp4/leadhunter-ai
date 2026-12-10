import logging

import httpx
from fastapi import APIRouter, Depends, HTTPException

from app.core.dependencies import (
    get_discovery_provider,
    get_llm_provider,
    get_web_auditor,
)
from app.schemas.audit import WebAuditRequest, WebAuditResult
from app.schemas.prospect import (
    OutreachDraftRequest,
    OutreachDraftResponse,
    SearchRequest,
    SearchResponse,
)
from app.services.discovery import (
    SUPPORTED_DISCOVERY_CATEGORIES,
    DiscoveryNotFoundError,
    DiscoveryProviderError,
    DiscoveryTimeoutError,
)
from app.services.llm import LLMError
from app.services.outreach import generate_outreach_draft
from app.services.prospect_pipeline import run_prospect_pipeline
from app.services.web_audit import UnsafeUrlError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/prospects", tags=["prospects"])


_NOT_FOUND = (404, "No se encontró el distrito solicitado.")
_TIMEOUT = (504, "El proveedor externo tardó demasiado en responder.")
_PROVIDER_FAILED = (502, "No se pudo completar la consulta al proveedor externo.")
_UNEXPECTED = (500, "No se pudo completar la búsqueda.")
_DISTRICT_ERROR_PREFIXES = ("No se encontró el distrito:", "No se obtuvo área de búsqueda para:")


def _search_error(exc: Exception) -> tuple[int, str]:
    """Map a pipeline failure to a public status and message without leaking internals."""
    if isinstance(exc, DiscoveryNotFoundError):
        return _NOT_FOUND
    if isinstance(exc, ValueError) and str(exc).startswith(_DISTRICT_ERROR_PREFIXES):
        return _NOT_FOUND
    if isinstance(exc, (DiscoveryTimeoutError, httpx.TimeoutException, TimeoutError)):
        return _TIMEOUT
    if isinstance(exc, (DiscoveryProviderError, httpx.HTTPError)):
        return _PROVIDER_FAILED
    return _UNEXPECTED


@router.post("/search", response_model=SearchResponse)
async def search_prospects(
    payload: SearchRequest,
    provider=Depends(get_discovery_provider),  # noqa: B008
    llm=Depends(get_llm_provider),  # noqa: B008
):
    if payload.category not in SUPPORTED_DISCOVERY_CATEGORIES:
        logger.warning("Prospect search rejected: error_type=InvalidCategory")
        raise HTTPException(status_code=422, detail="La categoría solicitada no es válida.")

    try:
        return await run_prospect_pipeline(
            payload.district, payload.category, payload.limit, provider, llm,
            independent_only=payload.independent_only,
        )
    except Exception as exc:
        status_code, detail = _search_error(exc)
        log = logger.error if status_code == 500 else logger.warning
        log("Prospect search failed: status=%s error_type=%s", status_code, type(exc).__name__)
        raise HTTPException(status_code=status_code, detail=detail) from exc


@router.post("/outreach-draft", response_model=OutreachDraftResponse)
async def create_outreach_draft(
    payload: OutreachDraftRequest,
    llm=Depends(get_llm_provider),  # noqa: B008
):
    if llm is None:
        raise HTTPException(
            status_code=503,
            detail="La IA no está configurada. Define LLM_PROVIDER (groq u ollama) en .env.",
        )
    try:
        return await generate_outreach_draft(payload, llm)
    except LLMError as exc:
        logger.warning("Outreach draft failed: error_type=%s", type(exc).__name__)
        raise HTTPException(status_code=502, detail="El proveedor de IA no pudo generar el borrador.") from exc


@router.post("/audit", response_model=WebAuditResult)
async def audit_website(payload: WebAuditRequest, auditor=Depends(get_web_auditor)):  # noqa: B008
    try:
        return await auditor.audit(payload.website)
    except UnsafeUrlError as exc:
        raise HTTPException(status_code=422, detail="La URL debe ser un sitio web público (http o https).") from exc
