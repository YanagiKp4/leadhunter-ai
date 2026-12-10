"""Free website audit for prospects that have a site: reachability, HTTPS, mobile, WhatsApp, social.

Only public http(s) URLs on ports 80/443 are fetched, and every redirect is re-checked,
so the API cannot be used to reach internal services (SSRF).
"""

import asyncio
import ipaddress
import re
import socket
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from html import unescape
from urllib.parse import urljoin, urlsplit

import httpx

from app.core.config import settings
from app.schemas.audit import WebAuditResult
from app.services.contact_extraction import (
    extract_contacts,
    find_contact_page,
    merge_contacts,
)

AUDITOR_VERSION = "web-audit-v2"
MAX_REDIRECTS = 5
MAX_BYTES = 1_500_000
USER_AGENT = "LeadHunterAI-WebAudit/0.1 (+public website check)"

SOCIAL_PATTERNS = {
    "facebook": re.compile(r"facebook\.com/(?!sharer|share|plugins|tr\b)", re.IGNORECASE),
    "instagram": re.compile(r"instagram\.com/", re.IGNORECASE),
    "tiktok": re.compile(r"tiktok\.com/@", re.IGNORECASE),
    "youtube": re.compile(r"youtube\.com/(?:@|channel/|c/|user/)", re.IGNORECASE),
    "linkedin": re.compile(r"linkedin\.com/(?:company|in)/", re.IGNORECASE),
}
WHATSAPP_PATTERN = re.compile(r"(?:wa\.me/|api\.whatsapp\.com/send|whatsapp://send|web\.whatsapp\.com/send)", re.IGNORECASE)
VIEWPORT_PATTERN = re.compile(r"<meta[^>]+name=[\"']viewport[\"']", re.IGNORECASE)
TITLE_PATTERN = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
DESCRIPTION_PATTERN = re.compile(r"<meta[^>]+name=[\"']description[\"'][^>]*content=[\"']\s*[^\"'\s]", re.IGNORECASE)
FORM_PATTERN = re.compile(r"<form\b", re.IGNORECASE)
GENERATOR_PATTERN = re.compile(r"<meta[^>]+name=[\"']generator[\"'][^>]*content=[\"']([^\"']+)", re.IGNORECASE)
PLATFORM_MARKERS = (
    ("Wix", re.compile(r"static\.wixstatic\.com|wix\.com", re.IGNORECASE)),
    ("Shopify", re.compile(r"cdn\.shopify\.com", re.IGNORECASE)),
    ("WordPress", re.compile(r"/wp-content/|/wp-includes/", re.IGNORECASE)),
    ("Squarespace", re.compile(r"squarespace\.com", re.IGNORECASE)),
    ("Google Sites", re.compile(r"sites\.google\.com", re.IGNORECASE)),
)

Resolver = Callable[[str], Awaitable[list[str]]]


class UnsafeUrlError(ValueError):
    """The URL is not a public http(s) address on a standard port."""


async def _resolve(host: str) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return [info[4][0] for info in infos]


def normalize_url(raw: str) -> str:
    value = (raw or "").strip()
    if not value:
        raise UnsafeUrlError("empty URL")
    if "://" not in value:
        value = "https://" + value
    return value


async def ensure_public_url(url: str, resolver: Resolver = _resolve) -> None:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise UnsafeUrlError("only http and https are allowed")
    if not parts.hostname or parts.username or parts.password:
        raise UnsafeUrlError("invalid host")
    host = parts.hostname.rstrip(".").lower()
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal", ".lan")):
        raise UnsafeUrlError("local host names are not allowed")
    if parts.port not in (None, 80, 443):
        raise UnsafeUrlError("only ports 80 and 443 are allowed")
    try:
        addresses = [ipaddress.ip_address(parts.hostname)]
    except ValueError:
        try:
            addresses = [ipaddress.ip_address(item) for item in await resolver(parts.hostname)]
        except (OSError, ValueError) as exc:
            raise UnsafeUrlError("host does not resolve") from exc
    if not addresses or not all(address.is_global for address in addresses):
        raise UnsafeUrlError("host is not a public address")


def _detect_platform(html: str) -> str | None:
    generator = GENERATOR_PATTERN.search(html)
    if generator:
        return unescape(generator.group(1)).strip()[:60]
    for name, pattern in PLATFORM_MARKERS:
        if pattern.search(html):
            return name
    return None


def build_findings(result: WebAuditResult) -> tuple[list[str], list[str]]:
    findings: list[str] = []
    services: list[str] = []
    if not result.reachable:
        findings.append("El sitio no respondió o devolvió error; puede estar caído o el dominio vencido.")
        services.append("Página web nueva o recuperación del dominio")
        return findings, services
    if not result.https:
        findings.append("El sitio no usa HTTPS; los navegadores lo marcan como no seguro.")
        services.append("Certificado SSL / HTTPS")
    if result.mobile_friendly is False:
        findings.append("No tiene la etiqueta viewport: probablemente se ve mal en celulares.")
        services.append("Rediseño adaptable a móviles")
    if result.response_ms is not None and result.response_ms > 3000:
        findings.append(f"La página tardó {result.response_ms / 1000:.1f} s en responder.")
        services.append("Optimización de velocidad")
    if result.pagespeed_mobile_score is not None and result.pagespeed_mobile_score < 50:
        findings.append(f"PageSpeed móvil bajo: {result.pagespeed_mobile_score}/100.")
        if "Optimización de velocidad" not in services:
            services.append("Optimización de velocidad")
    if not result.has_whatsapp_link:
        findings.append("No tiene botón o enlace directo a WhatsApp.")
        services.append("Botón de WhatsApp y atención por WhatsApp Business")
    if not result.social_links:
        findings.append("No enlaza a redes sociales.")
        services.append("Gestión de redes sociales")
    if not result.title or not result.has_meta_description:
        findings.append("Le falta título o descripción para Google.")
        services.append("SEO local básico y Google Business Profile")
    if not result.has_contact_form:
        findings.append("No se detectó formulario de contacto.")
    if not findings:
        findings.append("El sitio cumple lo básico; conviene revisar contenido y conversiones.")
        services.append("Auditoría de conversión y contenido")
    return findings, services


