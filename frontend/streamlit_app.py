"""LeadHunter AI: interfaz web gratuita (Streamlit) sobre el backend FastAPI.

Ejecuta el backend primero y luego:  streamlit run streamlit_app.py
"""

from __future__ import annotations

import os
from typing import Any

import pandas as pd
import streamlit as st

from api_client import ApiError, LeadHunterClient
from ui_helpers import (
    AUDIT_LABELS,
    audit_rows,
    lead_changes,
    leads_frame,
    map_points,
    prospects_frame,
)

DEFAULT_API_URL = os.getenv("LEADHUNTER_API_URL", "http://localhost:8000")

st.set_page_config(page_title="LeadHunter AI", page_icon="🎯", layout="wide")


# -- session ------------------------------------------------------------------------
def _state() -> Any:
    ss = st.session_state
    ss.setdefault("api_url", DEFAULT_API_URL)
    ss.setdefault("token", None)
    ss.setdefault("email", None)
    ss.setdefault("tenant_id", None)
    ss.setdefault("search_result", None)
    return ss


def client() -> LeadHunterClient:
    ss = _state()
    return LeadHunterClient(ss.api_url, access_token=ss.token, tenant_id=ss.tenant_id)


def show_error(exc: ApiError) -> None:
    if exc.status_code in (401, 403) and _state().token:
        st.error(f"{exc} Si tu sesión venció, vuelve a iniciar sesión en la barra lateral.")
    else:
        st.error(str(exc))


@st.cache_data(ttl=300, show_spinner=False)
def load_meta(api_url: str) -> dict[str, Any]:
    return LeadHunterClient(api_url).meta()


# -- sidebar ------------------------------------------------------------------------
def sidebar() -> dict[str, Any] | None:
    ss = _state()
    with st.sidebar:
        st.title("🎯 LeadHunter AI")
        st.caption("Prospección B2B en Lima con datos abiertos de OpenStreetMap.")
        api_url = st.text_input("URL del backend", value=ss.api_url)
        if api_url != ss.api_url:
            ss.api_url = api_url
            load_meta.clear()

        try:
            meta = load_meta(ss.api_url)
        except ApiError as exc:
            st.error(str(exc))
            st.info("Arranca el backend con: `uvicorn app.main:app --reload` (carpeta backend).")
            return None

        if meta["storage"] == "memory":
            st.success("Modo local: los leads se guardan en memoria mientras el backend esté encendido.")
        else:
            _supabase_account(meta)

        st.divider()
        st.caption(
            "IA: " + ("activada" if meta["llm_enabled"] else "desactivada (LLM_PROVIDER=none)")
            + " · PageSpeed: " + ("sí" if meta["pagespeed_enabled"] else "no")
        )
    return meta


def _supabase_account(meta: dict[str, Any]) -> None:
    ss = _state()
    st.subheader("Cuenta")
    if not ss.token:
        with st.form("login_form"):
            email = st.text_input("Correo")
            password = st.text_input("Contraseña", type="password")
            if st.form_submit_button("Iniciar sesión", width="stretch"):
                try:
                    ss.token = LeadHunterClient(ss.api_url).login(email, password)
                    ss.email = email
                    ss.tenant_id = None
                    st.rerun()
                except ApiError as exc:
                    st.error(str(exc))
        st.caption("Crea tu usuario en Supabase → Authentication → Users.")
        return

    st.write(f"Conectado como **{ss.email}**")
    try:
        tenants = client().tenants()
    except ApiError as exc:
        show_error(exc)
        tenants = []

    if tenants:
        names = {t["id"]: f"{t['name']} ({t['slug']})" for t in tenants}
        ids = list(names)
        current = ids.index(ss.tenant_id) if ss.tenant_id in ids else 0
        ss.tenant_id = st.selectbox("Empresa", ids, index=current, format_func=names.get)
    else:
        st.info("Aún no tienes una empresa. Crea una para guardar leads.")

    with st.expander("Crear empresa"), st.form("new_tenant", clear_on_submit=True):
        name = st.text_input("Nombre")
        slug = st.text_input("Identificador (minúsculas y guiones)", placeholder="mi-agencia")
        if st.form_submit_button("Crear"):
            try:
                created = client().create_tenant(name, slug)
                ss.tenant_id = created["id"]
                st.rerun()
            except ApiError as exc:
                show_error(exc)

    if st.button("Cerrar sesión", width="stretch"):
        ss.token = ss.email = ss.tenant_id = None
        st.rerun()


