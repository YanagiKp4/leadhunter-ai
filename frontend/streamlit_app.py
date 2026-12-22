"""LeadHunter AI: interfaz web gratuita (Streamlit) sobre el backend FastAPI.

Ejecuta el backend primero y luego:  streamlit run streamlit_app.py
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

from api_client import ApiError, LeadHunterClient
from ui_helpers import (
    AUDIT_LABELS,
    audit_rows,
    contact_rows,
    interesados_frame,
    lead_changes,
    leads_frame,
    map_points,
    prospects_frame,
    status_changes,
    whatsapp_link,
)

# Table links show only the domain, not the whole address.
WEB_COLUMN = st.column_config.LinkColumn(display_text=r"^(?:https?://)?(?:www\.)?([^/?#]+)")

DEFAULT_API_URL = os.getenv("LEADHUNTER_API_URL", "http://localhost:8000")

st.set_page_config(page_title="LeadHunter AI", page_icon=":material/travel_explore:", layout="wide")


# -- session ------------------------------------------------------------------------
def _state() -> Any:
    ss = st.session_state
    ss.setdefault("api_url", DEFAULT_API_URL)
    ss.setdefault("token", None)
    ss.setdefault("email", None)
    ss.setdefault("tenant_id", None)
    ss.setdefault("search_result", None)
    ss.setdefault("sender_name", "")
    ss.setdefault("sender_business", "")
    return ss


def client() -> LeadHunterClient:
    ss = _state()
    return LeadHunterClient(ss.api_url, access_token=ss.token, tenant_id=ss.tenant_id)


def show_error(exc: ApiError) -> None:
    if exc.status_code == 401 and _state().token:
        st.error(f"{exc} Si tu sesión venció, vuelve a iniciar sesión en la barra lateral.")
    else:
        st.error(str(exc))


def load_meta(api_url: str) -> dict[str, Any]:
    # Not cached: after restarting the backend with another .env the UI must see the new mode.
    return LeadHunterClient(api_url).meta()


# -- sidebar ------------------------------------------------------------------------
def sidebar() -> dict[str, Any] | None:
    ss = _state()
    with st.sidebar:
        st.header("LeadHunter AI")
        st.caption("Negocios de Lima que necesitan ayuda digital.")
        connection = st.container()
        try:
            meta = load_meta(ss.api_url)
        except ApiError as exc:
            _connection_settings(connection, expanded=True)
            st.error(str(exc))
            st.info("Arranca el backend con: `uvicorn app.main:app --reload` (carpeta backend).")
            return None

        if meta["storage"] == "memory":
            st.caption("Modo local: los leads se guardan en memoria mientras el backend esté encendido.")
        else:
            _supabase_account(meta)

        st.subheader("Tus datos para los mensajes")
        ss.sender_name = st.text_input("Tu nombre", value=ss.sender_name)
        ss.sender_business = st.text_input("Tu marca o agencia (opcional)", value=ss.sender_business)

        _connection_settings(connection, expanded=False)
        with connection.expander("Funciones activas", icon=":material/tune:"):
            for name, enabled in (
                ("Mensajes con IA", meta["llm_enabled"]),
                ("Velocidad web (PageSpeed)", meta["pagespeed_enabled"]),
                ("Google Places", meta.get("google_places_enabled")),
            ):
                st.caption(f"{name}: {'activado' if enabled else 'desactivado'}")
    return meta


def _connection_settings(container: Any, *, expanded: bool) -> None:
    ss = _state()

    def apply() -> None:
        ss.api_url = ss.api_url_input.strip()

    with container.expander("Conexión", icon=":material/lan:", expanded=expanded):
        st.text_input("URL del backend", value=ss.api_url, key="api_url_input", on_change=apply)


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
        independent_only = st.checkbox(
            "Solo negocios independientes",
            value=True,
            help="Oculta cadenas, franquicias, bancos, grifos y supermercados.",
        )
        submitted = st.form_submit_button("Buscar negocios", type="primary", icon=":material/search:")

    if submitted:
        with st.spinner("Buscando negocios (la primera vez por distrito puede tardar un minuto)…"):
            try:
                ss.search_result = client().search(district, category, int(limit), independent_only)
            except ApiError as exc:
                show_error(exc)
                return

    result = ss.search_result
    if not result:
        st.caption("Elige un distrito y un rubro para empezar.")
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
            "Confianza": st.column_config.NumberColumn(format="%d"),
            "Web": WEB_COLUMN,
            "Tipo": st.column_config.TextColumn() if any(p.get("is_chain") for p in prospects) else None,
            "external_id": None,
        },
        key="search_editor",
    )
    selected_ids = set(edited.loc[edited["Guardar"], "external_id"])

    to_save: list[dict[str, Any]] = []
    with st.container(horizontal=True):
        if st.button(
            f"Guardar seleccionados ({len(selected_ids)})", type="primary", icon=":material/bookmark_add:",
            disabled=not selected_ids,
        ):
            to_save = [p for p in prospects if p["external_id"] in selected_ids]
        if st.button(f"Guardar todos ({len(prospects)})"):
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

    col_detail, col_map = st.columns(2, gap="medium")
    points = map_points(prospects)
    if not points.empty:
        with col_map:
            st.subheader("Mapa")
            st.map(points, latitude="lat", longitude="lon", size=25, color="#c99a2ecc", height=460)

    with col_detail:
        st.subheader("Detalle del negocio")
        names = {p["external_id"]: p["name"] for p in prospects}
        chosen = st.selectbox("Negocio", list(names), format_func=names.get, key="detail_choice")
        prospect = next(p for p in prospects if p["external_id"] == chosen)
        st.write(prospect["opportunity_summary"])
        if prospect.get("score_reasons"):
            st.markdown(f"**¿Por qué {prospect['potential_score']} de potencial?**")
            st.markdown("\n".join(f"- {reason}" for reason in prospect["score_reasons"]))
        if prospect.get("chain_reason"):
            st.warning(prospect["chain_reason"])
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


# Most rows the backend returns at once.
MAX_ROWS = 200


def status_summary(values: list[str], statuses: dict[str, str]) -> None:
    counts = pd.Series(values).value_counts()
    for col, (value, label) in zip(st.columns(len(statuses)), statuses.items(), strict=True):
        col.metric(label, int(counts.get(value, 0)))
    if len(values) == MAX_ROWS:
        st.caption(f"Se muestran los {MAX_ROWS} más recientes. Usa los filtros para ver otros.")


# -- leads tab ----------------------------------------------------------------------
def leads_tab(meta: dict[str, Any]) -> None:
    if not can_use_leads(meta):
        st.info("Inicia sesión y elige una empresa en la barra lateral para ver tus leads.", icon=":material/lock:")
        return

    statuses = {s["value"]: s["label"] for s in meta["lead_statuses"]}
    col1, col2 = st.columns(2)
    status = col1.selectbox("Estado", [None, *statuses], format_func=lambda v: "Todos" if v is None else statuses[v])
    district = col2.selectbox("Distrito", [None, *meta["districts"]], format_func=lambda v: v or "Todos")

    try:
        data = client().list_leads(status=status, district=district, limit=MAX_ROWS)
    except ApiError as exc:
        show_error(exc)
        return

    leads: list[dict[str, Any]] = data["leads"]
    if not leads:
        st.caption("No hay leads con esos filtros. Guarda algunos desde «Buscar».")
        return

    status_summary([lead["lead_status"] for lead in leads], statuses)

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
            "Web": WEB_COLUMN,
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

    lead_detail(meta, leads)


def lead_detail(meta: dict[str, Any], leads: list[dict[str, Any]]) -> None:
    """Ficha de un lead: contactos públicos, auditoría web y análisis de venta con mensaje."""
    ss = _state()
    st.subheader("Ficha del lead")
    by_id = {lead["external_id"]: lead for lead in leads}
    chosen = st.selectbox(
        "Lead", list(by_id), format_func=lambda i: f"{by_id[i]['name']} · {by_id[i]['district']}", key="lead_detail",
    )
    lead = by_id[chosen]
    api = client()

    col_contacts, col_audit, col_brief = st.columns(3)
    if col_contacts.button("Buscar contactos", icon=":material/contact_phone:", width="stretch", help="Google Maps (si hay clave) y su web"):
        with st.spinner("Buscando datos públicos del negocio…"):
            try:
                lead = api.enrich_lead(chosen)
            except ApiError as exc:
                show_error(exc)
    website = lead.get("website") or (lead.get("enrichment") or {}).get("website")
    if col_audit.button("Auditar web", icon=":material/fact_check:", width="stretch", disabled=not website):
        with st.spinner("Revisando el sitio…"):
            try:
                lead = api.audit_lead(chosen)
            except ApiError as exc:
                show_error(exc)
    brief_help = "Con IA" if meta["llm_enabled"] else "Sin IA se usa una plantilla"
    if col_brief.button(
        "Analizar y crear mensaje", icon=":material/edit_note:", width="stretch", type="primary", help=brief_help,
    ):
        with st.spinner("Analizando el negocio y redactando el mensaje…"):
            try:
                lead = api.sales_brief(chosen, ss.sender_name.strip(), ss.sender_business.strip())
            except ApiError as exc:
                show_error(exc)

    enrichment = lead.get("enrichment")
    if enrichment:
        with st.expander("Contactos públicos", icon=":material/contact_phone:", expanded=True):
            st.table(pd.DataFrame(contact_rows(enrichment), columns=["Dato", "Valor"]))
            for note in enrichment.get("notes") or []:
                st.caption(note)
            place = enrichment.get("place") or {}
            for review in place.get("reviews") or []:
                st.caption(f"«{review['text']}» ({review.get('rating') or '?'}★, {review.get('when') or ''})")
    else:
        st.caption("Pulsa «Buscar contactos» para traer teléfono, WhatsApp, correo y redes públicas.")

    if lead.get("last_audit"):
        with st.expander("Última auditoría web", icon=":material/fact_check:"):
            show_audit(lead["last_audit"])

    brief = lead.get("sales_brief")
    if not brief:
        st.caption("Pulsa «Analizar y crear mensaje» para saber de qué trata el negocio y cómo abordarlo.")
        return
    origin = "IA" if brief["generated_by"] == "ia" else "plantilla"
    st.markdown(f"#### De qué trata el negocio  \n{brief['business_summary']}")
    col1, col2 = st.columns(2)
    col1.markdown(f"**Situación digital:** {brief['situation_label']}")
    col2.markdown(f"**Qué ofrecerle:** {brief['recommended_offer']}")
    st.markdown("\n".join(f"- {point}" for point in brief.get("talking_points") or []))
    whatsapp_text = st.text_area("Mensaje de WhatsApp (edítalo antes de enviar)", value=brief["whatsapp_message"],
                                 height=150, key=f"wa_{chosen}_{brief['created_at']}")
    numbers = (enrichment or {}).get("whatsapp_numbers") or []
    for number in numbers[:2]:
        st.link_button(f"Abrir WhatsApp con +{number}", whatsapp_link(number, whatsapp_text))
    if not numbers:
        st.caption("No se encontró un WhatsApp del negocio: copia el mensaje y úsalo por sus redes o por llamada.")
    with st.expander("Correo y guion de llamada"):
        st.text_input("Asunto", value=brief["email_subject"], key=f"subj_{chosen}_{brief['created_at']}")
        st.text_area("Correo", value=brief["email_body"], height=220, key=f"mail_{chosen}_{brief['created_at']}")
        st.text_area("Para empezar una llamada", value=brief["call_opener"], height=100, key=f"call_{chosen}_{brief['created_at']}")
    st.caption(f"Generado con {origin}. {brief['notice']}")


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
    st.markdown("\n".join(f"- {finding}" for finding in audit.get("findings", [])))
    if audit.get("recommended_services"):
        st.write("**Servicios a ofrecer:** " + ", ".join(audit["recommended_services"]))
    st.caption(f"{AUDIT_LABELS['checked_at']}: {audit.get('checked_at', '')}")


# -- interesados tab ------------------------------------------------------------------
def interesados_tab(meta: dict[str, Any]) -> None:
    st.caption("Personas que llenaron el formulario de tu web. Los negocios que encontró Brain están en «Mis leads».")
    if meta["storage"] == "memory":
        st.info("Los interesados se guardan en Supabase; configúralo en el backend para verlos.")
        return
    if not can_use_leads(meta):
        st.info("Inicia sesión y elige una empresa en la barra lateral para verlos.", icon=":material/lock:")
        return

    statuses = {s["value"]: s["label"] for s in meta["lead_statuses"]}
    status = st.selectbox(
        "Estado", [None, *statuses], format_func=lambda v: "Todos" if v is None else statuses[v],
        key="interesados_status",
    )
    try:
        rows = client().list_interesados(status)
    except ApiError as exc:
        show_error(exc)
        return
    if not rows:
        st.caption("No hay interesados con ese estado." if status else "Todavía nadie llenó el formulario de tu web.")
        return

    status_summary([row["estado"] for row in rows], statuses)
    original = interesados_frame(rows, statuses)
    edited = st.data_editor(
        original,
        hide_index=True,
        width="stretch",
        disabled=[c for c in original.columns if c != "Estado"],
        column_config={
            "Estado": st.column_config.SelectboxColumn(options=list(statuses.values()), required=True),
            "WhatsApp": st.column_config.LinkColumn(display_text=r"wa\.me/51(\d+)", help="Abre el chat; escribes tú."),
        },
        key="interesados_editor",
    )
    changes = status_changes(original, edited, statuses)
    if st.button(
        f"Guardar cambios ({len(changes)})", type="primary", disabled=not changes, key="interesados_save",
    ):
        errors = 0
        for interesado_id, estado in changes.items():
            try:
                client().update_interesado(interesado_id, estado)
            except ApiError as exc:
                errors += 1
                show_error(exc)
        if not errors:
            st.rerun()

    messages = [row for row in rows if row.get("mensaje")]
    if messages:
        st.subheader("Mensajes")
        for row in messages:
            with st.expander(f"{row['nombre']}, {row['negocio']}"):
                st.text(row["mensaje"])


# -- main ---------------------------------------------------------------------------
def main() -> None:
    st.html(Path(__file__).with_name("style.css"))
    meta = sidebar()
    if meta is None:
        st.stop()
    search, leads, interesados, audit = st.tabs([
        ":material/search: Buscar", ":material/bookmarks: Mis leads", ":material/inbox: Interesados",
        ":material/fact_check: Auditar web",
    ])
    with search:
        search_tab(meta)
    with leads:
        leads_tab(meta)
    with interesados:
        interesados_tab(meta)
    with audit:
        audit_tab()


main()
