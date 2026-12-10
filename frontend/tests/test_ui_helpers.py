from ui_helpers import audit_rows, lead_changes, leads_frame, map_points, prospects_frame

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
