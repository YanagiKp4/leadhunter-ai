"""Every morning: pick up to 3 independent businesses and send them to the owner's Telegram.

    python -m app.daily                            # chooses, saves them in "Mis leads" and sends them
    python -m app.daily --dry-run preview.html     # chooses and writes a preview; sends and stores nothing

Businesses are never contacted: the owner reads each draft and decides. The repository is public and
so are its Actions logs, so nothing here prints names, phones or exception details.
"""

import argparse
import asyncio
import re
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from html import escape
from itertools import chain, zip_longest
from pathlib import Path
from urllib.parse import quote, urlencode

import httpx

from app.core.config import settings
from app.core.dependencies import get_discovery_provider, get_web_auditor
from app.domain.geography import resolve_lima_district
from app.domain.prospects.chains import normalize_name
from app.domain.prospects.contacts import is_social_profile, whatsapp_number
from app.integrations.supabase_rest import SupabaseRest
from app.repositories.leads import AccessContext, SupabaseLeadRepository
from app.schemas.enrichment import LeadEnrichment, SalesBrief, SalesBriefRequest
from app.schemas.lead import Lead
from app.schemas.prospect import Prospect
from app.services.contact_extraction import normalize_pe_phone
from app.services.enrichment import enrich_lead
from app.services.prospect_pipeline import run_prospect_pipeline
from app.services.sales_brief import (
    build_sales_brief,
    business_profile,
    detect_situation,
)
from app.services.web_audit import WebAuditor

DAILY_COUNT = 3
MAX_AUDITS = 30
PARALLEL_AUDITS = 5  # more at once makes healthy sites look slow
PAGE = 1000  # PostgREST returns at most 1,000 rows per request
SITUATIONS = ("no_website", "only_social", "website_down", "website_weak")
# These answers usually mean "no robots", not "the site is broken".
BLOCKED_STATUS = {401, 403, 405, 406, 429, 503}

# First words of the recommended offer -> name in the agency's catalogue.
OFFER_PACKAGES = {
    "one page": "Landing page",
    "catálogo": "Catálogo + WhatsApp",
    "web empresarial": "Web empresarial",
}
# Business label of sales_brief.py -> demo of the agency.
DEMOS = {
    "restaurante o café": "Bruma Café",
    "panadería o pastelería": "Bruma Café",
    "salón de belleza o barbería": "Lirio Salón",
    "tienda de ropa o accesorios": "Trama",
    "tienda": "Trama",
}
# Demos made for one kind of business inside a label, found by the words of its category and name.
SPECIFIC_DEMOS = (
    ("salón de belleza o barbería", r"\bbarber|\bbarba\b", "Contrapelo"),
    ("negocio de salud", r"dentist|\bdental|odont|ortodon", "Cúspide"),
    ("negocio de salud", r"psic[oó](?!motri)|(?<![a-z])mental", "Remanso"),
    ("tienda", r"toys_and_games|juguet|\banime|\bmanga|\bc[oó]mic|\bcoleccionable", "Spartak Import"),
)


class DailyError(Exception):
    """A failure whose message is safe to print in a public log."""


@dataclass(frozen=True, slots=True)
class Pick:
    prospect: Prospect
    lead: Lead
    enrichment: LeadEnrichment
    brief: SalesBrief


def lima_today() -> date:
    return (datetime.now(UTC) - timedelta(hours=5)).date()


def district_for(day: date, districts: str) -> str:
    """One district per day, in the configured order."""
    names = [name.strip() for name in districts.split(",") if name.strip()]
    unknown = [name for name in names if resolve_lima_district(name) is None]
    if not names or unknown:
        raise DailyError(f"DAILY_DISTRICTS no es válido: {', '.join(unknown) or 'está vacío'}")
    return names[day.toordinal() % len(names)]


