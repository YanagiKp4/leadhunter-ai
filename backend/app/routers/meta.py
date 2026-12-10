"""Catalogs the UI needs: districts, categories, lead statuses and enabled features."""

from fastapi import APIRouter, Depends

from app.core.config import settings
from app.core.dependencies import get_supabase
from app.domain.geography import LIMA_DISTRICTS
from app.schemas.lead import LEAD_STATUS_LABELS
from app.services.discovery import SUPPORTED_DISCOVERY_CATEGORIES

router = APIRouter(tags=["meta"])

CATEGORY_LABELS: dict[str, str] = {
    "all": "Todas",
    "restaurant": "Restaurantes y cafés",
    "shop": "Tiendas",
    "healthcare": "Salud",
    "office": "Oficinas",
    "hotel": "Hoteles",
}


@router.get("/meta")
async def meta(supabase=Depends(get_supabase)):  # noqa: B008
    return {
        "districts": list(LIMA_DISTRICTS),
        "categories": [
            {"value": value, "label": CATEGORY_LABELS.get(value, value)}
            for value in sorted(SUPPORTED_DISCOVERY_CATEGORIES, key=lambda v: (v != "all", v))
        ],
        "lead_statuses": [{"value": key, "label": label} for key, label in LEAD_STATUS_LABELS.items()],
        "storage": "supabase" if supabase is not None else "memory",
        "llm_enabled": settings.llm_provider != "none",
        "pagespeed_enabled": settings.pagespeed_enabled,
        "google_places_enabled": settings.google_places_api_key is not None,
    }
