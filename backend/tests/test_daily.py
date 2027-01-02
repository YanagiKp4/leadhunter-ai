import asyncio
import json
import re
from datetime import date, timedelta
from html import unescape
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from pydantic import SecretStr

from app import daily
from app.integrations.supabase_rest import SupabaseRest
from app.schemas.lead import Lead
from app.schemas.prospect import Prospect, SearchResponse
from app.services.sales_brief import business_profile
from app.services.web_audit import WebAuditor

CATALOG = {
    "paquetes": [
        {"nombre": "Landing page", "precio": "S/350 – 450"},
        {"nombre": "Catálogo + WhatsApp", "precio": "S/500 – 800"},
        {"nombre": "Web empresarial", "precio": "S/600 – 850"},
    ],
    "portafolio": [
        {"nombre": "Bruma Café", "url": "https://bruma.test"},
        {"nombre": "Lirio Salón", "url": "https://lirio.test"},
        {"nombre": "Trama", "url": "https://trama.test"},
    ],
}
GOOD = (
    '<title>Ok</title><meta name="viewport" content="x"><meta name="description" content="x">'
    '<a href="https://wa.me/51900000000">WhatsApp</a>'
)


def prospect(number: int, **changes) -> Prospect:
    return Prospect(**{
        "external_id": f"overture:{number}", "name": f"Negocio {number}", "category": "restaurant",
        "district": "Comas", "address": "Av. Uno 1", "phone": f"+51 900 000 {number:03}",
        "potential_score": 80, "data_confidence_score": 80, "opportunity_summary": "x", **changes,
    })


def auditor() -> WebAuditor:
    def handler(request):
        host = request.url.host
        if host == "caida.pe":
            raise httpx.ConnectError("down")
        if host == "corto.pe":
            return httpx.Response(302, headers={"location": "https://api.whatsapp.com/send?phone=51900000000"})
        if host == "bloquea.pe":
            return httpx.Response(403)
        return httpx.Response(200, html=GOOD if host == "buena.pe" else "<html></html>")

    async def resolver(host):
        if host == "vencida.pe":
            raise OSError("no such host")
        return ["93.184.216.34"]

    return WebAuditor(transport=httpx.MockTransport(handler), resolver=resolver)


def pick_one(**changes) -> daily.Pick:
    return asyncio.run(daily.choose([prospect(1, **changes)], auditor()))[0]


def test_districts_take_turns_and_a_wrong_name_is_reported():
    names = "Comas, Los Olivos,Independencia,San Martín de Porres"
    start = date(2026, 12, 21)
    week = [daily.district_for(start + timedelta(days=day), names) for day in range(5)]
    assert len(set(week[:4])) == 4 and week[4] == week[0]
    for wrong in ("Comas,Narnia", " , "):
        with pytest.raises(daily.DailyError):
            daily.district_for(start, wrong)


def test_the_limits_of_the_default_districts_travel_with_the_code():
    limits = json.loads((Path(__file__).parents[1] / "data" / "district_limits.json").read_text(encoding="utf-8"))
    default = type(daily.settings).model_fields["daily_districts"].default
    assert all(limits[name]["polygon"] for name in default.split(","))


def test_nothing_is_repeated_by_id_phone_or_name():
    items = [
        prospect(1),                                    # already worked
        prospect(2, phone="51900000099"),               # same phone as one already worked
        prospect(3), prospect(4, phone="900 000 003"),  # same phone as the previous one
        prospect(5, name="NEGOCIO 3"),                  # same name
        prospect(6, is_chain=True), prospect(7, phone=None),  # a chain; nobody to talk to
        prospect(8),
    ]
    fresh = daily.fresh_prospects(items, {"overture:1"}, {"+51 900 000 099"})
    assert [item.external_id for item in fresh] == ["overture:3", "overture:8"]


def test_the_four_situations_take_turns_and_good_sites_are_left_out():
    items = [prospect(number) for number in range(1, 20)] + [
        prospect(30, website="https://facebook.com/x"), prospect(31, website="https://caida.pe"),
        prospect(32, website="https://mala.pe"), prospect(33, website="https://buena.pe"),
        prospect(34, website="https://bloquea.pe"), prospect(35, website="https://vencida.pe"),
        prospect(36, website="https://corto.pe"),
    ]
    picks = asyncio.run(daily.choose(items, auditor(), limit=10))
    situations = {pick.lead.external_id: pick.brief.situation for pick in picks}
    assert [pick.brief.situation for pick in picks[:4]] == list(daily.SITUATIONS)
    assert len(picks) == 10
    assert len(asyncio.run(daily.choose(items, auditor()))) == 3
    assert situations["overture:35"] == "website_down" and situations["overture:36"] == "only_social"
    assert not {"overture:33", "overture:34"} & set(situations)


