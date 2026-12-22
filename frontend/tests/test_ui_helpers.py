from ui_helpers import audit_rows, category_label, lead_changes, leads_frame, map_points, prospects_frame

LABELS = {"new": "Nuevo", "contacted": "Contactado", "won": "Ganado"}


def prospect(i, score, lat=-12.0, website=None):
    return {
        "external_id": f"osm:node:{i}", "name": f"Negocio {i}", "category": "shop",
        "potential_score": score, "data_confidence_score": 50, "latitude": lat, "longitude": -77.0,
        "website": website, "phone": None, "address": None,
    }


def lead(i, status="new", notes=None):
    return {
        "external_id": f"osm:node:{i}", "name": f"Negocio {i}", "district": "Lince",
        "lead_status": status, "lead_notes": notes, "potential_score": 40,
    }


def test_prospects_sorted_by_potential_and_unselected():
    frame = prospects_frame([prospect(1, 20), prospect(2, 80)])
    assert list(frame["Nombre"]) == ["Negocio 2", "Negocio 1"]
    assert not frame["Guardar"].any()


def test_map_points_skip_missing_coordinates():
    points = map_points([prospect(1, 10), prospect(2, 10, lat=None)])
    assert len(points) == 1


def test_lead_changes_detect_status_and_notes():
    original = leads_frame([lead(1), lead(2, "contacted", "llamar"), lead(3)], LABELS)
    edited = original.copy()
    edited.loc[0, "Estado"] = "Ganado"
    edited.loc[1, "Notas"] = "llamar el lunes"

    assert lead_changes(original, edited, LABELS) == {
        "osm:node:1": {"lead_status": "won"},
        "osm:node:2": {"lead_notes": "llamar el lunes"},
    }


def test_lead_changes_empty_when_untouched():
    original = leads_frame([lead(1)], LABELS)
    assert lead_changes(original, original.copy(), LABELS) == {}


def test_audit_rows_format_values():
    rows = dict(audit_rows({"https": True, "has_contact_form": False, "social_links": [], "response_ms": 120}))
    assert rows["Usa HTTPS"] == "Sí"
    assert rows["Formulario de contacto"] == "No"
    assert rows["Redes sociales"] == "—"
    assert rows["Tiempo de respuesta (ms)"] == "120"
    assert rows["Título"] == "—"


def test_lead_phone_and_contacts_from_enrichment():
    from ui_helpers import contact_rows, lead_phone, whatsapp_link

    enriched = {**lead(1), "phone": None, "enrichment": {
        "phones": ["+51 987 654 321"], "whatsapp_numbers": ["51987654321"], "emails": ["a@b.pe"],
        "website": None, "social_links": {"facebook": "https://facebook.com/x"},
        "place": {"rating": 4.5, "user_rating_count": 20, "google_maps_url": "https://maps.google.com/?cid=1"},
        "sources": ["Google Maps"],
    }}
    assert lead_phone(enriched) == "+51 987 654 321"
    frame = leads_frame([enriched], LABELS)
    assert frame.loc[0, "Teléfono"] == "+51 987 654 321"
    assert frame.loc[0, "Contactos"] == "Sí" and frame.loc[0, "Mensaje"] == "No"
    rows = dict(contact_rows(enriched["enrichment"]))
    assert rows["WhatsApp"] == "+51987654321"
    assert rows["Facebook"] == "https://facebook.com/x"
    assert rows["Google Maps"] == "4.5 ★ (20 reseñas)"
    assert whatsapp_link("51987654321", "Hola, ¿qué tal?") == "https://wa.me/51987654321?text=Hola%2C%20%C2%BFqu%C3%A9%20tal%3F"


def test_prospects_frame_marks_chains():
    chain = {**prospect(1, 20), "is_chain": True}
    frame = prospects_frame([chain, prospect(2, 80)])
    assert list(frame["Tipo"]) == ["Independiente", "Cadena / empresa grande"]


def test_category_is_shown_in_spanish_or_at_least_readable():
    assert category_label("car_repair") == "Taller mecánico"
    assert category_label("candle_store") == "Candle store"
    assert category_label(None) == ""


def test_interesados_show_lima_time_and_only_status_changes_are_sent():
    from ui_helpers import interesados_frame, status_changes

    row = {
        "id": "a", "nombre": "Ana", "negocio": "Bodega", "whatsapp": "51900000001", "distrito": "Comas",
        "servicio": "Landing page", "mensaje": None, "estado": "new", "created_at": "2026-12-22T03:14:00+00:00",
    }
    original = interesados_frame([row, {**row, "id": "b"}], LABELS)
    assert original.loc["a", "Recibido"] == "21/12/2026 22:14"
    assert original.loc["a", "WhatsApp"] == "https://wa.me/51900000001"
    edited = original.copy()
    edited.loc["b", "Estado"] = "Contactado"
    assert status_changes(original, edited, LABELS) == {"b": "contacted"}
    assert status_changes(original, original.copy(), LABELS) == {}
