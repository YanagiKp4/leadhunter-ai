import logging

from fastapi import FastAPI

from app.core.config import ENV_FILES, settings
from app.routers.account import router as account_router
from app.routers.health import router as health_router
from app.routers.interesados import router as interesados_router
from app.routers.leads import router as leads_router
from app.routers.meta import router as meta_router
from app.routers.prospects import router as prospects_router

logging.basicConfig(level=settings.log_level)
_found = [str(path.resolve()) for path in ENV_FILES if path.is_file()]
logging.getLogger("app").info(
    "Config: .env=%s storage=%s llm=%s",
    ", ".join(dict.fromkeys(_found)) or "no encontrado",
    "supabase" if settings.supabase_url and settings.supabase_anon_key else "memoria",
    settings.llm_provider,
)

app = FastAPI(title=settings.app_name, version="0.1.0")
app.include_router(health_router)
app.include_router(prospects_router, prefix=settings.api_v1_prefix)
app.include_router(leads_router, prefix=settings.api_v1_prefix)
app.include_router(interesados_router, prefix=settings.api_v1_prefix)
app.include_router(account_router, prefix=settings.api_v1_prefix)
app.include_router(meta_router, prefix=settings.api_v1_prefix)

@app.get("/")
async def root():
    return {"name": settings.app_name, "status": "running", "docs": "/docs"}
