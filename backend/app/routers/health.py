from fastapi import APIRouter, Depends

from app.core.dependencies import get_supabase
from app.integrations.supabase_rest import SupabaseError

router = APIRouter(tags=["health"])


@router.get("/health")
async def health():
    return {"status": "ok", "service": "leadhunter-ai"}


@router.get("/health/db")
async def health_db(supabase=Depends(get_supabase)):  # noqa: B008
    """Report whether Supabase is configured and the migrations reached the 'ready' state."""
    if supabase is None:
        return {"storage": "memory", "ready": False, "detail": "Supabase no configurado; los leads viven en memoria."}
    try:
        state = await supabase.schema_state()
    except SupabaseError:
        return {"storage": "supabase", "ready": False, "detail": "No se pudo leer el estado del esquema."}
    if state is None:
        return {"storage": "supabase", "ready": None, "detail": "Configura SUPABASE_SERVICE_ROLE_KEY para verificar el esquema."}
    return {"storage": "supabase", "ready": state == "ready", "schema_state": state}
