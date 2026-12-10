from fastapi import FastAPI

from app.core.config import settings
from app.routers.account import router as account_router
from app.routers.health import router as health_router
from app.routers.leads import router as leads_router
from app.routers.meta import router as meta_router
from app.routers.prospects import router as prospects_router

app = FastAPI(title=settings.app_name, version="0.1.0")
app.include_router(health_router)
app.include_router(prospects_router, prefix=settings.api_v1_prefix)
app.include_router(leads_router, prefix=settings.api_v1_prefix)
app.include_router(account_router, prefix=settings.api_v1_prefix)
app.include_router(meta_router, prefix=settings.api_v1_prefix)

@app.get("/")
async def root():
    return {"name": settings.app_name, "status": "running", "docs": "/docs"}