def fresh_prospects(prospects: Iterable[Prospect], worked_ids: set[str], worked_phones: set[str]) -> list[Prospect]:
    """Independent, contactable and not worked yet, neither by id nor by phone; the order is kept."""
    seen = set(worked_phones)
    fresh = []
    for item in prospects:
        phone = normalize_pe_phone(item.phone or "")
        keys = {normalize_name(item.name), phone} - {None, ""}
        if item.is_chain or item.external_id in worked_ids or keys & seen:
            continue
        if not (phone or item.email or is_social_profile(item.website)):
            continue
        seen |= keys
        fresh.append(item)
    return fresh


async def _pick(prospect: Prospect, auditor: WebAuditor, slots: asyncio.Semaphore) -> Pick | None:
    lead = Lead(**prospect.model_dump(include=set(Lead.model_fields)))
    request = SalesBriefRequest(sender_name=settings.daily_sender_name, sender_business="BJK Digital")
    for _ in range(2):  # a site is only called down, slow or weak when a second look agrees
        async with slots:
            enrichment, audit = await enrich_lead(lead, places=None, auditor=auditor)
        lead = lead.model_copy(update={"last_audit": audit})
        situation = detect_situation(lead, enrichment)
        if situation not in ("website_down", "website_weak"):
            break
    if situation not in SITUATIONS or (audit and not audit.reachable and audit.status_code in BLOCKED_STATUS):
        return None
    return Pick(prospect, lead, enrichment, await build_sales_brief(lead, enrichment, request, None))


async def choose(prospects: list[Prospect], auditor: WebAuditor, limit: int = DAILY_COUNT) -> list[Pick]:
    """Take turns between the four situations, so one of them does not fill every day."""
    with_site = [item for item in prospects if item.website and not is_social_profile(item.website)]
    without_site = [item for item in prospects if not item.website][:limit]
    social = [item for item in prospects if is_social_profile(item.website)][:limit]
    slots = asyncio.Semaphore(PARALLEL_AUDITS)
    picks = await asyncio.gather(*(
        _pick(item, auditor, slots) for item in [*without_site, *social, *with_site[:MAX_AUDITS]]
    ))
    groups = [[pick for pick in picks if pick and pick.brief.situation == name] for name in SITUATIONS]
    return [pick for pick in chain.from_iterable(zip_longest(*groups)) if pick][:limit]


def _price(catalog: dict, offer: str) -> str:
    package = next((name for start, name in OFFER_PACKAGES.items() if offer.lower().startswith(start)), None)
    for item in catalog.get("paquetes", []):
        if package and item.get("nombre") == package:
            return f"{item['precio']} ({package})"
    raise DailyError("El catálogo de la web no tiene el precio de una oferta")


def demo_for(lead: Lead, label: str, catalog: dict) -> dict | None:
    """The closest demo that the agency's catalogue has."""
    text = f"{lead.category or ''} {lead.name}".lower()
    names = [demo for kind, words, demo in SPECIFIC_DEMOS if kind == label and re.search(words, text)]
    demos = {item["nombre"]: item for item in catalog.get("portafolio", [])}
    return next((demos[name] for name in [*names, DEMOS.get(label)] if name in demos), None)


