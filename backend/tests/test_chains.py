import asyncio
from datetime import datetime

import pytest

from app.core.config import settings
from app.domain.prospects.chains import classify, name_counts
from app.services.prospect_pipeline import run_prospect_pipeline


def record(i: int, name: str, category: str = "restaurant", **extra) -> dict:
    return {
        "external_id": f"osm:node:{i}", "name": name, "category": category, "address": None,
        "latitude": -11.99 + i * 0.01, "longitude": -77.07, "phone": None, "email": None,
        "website": None, "source_url": None, **extra,
    }


@pytest.mark.parametrize(("item", "is_chain"), [
    (record(1, "Pollería El Buen Sabor"), False),
    (record(2, "Bodega San Antonio", "convenience"), False),
    (record(3, "Cevichería Pacífico"), False),
    (record(4, "Agencia BCP", "bank"), True),
    (record(5, "Grifo Los Olivos", "fuel"), True),
    (record(6, "Plaza Vea Los Olivos", "supermarket"), True),
    (record(7, "Inkafarma", "pharmacy"), True),
    (record(8, "Botica Inkafarma Av. Universitaria", "pharmacy"), True),
    (record(9, "KFC", "fast_food"), True),
    (record(10, "McDonald's Mega Plaza", "fast_food"), True),
    (record(11, "Mi Tienda", "convenience", brand="Tambo+"), True),
    (record(12, "Local", "restaurant", brand_wikidata="Q123"), True),
    (record(13, "Panadería Rosita", "bakery", brand="Rosita"), True),
    (record(14, "Claro", "mobile_phone"), True),
    (record(15, "Restaurante Claro de Luna"), False),
    (record(16, "Metro", "supermarket"), True),
    (record(17, "Chifa Metropolitano"), False),
])
def test_classify_chains_and_independents(item, is_chain):
    assert classify(item).is_chain is is_chain


def test_same_name_in_three_places_is_a_chain():
    items = [record(i, "Pollería Super Pollo") for i in range(3)] + [record(9, "Café Luna")]
    counts = name_counts(items)
    assert classify(items[0], counts).is_chain
    assert "3 locales" in classify(items[0], counts).reason
    assert not classify(items[3], counts).is_chain


class Provider:
    def __init__(self, items):
        self.items = items
        self.limits: list[int] = []

    async def search(self, *, district, category, limit):
        self.limits.append(limit)
        return self.items


ITEMS = [
    record(1, "Pollería El Buen Sabor"),
    record(2, "Banco de Crédito BCP", "bank"),
    record(3, "KFC", "fast_food"),
    record(4, "Café Luna"),
    record(5, "Café Luna"),
]


def test_pipeline_hides_chains_by_default_and_reads_the_whole_district():
    provider = Provider(ITEMS)
    result = asyncio.run(run_prospect_pipeline("Los Olivos", "all", 10, provider))

    assert provider.limits == [settings.discovery_max_records]
    assert {p.name for p in result.prospects} == {"Pollería El Buen Sabor", "Café Luna"}
    assert result.excluded_chains == 2
    assert "Se ocultaron 2" in result.notice
    luna = [p for p in result.prospects if p.name == "Café Luna"]
    assert all("2 locales" in p.score_reasons[0] for p in luna)


def test_pipeline_can_show_chains_with_lower_score():
    result = asyncio.run(run_prospect_pipeline("Los Olivos", "all", 10, Provider(ITEMS), independent_only=False))
    by_name = {p.name: p for p in result.prospects}
    independent = by_name["Pollería El Buen Sabor"]
    kfc = by_name["KFC"]

    assert result.excluded_chains == 0
    assert kfc.is_chain and "cadena" in kfc.chain_reason
    assert kfc.potential_score < independent.potential_score
    assert kfc.score_reasons[0].startswith("−40")
    assert not independent.is_chain


def test_pipeline_picks_the_best_and_rotates_ties_every_day(monkeypatch):
    items = [record(i, f"Negocio {i}") for i in range(30)]
    best = record(99, "Con celular", phone="+51987654321")

    def names_on(day: int) -> list[str]:
        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2026, 12, day, 13, tzinfo=tz)

        monkeypatch.setattr("app.services.prospect_pipeline.datetime", Clock)
        found = asyncio.run(run_prospect_pipeline("Comas", "all", 5, Provider([*items, best])))
        return [prospect.name for prospect in found.prospects]

    today = names_on(21)
    assert today[0] == names_on(22)[0] == "Con celular"
    assert today == names_on(21)
    assert today != names_on(22)