def can_use_leads(meta: dict[str, Any]) -> bool:
    ss = _state()
    if meta["storage"] == "memory":
        return True
    return bool(ss.token and ss.tenant_id)


# -- search tab ---------------------------------------------------------------------
def search_tab(meta: dict[str, Any]) -> None:
    ss = _state()
    categories = {c["value"]: c["label"] for c in meta["categories"]}
    with st.form("search_form"):
        col1, col2, col3 = st.columns([2, 2, 1])
        district = col1.selectbox("Distrito", meta["districts"], index=meta["districts"].index("Los Olivos"))
        category = col2.selectbox("Rubro", list(categories), format_func=categories.get)
        limit = col3.number_input("Máximo", min_value=1, max_value=100, value=30, step=5)
        submitted = st.form_submit_button("Buscar negocios", type="primary")

    if submitted:
        with st.spinner("Consultando OpenStreetMap (puede tardar unos segundos)…"):
            try:
                ss.search_result = client().search(district, category, int(limit))
            except ApiError as exc:
                show_error(exc)
                return

    result = ss.search_result
    if not result:
        st.info("Elige un distrito y un rubro para empezar.")
        return

    prospects: list[dict[str, Any]] = result["prospects"]
    st.subheader(f"{result['total_found']} negocios en {result['district']}")
    st.caption(f"Fuente: {result['source']}. {result['notice']}")
    if not prospects:
        return

    frame = prospects_frame(prospects)
    edited = st.data_editor(
        frame,
        hide_index=True,
        width="stretch",
        disabled=[c for c in frame.columns if c != "Guardar"],
        column_config={
            "Guardar": st.column_config.CheckboxColumn(default=False),
            "Potencial": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%d"),
            "Confianza": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%d"),
            "Web": st.column_config.LinkColumn(),
            "external_id": None,
        },
        key="search_editor",
    )
    selected_ids = set(edited.loc[edited["Guardar"], "external_id"])

    col_save, col_all = st.columns(2)
    to_save: list[dict[str, Any]] = []
    if col_save.button(f"Guardar seleccionados ({len(selected_ids)})", disabled=not selected_ids):
        to_save = [p for p in prospects if p["external_id"] in selected_ids]
    if col_all.button(f"Guardar todos ({len(prospects)})"):
        to_save = prospects
    if to_save:
        if not can_use_leads(meta):
            st.warning("Inicia sesión y elige una empresa para guardar leads.")
        else:
            try:
                saved = client().save_leads(to_save)
                st.success(f"Se guardaron {saved['saved']} leads ({saved['storage']}). Revísalos en «Mis leads».")
            except ApiError as exc:
                show_error(exc)

    points = map_points(prospects)
    if not points.empty:
        st.map(points, latitude="lat", longitude="lon", size=20)

    with st.expander("Detalle y mensaje de contacto"):
        names = {p["external_id"]: p["name"] for p in prospects}
        chosen = st.selectbox("Negocio", list(names), format_func=names.get, key="detail_choice")
        prospect = next(p for p in prospects if p["external_id"] == chosen)
        st.write(prospect["opportunity_summary"])
        if prospect.get("score_reasons"):
            st.markdown(f"**¿Por qué {prospect['potential_score']} de potencial?**")
            for reason in prospect["score_reasons"]:
                st.write(f"• {reason}")
        if prospect.get("missing_data"):
            st.caption("Datos que faltan: " + ", ".join(prospect["missing_data"]))
        if prospect["recommended_services"]:
            st.write("Servicios sugeridos: " + ", ".join(prospect["recommended_services"]))
        outreach_form(meta, prospect)


def outreach_form(meta: dict[str, Any], prospect: dict[str, Any]) -> None:
    if not meta["llm_enabled"]:
        st.caption("Activa la IA gratuita (LLM_PROVIDER=groq u ollama) para generar borradores de mensaje.")
        return
    with st.form(f"draft_{prospect['external_id']}"):
        col1, col2, col3 = st.columns(3)
        sender = col1.text_input("Tu nombre")
        business = col2.text_input("Tu empresa (opcional)")
        channel = col3.selectbox("Canal", ["whatsapp", "email"])
        if st.form_submit_button("Generar borrador con IA"):
            if len(sender.strip()) < 2:
                st.warning("Escribe tu nombre.")
                return
            with st.spinner("Generando…"):
                try:
                    draft = client().outreach_draft(prospect, sender.strip(), business.strip(), channel)
                except ApiError as exc:
                    show_error(exc)
                    return
            if draft.get("subject"):
                st.text_input("Asunto", value=draft["subject"])
            st.text_area("Mensaje", value=draft["body"], height=200)
            st.caption(draft["notice"])