@pytest.mark.parametrize(("name", "category", "expected"), [
    ("Old Barbers", "beauty", "Contrapelo"), ("Dubass Barbershop", "wellness_service", "Contrapelo"),
    ("Salón Bárbara", "beauty", "Lirio Salón"), ("Sonrisas", "dentist", "Cúspide"),
    ("Clínica Dental Uno", "health_care", "Cúspide"), ("Botica Uno", "pharmacy", None),
    ("Terapia física y psicomotricidad", "hospital", None),
    ("Vive Feliz", "behavioral_or_mental_health_clinic", "Remanso"), ("Bodega Ana", "convenience", "Trama"),
    ("Crecer Jugando", "toys_and_games_store", "Spartak Import"), ("Taller Uno", "car_repair", None),
])
def test_each_business_gets_the_closest_demo(name, category, expected):
    lead = Lead(external_id="x", name=name, district="Comas", category=category)
    label, _ = business_profile(lead, None)
    every = {"portafolio": [{"nombre": demo} for demo in {*daily.DEMOS.values(), *(d[2] for d in daily.SPECIFIC_DEMOS)}]}
    assert (daily.demo_for(lead, label, every) or {}).get("nombre") == expected
    # A demo the web does not list yet never breaks the message.
    assert (daily.demo_for(lead, label, CATALOG) or {}).get("nombre") in {daily.DEMOS.get(label), None}


def test_message_has_everything_the_owner_asked_for():
    message = daily.build_message(pick_one(name="Pollos <Don & Pepe>"), CATALOG, 1, 10)
    text = unescape(message)
    for expected in (
        "Pollos &lt;Don &amp; Pepe&gt;", "Restaurante o café en Comas", "Av. Uno 1", "+51 900 000 001",
        "por verificar", "S/350 – 450", "Bruma Café https://bruma.test", "<blockquote>",
    ):
        assert expected in message
    assert "https://www.google.com/maps/search/?api=1&query=Pollos" in text
    link = urlsplit(unescape(re.search(r'href="(https://wa\.me/[^"]+)"', message).group(1)))
    assert link.path == "/51900000001"
    draft = parse_qs(link.query)["text"][0]
    assert draft == unescape(message.split("<blockquote>")[1].split("</blockquote>")[0])
    assert "Pollos <Don & Pepe>" in draft and "S/" not in draft
    assert len(text) < 4096
    assert not re.search(r"\bbots?\b", text, re.IGNORECASE)


@pytest.mark.parametrize("category, demo, price", [
    ("beauty", "Lirio Salón", "S/350 – 450"), ("clothes", "Trama", "S/500 – 800"),
    ("lawyer", daily.settings.agency_url, "S/600 – 850"),
])
def test_demo_and_price_follow_the_business_type(category, demo, price):
    message = daily.build_message(pick_one(category=category), CATALOG, 1, 1)
    assert demo in message and price in message


def test_a_landline_has_no_whatsapp_link_and_a_missing_price_stops_the_run():
    pick = pick_one(phone="01 523 4567")
    assert "wa.me" not in daily.build_message(pick, CATALOG, 1, 1)
    with pytest.raises(daily.DailyError):
        daily.build_message(pick, {"paquetes": []}, 1, 1)


def test_fewer_than_expected_is_said():
    assert "solo encontré 2" in daily.build_header("Comas", 2)
    assert "solo" not in daily.build_header("Comas", 3)


class FakeSupabase(SupabaseRest):
    calls: ClassVar[list] = []
    stored: ClassVar[list] = []

    async def rest(self, method, table, **kwargs):
        self.calls.append((method, table))
        if method == "POST":
            self.stored.append((table, kwargs["json"]))
            return [{"id": f"id-{row['external_id']}", "external_id": row["external_id"]} for row in kwargs["json"]
                    ] if table == "prospects" else None
        assert kwargs["params"]["lead_status"] == "neq.new"
        # More than one page of worked leads: the last page must be read too.
        rows = [{"external_id": f"old:{n:04}", "phone": None} for n in range(1000)]
        rows += [{"external_id": "overture:1", "phone": None}, {"external_id": "x", "phone": "900000002"}]
        offset = int(kwargs["params"]["offset"])
        return rows[offset:offset + 1000]


