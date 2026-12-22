"""People who asked for a service on the agency's website. Brain reads them and changes their status."""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app.core.dependencies import get_access_context, get_supabase
from app.integrations.supabase_rest import SupabaseError
from app.routers.leads import storage_error
from app.schemas.lead import LeadStatus

router = APIRouter(prefix="/interesados", tags=["interesados"])


class Interesado(BaseModel):
    id: UUID
    nombre: str
    negocio: str
    whatsapp: str
    distrito: str
    servicio: str
    mensaje: str | None = None
    estado: LeadStatus
    created_at: datetime


class InteresadoUpdate(BaseModel):
    estado: LeadStatus


_SELECT = ",".join(Interesado.model_fields)


def _require_supabase(supabase=Depends(get_supabase)):  # noqa: B008
    if supabase is None:
        raise HTTPException(status_code=503, detail="Los interesados de la web necesitan Supabase configurado.")
    return supabase


@router.get("", response_model=list[Interesado])
async def list_interesados(
    estado: LeadStatus | None = None,
    limit: int = Query(default=200, ge=1, le=200),
    supabase=Depends(_require_supabase),  # noqa: B008
    ctx=Depends(get_access_context),  # noqa: B008
):
    params = {
        "select": _SELECT, "tenant_id": f"eq.{ctx.tenant_id}", "order": "created_at.desc", "limit": str(limit),
    }
    if estado:
        params["estado"] = f"eq.{estado}"
    try:
        return await supabase.rest("GET", "interesados", access_token=ctx.access_token, params=params) or []
    except SupabaseError as exc:
        raise storage_error(exc) from exc


@router.patch("/{interesado_id}", response_model=Interesado)
async def update_interesado(
    interesado_id: UUID,
    changes: InteresadoUpdate,
    supabase=Depends(_require_supabase),  # noqa: B008
    ctx=Depends(get_access_context),  # noqa: B008
):
    try:
        rows = await supabase.rest(
            "PATCH", "interesados",
            access_token=ctx.access_token,
            params={"tenant_id": f"eq.{ctx.tenant_id}", "id": f"eq.{interesado_id}", "select": _SELECT},
            json={"estado": changes.estado},
            prefer="return=representation",
        )
    except SupabaseError as exc:
        raise storage_error(exc) from exc
    if not rows:
        raise HTTPException(status_code=404, detail="No existe ese interesado o no tienes permiso para editarlo.")
    return rows[0]
