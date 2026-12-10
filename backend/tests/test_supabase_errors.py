import asyncio

import httpx
import pytest

from app.integrations import supabase_rest
from app.integrations.supabase_rest import (
    SupabaseAuthError,
    SupabasePermissionError,
    SupabaseRest,
)


def patch_client(monkeypatch, status, body):
    real = httpx.AsyncClient

    def handler(request):
        return httpx.Response(status, json=body)

    monkeypatch.setattr(
        supabase_rest.httpx, "AsyncClient",
        lambda **kwargs: real(transport=httpx.MockTransport(handler), **kwargs),
    )


def test_403_is_a_permission_error_with_postgrest_code(monkeypatch):
    patch_client(monkeypatch, 403, {"code": "42501", "message": "permission denied for schema auth"})
    client = SupabaseRest("https://x.supabase.co", "anon")
    with pytest.raises(SupabasePermissionError, match="code=42501"):
        asyncio.run(client.rpc("create_tenant", access_token="t", args={}))


def test_401_is_an_auth_error_but_not_permission(monkeypatch):
    patch_client(monkeypatch, 401, {"message": "JWT expired"})
    client = SupabaseRest("https://x.supabase.co", "anon")
    with pytest.raises(SupabaseAuthError) as info:
        asyncio.run(client.rpc("create_tenant", access_token="t", args={}))
    assert not isinstance(info.value, SupabasePermissionError)
