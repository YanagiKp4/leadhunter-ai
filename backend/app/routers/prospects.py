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


def _is_district_not_found(error: ValueError) -> bool:
    return str(error).startswith((
        "No se encontró el distrito:",
        "No se obtuvo área de búsqueda para:",
    ))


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
        return await run_prospect_pipeline(payload.district, payload.category, payload.limit, provider, llm)
    except DiscoveryNotFoundError as exc:
        logger.warning("Prospect search rejected: error_type=DiscoveryNotFoundError")
        raise HTTPException(status_code=404, detail="No se encontró el distrito solicitado.") from exc
    except DiscoveryTimeoutError as exc:
        logger.warning("Prospect provider timed out: error_type=DiscoveryTimeoutError")
        raise HTTPException(status_code=504, detail="El proveedor externo tardó demasiado en responder.") from exc
    except DiscoveryProviderError as exc:
        logger.warning("Prospect provider failed: error_type=DiscoveryProviderError")
        raise HTTPException(
            status_code=502,
            detail="No se pudo completar la consulta al proveedor externo.",
        ) from exc
    except ValueError as exc:
        if _is_district_not_found(exc):
            logger.warning("Prospect search rejected: error_type=DistrictNotFound")
            raise HTTPException(status_code=404, detail="No se encontró el distrito solicitado.") from exc
        logger.error("Unexpected prospect search failure: error_type=%s", type(exc).__name__)
        raise HTTPException(status_code=500, detail="No se pudo completar la búsqueda.") from exc
    except (httpx.TimeoutException, TimeoutError) as exc:
        logger.warning("Prospect provider timed out: error_type=%s", type(exc).__name__)
        raise HTTPException(status_code=504, detail="El proveedor externo tardó demasiado en responder.") from exc
    except httpx.HTTPError as exc:
        logger.warning("Prospect provider failed: error_type=%s", type(exc).__name__)
        raise HTTPException(
            status_code=502,
            detail="No se pudo completar la consulta al proveedor externo.",
        ) from exc
    except Exception as exc:
        logger.error("Unexpected prospect search failure: error_type=%s", type(exc).__name__)
        raise HTTPException(status_code=500, detail="No se pudo completar la búsqueda.") from exc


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
