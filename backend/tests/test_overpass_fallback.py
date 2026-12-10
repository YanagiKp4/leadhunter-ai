import asyncio

import httpx
import pytest

from app.core.config import settings
from app.integrations import osm
from app.integrations.osm import MinIntervalRateLimiter, OSMDiscoveryProvider
from app.services.discovery import DiscoveryProviderError, DiscoveryTimeoutError

MAIN = "https://overpass-api.de/api/interpreter"
MIRROR = "https://overpass.private.coffee/api/interpreter"
OK_PAYLOAD = {"elements": [
    {"type": "node", "id": 7, "lat": -11.95, "lon": -77.05, "tags": {"name": "Bodega", "shop": "convenience"}},
]}


def scripted_client(behaviour: dict[str, object], calls: list[str]):
    """AsyncClient stand-in: behaviour maps URL -> status code, exception class or 'ok'."""

    class Client:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, url, **kwargs):
            request = httpx.Request("GET", url)
            return httpx.Response(200, json=[{"boundingbox": ["-12.0", "-11.9", "-77.1", "-77.0"]}], request=request)

        async def post(self, url, **kwargs):
            calls.append(url)
            request = httpx.Request("POST", url)
            outcome = behaviour[url]
            if isinstance(outcome, type) and issubclass(outcome, Exception):
                raise outcome("simulated", request=request)
            if outcome == "ok":
                return httpx.Response(200, json=OK_PAYLOAD, request=request)
            if outcome == "html":
                html = '<?xml version="1.0"?><html><head><title>Making sure you are not a bot</title></head></html>'
                return httpx.Response(200, text=html, headers={"content-type": "text/html"}, request=request)
            return httpx.Response(outcome, text="error", request=request)

    return Client


@pytest.fixture
def run_search(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "overpass_url", MAIN)
    monkeypatch.setattr(settings, "overpass_fallback_urls", MIRROR)
    monkeypatch.setattr(osm, "OVERPASS_RETRY_DELAY_SECONDS", 0)

    def run(behaviour):
        calls: list[str] = []
        monkeypatch.setattr("app.integrations.osm.httpx.AsyncClient", scripted_client(behaviour, calls))
        provider = OSMDiscoveryProvider(
            geocode_cache_path=tmp_path / "geocode.json",
            search_cache_ttl_seconds=0,
            nominatim_limiter=MinIntervalRateLimiter(0),
        )
        result = asyncio.run(provider.search(district="Los Olivos", category="all", limit=5))
        return result, calls

    return run


def test_endpoints_are_main_then_mirrors_without_duplicates(monkeypatch):
    monkeypatch.setattr(settings, "overpass_url", MAIN)
    monkeypatch.setattr(settings, "overpass_fallback_urls", f" {MIRROR} ,{MAIN},, ")
    assert settings.overpass_endpoints == [MAIN, MIRROR]


def test_bad_gateway_falls_back_to_mirror(run_search):
    result, calls = run_search({MAIN: 502, MIRROR: "ok"})
    assert calls == [MAIN, MIRROR]
    assert result[0]["name"] == "Bodega"


def test_timeout_and_connection_errors_fall_back(run_search):
    _, calls = run_search({MAIN: httpx.ReadTimeout, MIRROR: "ok"})
    assert calls == [MAIN, MIRROR]
    _, calls = run_search({MAIN: httpx.ConnectError, MIRROR: "ok"})
    assert calls == [MAIN, MIRROR]


def test_main_success_does_not_touch_mirror(run_search):
    _, calls = run_search({MAIN: "ok", MIRROR: 500})
    assert calls == [MAIN]


def test_bad_request_on_one_mirror_tries_the_next(run_search):
    _, calls = run_search({MAIN: 400, MIRROR: "ok"})
    assert calls == [MAIN, MIRROR]


def test_every_endpoint_is_tried_once_before_failing(run_search):
    with pytest.raises(DiscoveryProviderError):
        run_search({MAIN: 502, MIRROR: 400})


def test_overpass_400_logs_the_parser_error(caplog):
    import logging

    from app.integrations.osm import _log_provider_error

    request = httpx.Request("POST", MIRROR)
    body = '<html><body><p><strong style="color:#FF0000">Error</strong>: line 1: parse error: ' \
        "Unknown type &quot;(&quot;</p></body></html>"
    error = httpx.HTTPStatusError("bad", request=request, response=httpx.Response(400, text=body, request=request))
    with caplog.at_level(logging.WARNING, logger="app.integrations.osm"):
        _log_provider_error(error)
    assert "Error : line 1: parse error" in caplog.text or "Error: line 1: parse error" in caplog.text


def test_query_uses_global_bbox_for_the_whole_union():
    from app.integrations.osm import CATEGORY_FILTERS, build_overpass_query

    area = {"south": -12.0, "west": -77.1, "north": -11.9, "east": -77.0}
    query = build_overpass_query(CATEGORY_FILTERS["shop"], area, 30)
    assert query == '[out:json][timeout:35][bbox:-12.0,-77.1,-11.9,-77.0];(nwr["shop"]["name"];);out center tags 30;'
    all_query = build_overpass_query(CATEGORY_FILTERS["all"], area, 30)
    assert ")(" not in all_query
    assert all_query.count("(") == all_query.count(")")


def test_all_endpoints_down_reports_provider_error(run_search):
    with pytest.raises(DiscoveryProviderError):
        run_search({MAIN: 502, MIRROR: 503})


def test_all_endpoints_timing_out_reports_timeout(run_search):
    with pytest.raises(DiscoveryTimeoutError):
        run_search({MAIN: httpx.ReadTimeout, MIRROR: httpx.ReadTimeout})


def test_html_answer_with_200_falls_back(run_search, caplog):
    import logging

    with caplog.at_level(logging.WARNING, logger="app.integrations.osm"):
        result, calls = run_search({MAIN: "html", MIRROR: "ok"})
    assert calls == [MAIN, MIRROR]
    assert result[0]["name"] == "Bodega"
    assert "Making sure you are not a bot" in caplog.text


def test_forbidden_mirror_is_skipped(run_search):
    _, calls = run_search({MAIN: 403, MIRROR: "ok"})
    assert calls == [MAIN, MIRROR]


def test_default_fallbacks_include_south_america_mirror():
    from app.core.config import Settings

    endpoints = Settings(_env_file=None).overpass_endpoints
    assert endpoints[0] == "https://overpass-api.de/api/interpreter"
    assert "https://ovp.dresel.systems/api-sa/interpreter" in endpoints