def build_message(pick: Pick, catalog: dict, position: int, total: int) -> str:
    """Telegram HTML for one business. Everything that comes from outside is escaped."""
    lead, enrichment, brief = pick.lead, pick.enrichment, pick.brief
    label, _ = business_profile(lead, enrichment)
    demo = demo_for(lead, label, catalog)
    phone = next(iter(enrichment.phones), None)
    # The number on the map first: the one on a site can belong to the platform that hosts it.
    mobile = whatsapp_number(phone or "") or next(iter(enrichment.whatsapp_numbers), None)

    reasons = [brief.situation_label]
    if brief.situation == "no_website":
        reasons = ["No aparece una web en el mapa (por verificar: búscalo en Google antes de escribirle)"]
    elif brief.situation == "website_down":
        reasons = [f"Su web no cargó en dos intentos (ábrela tú antes de escribirle): {lead.website}"]
    elif brief.situation == "website_weak" and lead.last_audit:
        reasons = [f"Su web tiene problemas (ábrela tú y confirma que es suya): {lead.website}", *lead.last_audit.findings[:2]]
    elif lead.website:
        reasons = [f"Solo se le conocen redes o enlaces (web propia por verificar): {lead.website}"]
    if lead.potential_score is not None:
        reasons.append(f"Puntaje {lead.potential_score}/100")

    draft = brief.whatsapp_message + (
        f"\n\nLe dejo una demo para que vea el estilo: {demo['url']}" if demo
        else f"\n\nAquí puede ver mi trabajo: {settings.agency_url}"
    )
    maps = "https://www.google.com/maps/search/?" + urlencode(
        {"api": 1, "query": ", ".join(filter(None, [lead.name, lead.address, lead.district, "Lima"]))},
    )
    lines = [
        f"<b>{position}/{total} · {escape(lead.name)}</b>",
        f"{escape(label.capitalize())} en {escape(lead.district)}",
        f"Dirección: {escape(lead.address or 'no registrada')}",
        f"Teléfono: {escape(phone or (mobile and normalize_pe_phone(mobile)) or 'no registrado')}",
        f'<a href="{escape(maps)}">Ver en Google Maps</a>',
        "",
        "<b>Por qué lo elegí</b>",
        *(f"• {escape(reason)}" for reason in reasons),
        "",
        f"<b>Qué ofrecerle:</b> {escape(brief.recommended_offer)}",
        f"<b>Precio:</b> {escape(_price(catalog, brief.recommended_offer))}",
        f"<b>Demo:</b> {escape(demo['nombre'] + ' ' + demo['url'] if demo else settings.agency_url)}",
        "",
        "<b>Borrador</b>",
        f"<blockquote>{escape(draft)}</blockquote>",
    ]
    if mobile:
        lines.append(f'<a href="https://wa.me/{mobile}?text={quote(draft)}">Abrir WhatsApp con el texto listo</a>')
    return "\n".join(lines)


FOOTER = "Cuando le escribas a uno, toca el botón con lo que pasó: se guarda en tu panel y ya no volverá a salir."
# The website's Worker (bjk-digital, src/worker/respuestas.ts) receives these codes and saves the status.
ANSWERS = (("si", "Aceptó"), ("nr", "No hay respuesta"), ("no", "Rechazó"))


def answer_buttons(external_id: str) -> dict:
    return {"inline_keyboard": [
        [{"text": text, "callback_data": f"{code}:{external_id}"}] for code, text in ANSWERS
    ]}


def build_header(district: str, count: int) -> str:
    if count >= DAILY_COUNT:
        return f"<b>Negocios de hoy en {escape(district)}: {count}</b>\nTú decides a quién escribirle. {FOOTER}"
    return (
        f"<b>Hoy solo encontré {count} negocios buenos en {escape(district)}</b>\n"
        f"Prefiero enviarte menos que rellenar con negocios que no encajan. {FOOTER}"
    )


async def fetch_catalog() -> dict:
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.get(f"{settings.agency_url}/catalogo.json")
        if response.status_code == 200:
            return response.json()
    except (httpx.HTTPError, ValueError):
        pass
    raise DailyError("No se pudo leer /catalogo.json de la web")


async def read_worked(client: SupabaseRest, tenant_id: str) -> tuple[set[str], set[str]]:
    """Ids and phones of the leads the owner moved out of "Nuevo": contacted, won, discarded..."""
    ids: set[str] = set()
    phones: set[str] = set()
    for offset in range(0, sys.maxsize, PAGE):
        rows = await client.rest("GET", "prospects", access_token=None, params={
            "select": "external_id,phone", "tenant_id": f"eq.{tenant_id}", "lead_status": "neq.new",
            "order": "external_id", "limit": str(PAGE), "offset": str(offset),
        }) or []
        ids |= {row["external_id"] for row in rows}
        phones |= {normalize_pe_phone(row["phone"] or "") for row in rows} - {None}
        if len(rows) < PAGE:
            break
    return ids, phones