@pytest.fixture
def world(monkeypatch):
    """The whole run with a fake map, database and Telegram; returns the texts that were sent."""
    state = SimpleNamespace(sent=[], buttons=[], fail_after=None)
    FakeSupabase.calls, FakeSupabase.stored = [], []

    async def search(*args, **kwargs):
        items = [prospect(number) for number in range(1, 6)]
        return SearchResponse(district="Comas", category="all", total_found=5, prospects=items)

    async def catalog():
        return CATALOG

    async def telegram(client, text, buttons=None):
        if state.fail_after is not None and len(state.sent) >= state.fail_after:
            raise daily.DailyError("Telegram respondió HTTP 500")
        state.sent.append(text)
        state.buttons.append(buttons)

    async def no_wait(seconds):
        return None

    monkeypatch.setattr(daily, "run_prospect_pipeline", search)
    monkeypatch.setattr(daily, "fetch_catalog", catalog)
    monkeypatch.setattr(daily, "send_telegram", telegram)
    monkeypatch.setattr(daily, "SupabaseRest", FakeSupabase)
    monkeypatch.setattr(daily, "get_discovery_provider", lambda: None)
    monkeypatch.setattr(daily, "get_web_auditor", auditor)
    monkeypatch.setattr(daily.asyncio, "sleep", no_wait)
    for name, value in {
        "supabase_url": "https://db.test", "supabase_service_role_key": SecretStr("s"),
        "telegram_bot_token": SecretStr("t"), "telegram_chat_id": "1", "daily_tenant_id": "tenant",
    }.items():
        monkeypatch.setattr(daily.settings, name, value)
    return state


def test_a_run_skips_what_was_worked_and_saves_the_rest_in_mis_leads(world):
    assert asyncio.run(daily.run()) == 3
    assert len(world.sent) == 4 and ": 3</b>" in world.sent[0]
    (leads, rows), (scores, _) = FakeSupabase.stored
    assert (leads, scores) == ("prospects", "prospect_scores")
    assert [row["external_id"] for row in rows] == ["overture:3", "overture:4", "overture:5"]
    assert not any("lead_status" in row or "lead_notes" in row for row in rows)  # the owner's, never overwritten
    header, *keyboards = world.buttons
    assert header is None
    assert [[row[0]["callback_data"] for row in keyboard["inline_keyboard"]] for keyboard in keyboards] == [
        [f"{code}:overture:{number}" for code in ("si", "nr", "no")] for number in (3, 4, 5)
    ]


def test_button_codes_fit_in_what_telegram_allows():
    keyboard = daily.answer_buttons("overture:" + "0" * 36)
    assert all(len(row[0]["callback_data"].encode()) <= 64 for row in keyboard["inline_keyboard"])


def test_a_telegram_failure_stops_the_run(world):
    world.fail_after = 2
    with pytest.raises(daily.DailyError):
        asyncio.run(daily.run())


def test_dry_run_sends_and_stores_nothing(world, tmp_path):
    assert asyncio.run(daily.run(preview=tmp_path / "p.html")) == 3
    assert world.sent == [] and FakeSupabase.calls == []
    assert "Negocio 1" in (tmp_path / "p.html").read_text(encoding="utf-8")


def test_logs_never_show_details(monkeypatch, capsys):
    async def broken(**kwargs):
        raise ValueError("+51 900 000 001 bot123:secret")

    monkeypatch.setattr(daily, "run", broken)
    monkeypatch.setattr("sys.argv", ["daily"])
    assert daily.main() == 1
    assert capsys.readouterr().out == "ERROR: ValueError\n"


def test_telegram_waits_when_asked_and_hides_the_token(monkeypatch):
    monkeypatch.setattr(daily.settings, "telegram_bot_token", SecretStr("123:secret"))
    monkeypatch.setattr(daily.settings, "telegram_chat_id", "7")
    answers = [httpx.Response(429, json={"parameters": {"retry_after": 0}}), httpx.Response(200, json={"ok": True})]
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content))
        return answers.pop(0)

    async def send(transport):
        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
            await daily.send_telegram(client, "hola")

    asyncio.run(send(handler))
    assert len(bodies) == 2 and bodies[0]["chat_id"] == "7" and bodies[0]["parse_mode"] == "HTML"
    with pytest.raises(daily.DailyError) as error:
        asyncio.run(send(lambda request: httpx.Response(401)))
    assert "secret" not in str(error.value)
