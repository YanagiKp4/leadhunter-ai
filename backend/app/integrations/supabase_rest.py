"""Minimal async client for Supabase's REST (PostgREST) and Auth endpoints.

User requests send the publishable/anon key in `apikey` and the user's access
token as `Authorization: Bearer`, so Row Level Security applies to every query.
The secret/service key is only used for the backend readiness check.
"""

from typing import Any

import httpx


class SupabaseError(Exception):
    """Supabase returned an error or could not be reached."""


class SupabaseAuthError(SupabaseError):
    """The access token is missing, invalid, expired or not allowed."""


class SupabasePermissionError(SupabaseAuthError):
    """The token is valid but the database denied the operation (HTTP 403, e.g. RLS or grants)."""


class SupabaseRest:
    def __init__(
        self,
        url: str,
        anon_key: str,
        *,
        service_key: str | None = None,
        timeout_seconds: float = 20,
    ) -> None:
        self.url = url.rstrip("/")
        self._anon_key = anon_key
        self._service_key = service_key
        self._timeout = timeout_seconds

    def _headers(self, access_token: str | None, prefer: str | None) -> dict[str, str]:
        headers = {"apikey": self._anon_key}
        if access_token:
            headers["Authorization"] = f"Bearer {access_token}"
        if prefer:
            headers["Prefer"] = prefer
        return headers

    async def _send(self, method: str, url: str, *, headers: dict, params=None, json=None) -> Any:
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.request(method, url, headers=headers, params=params, json=json)
        except httpx.HTTPError as exc:
            raise SupabaseError(f"Supabase request failed: {type(exc).__name__}") from exc
        if response.status_code == 403:
            raise SupabasePermissionError(f"Supabase denied the operation: {_pg_error(response)}")
        if response.status_code == 401:
            raise SupabaseAuthError("Supabase rejected the access token (HTTP 401)")
        if response.status_code >= 400:
            raise SupabaseError(f"Supabase returned HTTP {response.status_code}")
        if not response.content:
            return None
        try:
            return response.json()
        except ValueError as exc:
            raise SupabaseError("Supabase returned invalid JSON") from exc

    async def rest(
        self,
        method: str,
        table: str,
        *,
        access_token: str,
        params: dict | None = None,
        json: Any = None,
        prefer: str | None = None,
    ) -> Any:
        return await self._send(
            method,
            f"{self.url}/rest/v1/{table}",
            headers=self._headers(access_token, prefer),
            params=params,
            json=json,
        )

    async def rpc(self, function: str, *, access_token: str, args: dict) -> Any:
        return await self.rest("POST", f"rpc/{function}", access_token=access_token, json=args)

    async def sign_in_with_password(self, email: str, password: str) -> dict:
        data = await self._send(
            "POST",
            f"{self.url}/auth/v1/token",
            headers=self._headers(None, None),
            params={"grant_type": "password"},
            json={"email": email, "password": password},
        )
        if not isinstance(data, dict) or "access_token" not in data:
            raise SupabaseAuthError("Supabase did not return an access token")
        return data

    async def schema_state(self) -> str | None:
        """Read the migration marker with the backend-only secret/service key."""
        if not self._service_key:
            return None
        rows = await self._send(
            "GET",
            f"{self.url}/rest/v1/brain_schema_state",
            headers={"apikey": self._service_key},
            params={"select": "security_state"},
        )
        if not isinstance(rows, list) or len(rows) != 1:
            return None
        return rows[0].get("security_state")


def _pg_error(response: httpx.Response) -> str:
    """PostgREST error code and message (no request data) for logs."""
    try:
        body = response.json()
    except ValueError:
        return f"HTTP {response.status_code}"
    if not isinstance(body, dict):
        return f"HTTP {response.status_code}"
    return f"HTTP {response.status_code} code={body.get('code')} message={body.get('message')}"
