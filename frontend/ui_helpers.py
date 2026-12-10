"""Pure helpers that turn API payloads into tables for the Streamlit UI (tested without Streamlit)."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

import pandas as pd

AUDIT_LABELS: dict[str, str] = {
    "final_url": "URL final",
    "reachable": "Responde",
    "status_code": "Código HTTP",
    "https": "Usa HTTPS",
    "response_ms": "Tiempo de respuesta (ms)",
    "mobile_friendly": "Adaptada a móvil",
    "title": "Título",
    "has_meta_description": "Tiene meta descripción",
    "has_whatsapp_link": "Enlace a WhatsApp",
    "has_contact_form": "Formulario de contacto",
    "platform": "Plataforma",
    "pagespeed_mobile_score": "PageSpeed móvil",
    "social_links": "Redes sociales",
    "checked_at": "Revisado",
}

PROSPECT_COLUMNS = [
    "Guardar", "Nombre", "Rubro", "Tipo", "Potencial", "Confianza", "Teléfono", "Web", "Dirección", "external_id",
]
LEAD_COLUMNS = [
    "Nombre", "Distrito", "Estado", "Notas", "Potencial", "Teléfono", "Web", "Contactos", "Mensaje", "external_id",
]


def prospects_frame(prospects: list[dict[str, Any]]) -> pd.DataFrame:
    rows = [
        {
            "Guardar": False,
            "Nombre": p["name"],
            "Rubro": p.get("category") or "",
            "Tipo": "Cadena / empresa grande" if p.get("is_chain") else "Independiente",
            "Potencial": p.get("potential_score"),
            "Confianza": p.get("data_confidence_score"),
            "Teléfono": p.get("phone") or "",
            "Web": p.get("website") or None,
            "Dirección": p.get("address") or "",
            "external_id": p["external_id"],
        }
        for p in prospects
    ]
    frame = pd.DataFrame(rows, columns=PROSPECT_COLUMNS)
    return frame.sort_values("Potencial", ascending=False, kind="stable").reset_index(drop=True)


def map_points(prospects: list[dict[str, Any]]) -> pd.DataFrame:
    rows = [
        {"lat": p["latitude"], "lon": p["longitude"], "name": p["name"]}
        for p in prospects
        if p.get("latitude") is not None and p.get("longitude") is not None
    ]
    return pd.DataFrame(rows, columns=["lat", "lon", "name"])


def leads_frame(leads: list[dict[str, Any]], status_labels: dict[str, str]) -> pd.DataFrame:
    rows = [
        {
            "Nombre": lead["name"],
            "Distrito": lead["district"],
            "Estado": status_labels.get(lead["lead_status"], lead["lead_status"]),
            "Notas": lead.get("lead_notes") or "",
            "Potencial": lead.get("potential_score"),
            "Teléfono": lead_phone(lead),
            "Web": lead.get("website") or (lead.get("enrichment") or {}).get("website") or None,
            "Contactos": "Sí" if lead.get("enrichment") else "No",
            "Mensaje": "Sí" if lead.get("sales_brief") else "No",
            "external_id": lead["external_id"],
        }
        for lead in leads
    ]
    return pd.DataFrame(rows, columns=LEAD_COLUMNS)


def lead_changes(
    original: pd.DataFrame, edited: pd.DataFrame, status_labels: dict[str, str],
) -> dict[str, dict[str, str]]:
    """Return {external_id: {lead_status?, lead_notes?}} for rows whose status or notes changed."""
    value_by_label = {label: value for value, label in status_labels.items()}
    before = original.set_index("external_id")
    changes: dict[str, dict[str, str]] = {}
    for _, row in edited.iterrows():
        external_id = row["external_id"]
        if external_id not in before.index:
            continue
        old = before.loc[external_id]
        update: dict[str, str] = {}
        if row["Estado"] != old["Estado"] and row["Estado"] in value_by_label:
            update["lead_status"] = value_by_label[row["Estado"]]
        new_notes = "" if pd.isna(row["Notas"]) else str(row["Notas"])
        if new_notes != old["Notas"]:
            update["lead_notes"] = new_notes
        if update:
            changes[external_id] = update
    return changes


def _fmt(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "Sí" if value else "No"
    if isinstance(value, list):
        return ", ".join(str(v) for v in value) if value else "—"
    return str(value)


def audit_rows(audit: dict[str, Any]) -> list[tuple[str, str]]:
    keys = [k for k in AUDIT_LABELS if k != "checked_at"]
    return [(AUDIT_LABELS[k], _fmt(audit.get(k))) for k in keys]


def lead_phone(lead: dict[str, Any]) -> str:
    """The lead's own phone, or the first one found when enriching it."""
    phones = (lead.get("enrichment") or {}).get("phones") or []
    return lead.get("phone") or (phones[0] if phones else "")


def whatsapp_link(number: str, text: str = "") -> str:
    """wa.me link that opens WhatsApp with the text ready; the user still presses send."""
    link = f"https://wa.me/{''.join(ch for ch in number if ch.isdigit())}"
    return f"{link}?text={quote(text)}" if text else link


SOCIAL_LABELS = {
    "facebook": "Facebook", "instagram": "Instagram", "tiktok": "TikTok",
    "youtube": "YouTube", "linkedin": "LinkedIn", "linktr": "Linktree",
}


def contact_rows(enrichment: dict[str, Any]) -> list[tuple[str, str]]:
    place = enrichment.get("place") or {}
    rows = [
        ("Teléfonos", ", ".join(enrichment.get("phones") or []) or "—"),
        ("WhatsApp", ", ".join("+" + n for n in enrichment.get("whatsapp_numbers") or []) or "—"),
        ("Correos", ", ".join(enrichment.get("emails") or []) or "—"),
        ("Web", enrichment.get("website") or "—"),
    ]
    for key, url in (enrichment.get("social_links") or {}).items():
        rows.append((SOCIAL_LABELS.get(key, key.title()), url))
    if place:
        if place.get("rating") is not None:
            rows.append(("Google Maps", f"{place['rating']} ★ ({place.get('user_rating_count') or 0} reseñas)"))
        if place.get("google_maps_url"):
            rows.append(("Ficha en Maps", place["google_maps_url"]))
        if place.get("opening_hours"):
            rows.append(("Horario", "; ".join(place["opening_hours"])))
    rows.append(("Fuentes", ", ".join(enrichment.get("sources") or []) or "—"))
    return rows
