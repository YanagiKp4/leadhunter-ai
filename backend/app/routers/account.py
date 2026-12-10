"""Helpers to use Supabase Auth and tenants without a frontend yet."""

import logging

from fastapi import APIRouter, Depends, Header, HTTPException

from app.core.dependencies import get_supabase
from app.integrations.supabase_rest import (
    SupabaseAuthError,
    SupabaseError,
    SupabasePermissionError,
)
from app.schemas.lead import LoginRequest, LoginResponse, Tenant, TenantCreateRequest

router = APIRouter(tags=["account"])
logger = logging.getLogger(__name__)


def _auth_error(exc: SupabaseAuthError) -> HTTPException:
    if isinstance(exc, SupabasePermissionError):
        logger.warning("Supabase permission denied: %s", exc)
        return HTTPException(status_code=403, detail="La base de datos no permitió la operación (permisos).")
    return HTTPException(status_code=401, detail="Token inválido o vencido.")


def _require_supabase(supabase):
    if supabase is None:
        raise HTTPException(status_code=503, detail="Supabase no está configurado (SUPABASE_URL y SUPABASE_ANON_KEY).")
    return supabase


def _bearer(authorization: str | None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Falta el token de acceso (Authorization: Bearer ...).")
    return authorization.split(" ", 1)[1].strip()


@router.post("/auth/login", response_model=LoginResponse)
async def login(payload: LoginRequest, supabase=Depends(get_supabase)):  # noqa: B008
    client = _require_supabase(supabase)
    try:
        data = await client.sign_in_with_password(payload.email, payload.password)
    except SupabaseError as exc:
        raise HTTPException(status_code=401, detail="Correo o contraseña incorrectos.") from exc
    return LoginResponse(access_token=data["access_token"], expires_in=data.get("expires_in"))


@router.get("/tenants", response_model=list[Tenant])
async def list_tenants(
    authorization: str | None = Header(default=None),
    supabase=Depends(get_supabase),  # noqa: B008
):
    client = _require_supabase(supabase)
    try:
        rows = await client.rest(
            "GET", "tenants", access_token=_bearer(authorization), params={"select": "id,name,slug"},
        )
    except SupabaseAuthError as exc:
        raise _auth_error(exc) from exc
    except SupabaseError as exc:
        raise HTTPException(status_code=502, detail="No se pudo acceder a la base de datos.") from exc
    return rows or []


@router.post("/tenants", response_model=Tenant)
async def create_tenant(
    payload: TenantCreateRequest,
    authorization: str | None = Header(default=None),
    supabase=Depends(get_supabase),  # noqa: B008
):
    client = _require_supabase(supabase)
    token = _bearer(authorization)
    try:
        tenant_id = await client.rpc(
            "create_tenant", access_token=token,
            args={"tenant_name": payload.name, "tenant_slug": payload.slug},
        )
    except SupabaseAuthError as exc:
        raise _auth_error(exc) from exc
    except SupabaseError as exc:
        raise HTTPException(status_code=409, detail="No se pudo crear la empresa (¿el slug ya existe?).") from exc
    return Tenant(id=str(tenant_id), name=payload.name, slug=payload.slug)
