"""Small synchronous client for the LeadHunter AI backend, used by the Streamlit UI."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

import httpx

DEFAULT_TIMEOUT = httpx.Timeout(90.0, connect=5.0)


class ApiError(Exception):
    """The backend answered with an error, or could not be reached."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class LeadHunterClient:
    def __init__(
        self,
        base_url: str,
        *,
        access_token: str | None = None,
        tenant_id: str | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.access_token = access_token
        self.tenant_id = tenant_id
        self._transport = transport

    # -- plumbing -----------------------------------------------------------------
    def _headers(self) -> dict[str, str]:
        headers: dict[str, str] = {}
        if self.access_token:
            headers["Authorization"] = f"Bearer {self.access_token}"
        if self.tenant_id:
            headers["X-Tenant-Id"] = self.tenant_id
        return headers

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            with httpx.Client(timeout=DEFAULT_TIMEOUT, transport=self._transport) as client:
                response = client.request(method, f"{self.base_url}{path}", headers=self._headers(), **kwargs)
        except httpx.TimeoutException as exc:
            raise ApiError("El backend tardó demasiado en responder.") from exc
        except httpx.HTTPError as exc:
            raise ApiError(f"No se pudo conectar con el backend en {self.base_url}.") from exc
        if response.status_code >= 400:
            raise ApiError(_error_detail(response), response.status_code)
        if not response.content:
            return None
        try:
            return response.json()
        except ValueError as exc:  # e.g. the panel's own address, which answers with a web page
            raise ApiError(
                f"En {self.base_url} hay una página web, no el backend. Suele estar en http://localhost:8000.",
            ) from exc

    # -- catalog and health -------------------------------------------------------
    def meta(self) -> dict[str, Any]:
        return self._request("GET", "/api/v1/meta")

    def health_db(self) -> dict[str, Any]:
        return self._request("GET", "/health/db")

    # -- account ------------------------------------------------------------------
    def login(self, email: str, password: str) -> str:
        data = self._request("POST", "/api/v1/auth/login", json={"email": email, "password": password})
        return data["access_token"]

    def tenants(self) -> list[dict[str, Any]]:
        return self._request("GET", "/api/v1/tenants")

    def create_tenant(self, name: str, slug: str) -> dict[str, Any]:
        return self._request("POST", "/api/v1/tenants", json={"name": name, "slug": slug})

    # -- prospects ----------------------------------------------------------------
    def search(
        self, district: str, category: str = "all", limit: int = 30, independent_only: bool = True,
    ) -> dict[str, Any]:
        return self._request(
            "POST", "/api/v1/prospects/search",
            json={"district": district, "category": category, "limit": limit, "independent_only": independent_only},
        )

    def audit_website(self, website: str) -> dict[str, Any]:
        return self._request("POST", "/api/v1/prospects/audit", json={"website": website})

    def outreach_draft(
        self, prospect: dict[str, Any], sender_name: str, sender_business: str | None, channel: str,
    ) -> dict[str, Any]:
        payload = {
            "prospect": prospect,
            "sender_name": sender_name,
            "sender_business": sender_business or None,
            "channel": channel,
        }
        return self._request("POST", "/api/v1/prospects/outreach-draft", json=payload)

    # -- leads (mini CRM) ---------------------------------------------------------
    def save_leads(self, prospects: list[dict[str, Any]]) -> dict[str, Any]:
        return self._request("POST", "/api/v1/leads", json={"prospects": prospects})

    def list_leads(
        self, status: str | None = None, district: str | None = None, limit: int = 100,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit}
        if status:
            params["status"] = status
        if district:
            params["district"] = district
        return self._request("GET", "/api/v1/leads", params=params)

    def update_lead(
        self, external_id: str, *, lead_status: str | None = None, lead_notes: str | None = None,
    ) -> dict[str, Any]:
        changes: dict[str, Any] = {}
        if lead_status is not None:
            changes["lead_status"] = lead_status
        if lead_notes is not None:
            changes["lead_notes"] = lead_notes
        return self._request("PATCH", f"/api/v1/leads/{_path_id(external_id)}", json=changes)

    def audit_lead(self, external_id: str) -> dict[str, Any]:
        return self._request("POST", f"/api/v1/leads/{_path_id(external_id)}/audit")

    def enrich_lead(self, external_id: str) -> dict[str, Any]:
        return self._request("POST", f"/api/v1/leads/{_path_id(external_id)}/enrich")

    def sales_brief(
        self, external_id: str, sender_name: str | None = None, sender_business: str | None = None,
    ) -> dict[str, Any]:
        payload = {"sender_name": sender_name or None, "sender_business": sender_business or None}
        return self._request("POST", f"/api/v1/leads/{_path_id(external_id)}/sales-brief", json=payload)

    # -- interesados (people who asked on the agency's website) ----------------------
    def list_interesados(self, estado: str | None = None) -> list[dict[str, Any]]:
        return self._request("GET", "/api/v1/interesados", params={"estado": estado} if estado else None)

    def update_interesado(self, interesado_id: str, estado: str) -> dict[str, Any]:
        return self._request("PATCH", f"/api/v1/interesados/{_path_id(interesado_id)}", json={"estado": estado})


def _path_id(external_id: str) -> str:
    # External ids look like "osm:node:123": keep ":" readable and escape anything else.
    return quote(external_id, safe=":")


def _error_detail(response: httpx.Response) -> str:
    try:
        detail = response.json().get("detail")
    except ValueError:
        detail = None
    if isinstance(detail, str) and detail:
        return detail
    if isinstance(detail, list) and detail:
        first = detail[0]
        if isinstance(first, dict) and first.get("msg"):
            return f"Datos no válidos: {first['msg']}"
    return f"El backend respondió con error {response.status_code}."