async def send_telegram(client: httpx.AsyncClient, text: str, buttons: dict | None = None) -> None:
    url = f"https://api.telegram.org/bot{settings.telegram_bot_token.get_secret_value()}/sendMessage"
    body = {
        "chat_id": settings.telegram_chat_id, "text": text, "parse_mode": "HTML",
        "link_preview_options": {"is_disabled": True},
    }
    if buttons:
        body["reply_markup"] = buttons
    status = None
    for _ in range(3):
        try:
            response = await client.post(url, json=body)
        except httpx.HTTPError as exc:  # its text can include the URL, which carries the token
            raise DailyError(f"Telegram no respondió ({type(exc).__name__})") from None
        status = response.status_code
        if status != 429:
            break
        await asyncio.sleep(response.json().get("parameters", {}).get("retry_after", 5))
    if status != 200:
        raise DailyError(f"Telegram respondió HTTP {status}")


def _require_settings() -> None:
    missing = [name.upper() for name in (
        "supabase_url", "supabase_service_role_key", "telegram_bot_token", "telegram_chat_id", "daily_tenant_id",
    ) if not getattr(settings, name)]
    if missing:
        raise DailyError("Faltan claves: " + ", ".join(missing))


def preview_page(messages: list[str]) -> str:
    bubbles = "".join(f"<article>{message}</article>" for message in messages)
    return (
        '<!doctype html><html lang="es"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
        "<title>Prueba en seco</title><style>body{background:#0e1621;color:#f5f5f5;font:15px/1.45 system-ui;"
        "max-width:560px;margin:auto;padding:16px}article{background:#182533;border-radius:12px;padding:12px 14px;"
        "margin:0 0 12px;white-space:pre-wrap;overflow-wrap:anywhere}a{color:#6ab3f3}"
        f"blockquote{{margin:4px 0;padding:4px 10px;border-left:3px solid #6ab3f3}}</style>{bubbles}</html>"
    )


async def run(*, preview: Path | None = None, district: str | None = None) -> int:
    supabase = None
    worked: tuple[set[str], set[str]] = (set(), set())
    if preview is None:
        _require_settings()
        supabase = SupabaseRest(settings.supabase_url, settings.supabase_service_role_key.get_secret_value())
        worked = await read_worked(supabase, settings.daily_tenant_id)
    district = district_for(lima_today(), district or settings.daily_districts)
    catalog = await fetch_catalog()
    found = await run_prospect_pipeline(district, "all", settings.discovery_max_records, get_discovery_provider())
    picks = await choose(fresh_prospects(found.prospects, *worked), get_web_auditor())
    header = build_header(district, len(picks))
    messages = [build_message(pick, catalog, number, len(picks)) for number, pick in enumerate(picks, start=1)]
    if preview is not None:
        preview.write_text(preview_page([header, *messages]), encoding="utf-8")
        return len(picks)
    if picks:  # saved first: every business in Telegram has a row for its buttons to update
        await SupabaseLeadRepository(supabase).save(
            AccessContext(settings.daily_tenant_id), [pick.prospect for pick in picks],
        )
    async with httpx.AsyncClient(timeout=30) as client:
        await send_telegram(client, header)
        for pick, message in zip(picks, messages, strict=True):
            await asyncio.sleep(1.1)  # Telegram asks for at most one message per second in a chat
            await send_telegram(client, message, answer_buttons(pick.prospect.external_id))
    return len(picks)


def main() -> int:
    parser = argparse.ArgumentParser(description="Negocios del día por Telegram")
    parser.add_argument("--dry-run", type=Path, metavar="ARCHIVO", help="escribe una vista previa y no envía nada")
    parser.add_argument("--district", help="usa este distrito en vez del que toca hoy")
    args = parser.parse_args()
    try:
        count = asyncio.run(run(preview=args.dry_run, district=args.district))
    except DailyError as exc:
        print(f"ERROR: {exc}")
        return 1
    except Exception as exc:  # noqa: BLE001 - a traceback could show phones or keys in a public log
        print(f"ERROR: {type(exc).__name__}")
        return 1
    print(f"Listo: {count} negocios " + ("en la vista previa." if args.dry_run else "enviados."))
    return 0


if __name__ == "__main__":
    sys.exit(main())