# -- leads tab ----------------------------------------------------------------------
def leads_tab(meta: dict[str, Any]) -> None:
    if not can_use_leads(meta):
        st.info("Inicia sesión y elige una empresa en la barra lateral para ver tus leads.")
        return

    statuses = {s["value"]: s["label"] for s in meta["lead_statuses"]}
    col1, col2 = st.columns(2)
    status = col1.selectbox("Estado", [None, *statuses], format_func=lambda v: "Todos" if v is None else statuses[v])
    district = col2.selectbox("Distrito", [None, *meta["districts"]], format_func=lambda v: v or "Todos")

    try:
        data = client().list_leads(status=status, district=district, limit=200)
    except ApiError as exc:
        show_error(exc)
        return

    leads: list[dict[str, Any]] = data["leads"]
    if not leads:
        st.info("No hay leads con esos filtros. Guarda algunos desde «Buscar».")
        return

    counts = pd.Series([lead["lead_status"] for lead in leads]).value_counts()
    cols = st.columns(len(statuses))
    for col, (value, label) in zip(cols, statuses.items(), strict=True):
        col.metric(label, int(counts.get(value, 0)))

    original = leads_frame(leads, statuses)
    edited = st.data_editor(
        original,
        hide_index=True,
        width="stretch",
        disabled=[c for c in original.columns if c not in ("Estado", "Notas")],
        column_config={
            "Estado": st.column_config.SelectboxColumn(options=list(statuses.values()), required=True),
            "Notas": st.column_config.TextColumn(max_chars=2000),
            "Potencial": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%d"),
            "Web": st.column_config.LinkColumn(),
            "external_id": None,
        },
        key="leads_editor",
    )
    changes = lead_changes(original, edited, statuses)
    if st.button(f"Guardar cambios ({len(changes)})", type="primary", disabled=not changes):
        api = client()
        errors = 0
        for external_id, update in changes.items():
            try:
                api.update_lead(external_id, **update)
            except ApiError as exc:
                errors += 1
                show_error(exc)
        if not errors:
            st.success("Cambios guardados.")
            st.rerun()

    with_web = {lead["external_id"]: lead for lead in leads if lead.get("website")}
    with st.expander("Auditar la web de un lead"):
        if not with_web:
            st.caption("Ninguno de estos leads tiene sitio web registrado.")
            return
        chosen = st.selectbox(
            "Lead", list(with_web), format_func=lambda i: f"{with_web[i]['name']} · {with_web[i]['website']}",
        )
        if st.button("Auditar y guardar resultado"):
            with st.spinner("Revisando el sitio…"):
                try:
                    lead = client().audit_lead(chosen)
                except ApiError as exc:
                    show_error(exc)
                    return
            show_audit(lead["last_audit"])
        elif with_web[chosen].get("last_audit"):
            st.caption("Última auditoría guardada:")
            show_audit(with_web[chosen]["last_audit"])


# -- audit tab ----------------------------------------------------------------------
def audit_tab() -> None:
    with st.form("audit_form"):
        website = st.text_input("Sitio web", placeholder="https://ejemplo.pe")
        submitted = st.form_submit_button("Auditar", type="primary")
    if submitted and website.strip():
        with st.spinner("Revisando el sitio…"):
            try:
                show_audit(client().audit_website(website.strip()))
            except ApiError as exc:
                show_error(exc)


def show_audit(audit: dict[str, Any] | None) -> None:
    if not audit:
        return
    st.table(pd.DataFrame(audit_rows(audit), columns=["Revisión", "Resultado"]))
    for finding in audit.get("findings", []):
        st.write(f"• {finding}")
    if audit.get("recommended_services"):
        st.write("**Servicios a ofrecer:** " + ", ".join(audit["recommended_services"]))
    st.caption(f"{AUDIT_LABELS['checked_at']}: {audit.get('checked_at', '')}")


# -- main ---------------------------------------------------------------------------
def main() -> None:
    meta = sidebar()
    if meta is None:
        st.stop()
    search, leads, audit = st.tabs(["🔎 Buscar", "📋 Mis leads", "🌐 Auditar web"])
    with search:
        search_tab(meta)
    with leads:
        leads_tab(meta)
    with audit:
        audit_tab()


main()