class WebAuditor:
    def __init__(
        self,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        resolver: Resolver = _resolve,
        timeout_seconds: float = 10,
        pagespeed_enabled: bool | None = None,
        pagespeed_api_key: str | None = None,
    ) -> None:
        self._transport = transport
        self._resolver = resolver
        self._timeout = timeout_seconds
        self._pagespeed_enabled = settings.pagespeed_enabled if pagespeed_enabled is None else pagespeed_enabled
        key = settings.pagespeed_api_key.get_secret_value() if settings.pagespeed_api_key else None
        self._pagespeed_key = pagespeed_api_key or key

    def _client(self, timeout: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=timeout,
            transport=self._transport,
            follow_redirects=False,
            headers={"User-Agent": USER_AGENT},
        )

    async def _fetch(self, url: str) -> tuple[httpx.Response, str, str, float]:
        """GET with manual redirects; each hop is checked before connecting."""
        current = url
        start = time.monotonic()
        async with self._client(self._timeout) as client:
            for _ in range(MAX_REDIRECTS + 1):
                await ensure_public_url(current, self._resolver)
                async with client.stream("GET", current) as response:
                    if response.is_redirect and response.headers.get("location"):
                        current = urljoin(current, response.headers["location"])
                        continue
                    body = b""
                    async for chunk in response.aiter_bytes():
                        body += chunk
                        if len(body) >= MAX_BYTES:
                            break
                    elapsed_ms = (time.monotonic() - start) * 1000
                    text = body.decode(response.encoding or "utf-8", errors="replace")
                    return response, current, text, elapsed_ms
        raise httpx.TooManyRedirects("too many redirects")

    async def _pagespeed(self, url: str) -> int | None:
        params = {"url": url, "strategy": "mobile", "category": "performance"}
        if self._pagespeed_key:
            params["key"] = self._pagespeed_key
        try:
            async with httpx.AsyncClient(timeout=90, transport=self._transport) as client:
                response = await client.get(
                    "https://www.googleapis.com/pagespeedonline/v5/runPagespeed", params=params,
                )
                response.raise_for_status()
                score = response.json()["lighthouseResult"]["categories"]["performance"]["score"]
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return None
        return round(float(score) * 100) if score is not None else None

    async def _contacts(self, html: str, final_url: str):
        """Contacts on the home page plus, if linked, the site's own contact page."""
        contacts = extract_contacts(html)
        contact_page = find_contact_page(html, final_url)
        if contact_page and contact_page.rstrip("/") != final_url.rstrip("/"):
            try:
                _, _, page_html, _ = await self._fetch(contact_page)
                contacts = merge_contacts(contacts, extract_contacts(page_html))
            except (httpx.HTTPError, UnicodeError, UnsafeUrlError):
                pass
        return contacts

    async def audit(self, website: str) -> WebAuditResult:
        url = normalize_url(website)
        await ensure_public_url(url, self._resolver)
        result = WebAuditResult(website=website, checked_at=datetime.now(UTC), auditor_version=AUDITOR_VERSION)
        try:
            response, final_url, html, elapsed_ms = await self._fetch(url)
        except UnsafeUrlError:
            raise
        except (httpx.HTTPError, UnicodeError):
            if url.startswith("https://"):
                try:
                    response, final_url, html, elapsed_ms = await self._fetch("http://" + url[len("https://"):])
                except (httpx.HTTPError, UnicodeError):
                    response = None
            else:
                response = None
        if response is not None:
            title = TITLE_PATTERN.search(html)
            result = result.model_copy(update={
                "final_url": final_url,
                "status_code": response.status_code,
                "reachable": response.status_code < 400,
                "https": final_url.startswith("https://"),
                "response_ms": round(elapsed_ms),
                "mobile_friendly": bool(VIEWPORT_PATTERN.search(html)),
                "title": unescape(title.group(1)).strip()[:150] if title else None,
                "has_meta_description": bool(DESCRIPTION_PATTERN.search(html)),
                "has_whatsapp_link": bool(WHATSAPP_PATTERN.search(html)),
                "has_contact_form": bool(FORM_PATTERN.search(html)),
                "social_links": [name for name, pattern in SOCIAL_PATTERNS.items() if pattern.search(html)],
                "platform": _detect_platform(html),
                "contacts": await self._contacts(html, final_url),
            })
            if result.reachable and self._pagespeed_enabled:
                result = result.model_copy(update={"pagespeed_mobile_score": await self._pagespeed(final_url)})
        findings, services = build_findings(result)
        return result.model_copy(update={"findings": findings, "recommended_services": services})
