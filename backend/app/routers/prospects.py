from fastapi import APIRouter, Depends, HTTPException
from app.core.dependencies import get_discovery_provider
from app.schemas.prospect import SearchRequest, SearchResponse
from app.services.prospect_pipeline import run_prospect_pipeline

router = APIRouter(prefix="/prospects", tags=["prospects"])

@router.post("/search", response_model=SearchResponse)
async def search_prospects(payload: SearchRequest, provider=Depends(get_discovery_provider)):
    try:
        return await run_prospect_pipeline(payload.district, payload.category, payload.limit, provider)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail="Timeout del proveedor externo.") from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Error consultando fuentes externas: {exc}") from exc
