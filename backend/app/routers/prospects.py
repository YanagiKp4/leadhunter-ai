import logging

import httpx
from fastapi import APIRouter, Depends, HTTPException

from app.core.dependencies import get_discovery_provider
from app.schemas.prospect import SearchRequest, SearchResponse
from app.services.discovery import (
    SUPPORTED_DISCOVERY_CATEGORIES,
    DiscoveryNotFoundError,
    DiscoveryProviderError,
    DiscoveryTimeoutError,
)
from app.services.prospect_pipeline import run_prospect_pipeline

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/prospects", tags=["prospects"])


def _is_district_not_found(error: ValueError) -> bool:
    return str(error).startswith((
        "No se encontró el distrito:",
        "No se obtuvo área de búsqueda para:",
    ))


@router.post("/search", response_model=SearchResponse)
async def search_prospects(payload: SearchRequest, provider=Depends(get_discovery_provider)):  # noqa: B008
    if payload.category not in SUPPORTED_DISCOVERY_CATEGORIES:
        logger.warning("Prospect search rejected: error_type=InvalidCategory")
        raise HTTPException(status_code=422, detail="La categoría solicitada no es válida.")

    try:
        return await run_prospect_pipeline(payload.district, payload.category, payload.limit, provider)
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
