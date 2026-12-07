import threading
import time

import httpx
import pytest
from fastapi import Response

from app import main
from app.alerts import (
    NWS_WATCH_EVENTS,
    SEVERE_WARNING,
    SEVERE_WATCH,
    TORNADO_WARNING,
    TORNADO_WATCH,
    WATCH_ZONE_WORKERS,
    AlertsService,
    AlertsUnavailable,
    _polygonal_geometry,
    normalize_warnings,
)


def polygon(west: float, south: float) -> dict:
    return {"type": "Polygon", "coordinates": [[[west, south], [west + 1, south], [west + 1, south + 1], [west, south]]]}


KANSAS = polygon(-98.0, 38.0)
VIRGINIA = polygon(-78.0, 37.0)
ATLANTIC = polygon(-75.0, 36.0)
ALASKA = polygon(-150.0, 61.0)
COUNTY_URL = "https://api.weather.gov/zones/county/VAC061"
MARINE_URL = "https://api.weather.gov/zones/forecast/ANZ650"


def collection(*features: dict) -> dict:
    return {"type": "FeatureCollection", "features": list(features)}


def nws_feature(event: str, geometry: dict | None = KANSAS) -> dict:
    return {
        "id": f"urn:oid:{event}",
        "type": "Feature",
        "geometry": geometry,
        "properties": {"event": event, "headline": f"{event} issued", "expires": "2026-08-19T19:00:00-05:00"},
    }


def watch_feature(
    event: str = "Severe Thunderstorm Watch",
    zones: list[str] | None = None,
    number: int = 412,
    identifier: str = "urn:oid:watch-update",
) -> dict:
    phenomenon = "TO" if event == "Tornado Watch" else "SV"
    return {
        "id": identifier,
        "type": "Feature",
        "geometry": None,
        "properties": {
            "event": event,
            "headline": f"{event} issued",
            "description": f"{event.upper()} {number} REMAINS VALID",
            "expires": "2026-08-20T22:00:00-04:00",
            "affectedZones": zones if zones is not None else [COUNTY_URL],
            "parameters": {"VTEC": [f"/O.CON.KWNS.{phenomenon}.A.{number:04d}.000000T0000Z-260821T0200Z/"]},
        },
    }


def zone(geometry: dict) -> dict:
    return {"type": "Feature", "geometry": geometry, "properties": {"type": "county"}}


def service(handler) -> AlertsService:
    return AlertsService(httpx.Client(transport=httpx.MockTransport(handler)))


def is_warning_query(request: httpx.Request) -> bool:
    return request.url.path == "/alerts/active" and "Warning" in request.url.params.get("event", "")


def is_watch_query(request: httpx.Request) -> bool:
    return request.url.path == "/alerts/active" and request.url.params.get("event") == NWS_WATCH_EVENTS


def both_ok(request: httpx.Request) -> httpx.Response:
    if request.url.path.startswith("/zones/"):
        return httpx.Response(200, json=zone(VIRGINIA))
    if is_warning_query(request):
        return httpx.Response(200, json=collection(nws_feature("Tornado Warning")))
    if is_watch_query(request):
        return httpx.Response(200, json=collection(watch_feature()))
    raise AssertionError(f"unexpected request {request.url}")


def expire(instance: AlertsService) -> None:
    instance._cached = (instance._cached[0] - 3600, instance._cached[1])


def test_warning_polygons_keep_the_shared_property_vocabulary() -> None:
    warnings = normalize_warnings(collection(nws_feature("Severe Thunderstorm Warning")))
    assert [feature["properties"]["kind"] for feature in warnings] == [SEVERE_WARNING]
    assert set(warnings[0]["properties"]) == {"kind", "id", "headline", "expires"}


def test_warning_features_without_geometry_or_outside_conus_are_dropped() -> None:
    assert normalize_warnings(collection(nws_feature("Tornado Warning", None))) == []
    assert normalize_warnings(collection(nws_feature("Tornado Warning", ALASKA))) == []
    assert normalize_warnings(collection(nws_feature("Flood Warning"))) == []


def test_watches_use_deduplicated_nws_county_and_marine_zone_geometry() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if is_warning_query(request):
            return httpx.Response(200, json=collection())
        if is_watch_query(request):
            # The second forecast-office update repeats the same watch and county.
            return httpx.Response(200, json=collection(
                watch_feature(zones=[COUNTY_URL, MARINE_URL]),
                watch_feature(zones=[COUNTY_URL], identifier="urn:oid:another-update"),
            ))
        if request.url.path.endswith("VAC061"):
            return httpx.Response(200, json=zone(VIRGINIA))
        if request.url.path.endswith("ANZ650"):
            return httpx.Response(200, json=zone(ATLANTIC))
        raise AssertionError(f"unexpected request {request.url}")

    result = service(handler).collection()
    watches = result["features"]
    assert result["sources"] == {"warnings": "ok", "watches": "ok"}
    assert len(watches) == 2
    assert {item["properties"]["headline"] for item in watches} == {"Severe Thunderstorm Watch 412"}
    assert {item["properties"]["kind"] for item in watches} == {SEVERE_WATCH}
    assert {item["properties"]["id"] for item in watches} == {"severe-thunderstorm-watch:412"}
    assert len({item["id"] for item in watches}) == 2
    assert {item["geometry"]["coordinates"][0][0][0][0] for item in watches} == {-78.0, -75.0}
    assert sum("/zones/county/VAC061" in call for call in calls) == 1
    assert sum("/zones/forecast/ANZ650" in call for call in calls) == 1


def test_live_nws_geometry_collections_flatten_to_multipolygons() -> None:
    geometry = _polygonal_geometry({
        "type": "GeometryCollection",
        "geometries": [VIRGINIA, {"type": "MultiPolygon", "coordinates": [ATLANTIC["coordinates"]]}],
    })

    assert geometry == {
        "type": "MultiPolygon",
        "coordinates": [VIRGINIA["coordinates"], ATLANTIC["coordinates"]],
    }


def test_tornado_watch_number_falls_back_to_issued_text() -> None:
    feature = watch_feature("Tornado Watch", number=605)
    feature["properties"]["parameters"] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if is_warning_query(request):
            return httpx.Response(200, json=collection())
        if is_watch_query(request):
            return httpx.Response(200, json=collection(feature))
        return httpx.Response(200, json=zone(VIRGINIA))

    watch = service(handler).collection()["features"][0]
    assert watch["properties"]["kind"] == TORNADO_WATCH
    assert watch["properties"]["headline"] == "Tornado Watch 605"
    assert "tornado-watch:605" in watch["properties"]["id"]


def test_watches_sort_before_warnings() -> None:
    kinds = [feature["properties"]["kind"] for feature in service(both_ok).collection()["features"]]
    assert kinds == [SEVERE_WATCH, TORNADO_WARNING]


def test_zone_geometries_are_cached_across_alert_refreshes() -> None:
    calls = {"zone": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.startswith("/zones/"):
            calls["zone"] += 1
        return both_ok(request)

    instance = service(handler)
    instance.collection()
    expire(instance)
    instance.collection()
    assert calls["zone"] == 1


def test_partial_zone_failure_preserves_that_watch_zones_last_good_geometry() -> None:
    state = {"marine_up": True}

    def handler(request: httpx.Request) -> httpx.Response:
        if is_warning_query(request):
            return httpx.Response(200, json=collection())
        if is_watch_query(request):
            return httpx.Response(200, json=collection(watch_feature(zones=[COUNTY_URL, MARINE_URL])))
        if request.url.path.endswith("ANZ650") and not state["marine_up"]:
            return httpx.Response(503)
        return httpx.Response(200, json=zone(ATLANTIC if request.url.path.endswith("ANZ650") else VIRGINIA))

    instance = service(handler)
    assert len(instance.collection()["features"]) == 2
    state["marine_up"] = False
    instance._zone_geometries.clear()
    expire(instance)
    degraded = instance.collection()
    assert degraded["sources"]["watches"] == "partial"
    assert len(degraded["features"]) == 2
    assert any(item["geometry"] == _polygonal_geometry(ATLANTIC) for item in degraded["features"])


def test_one_failed_query_keeps_its_last_good_features_while_the_other_refreshes() -> None:
    state = {"watches_up": True}

    def handler(request: httpx.Request) -> httpx.Response:
        if is_watch_query(request) and not state["watches_up"]:
            return httpx.Response(503)
        return both_ok(request)

    instance = service(handler)
    assert len(instance.collection()["features"]) == 2
    state["watches_up"] = False
    expire(instance)
    degraded = instance.collection()
    assert degraded["sources"] == {"warnings": "ok", "watches": "unavailable"}
    assert [item["properties"]["kind"] for item in degraded["features"]] == [SEVERE_WATCH, TORNADO_WARNING]


def test_zone_fetch_parallelism_is_bounded() -> None:
    zones = [f"https://api.weather.gov/zones/county/VA{i:03d}" for i in range(WATCH_ZONE_WORKERS + 4)]
    lock = threading.Lock()
    active = 0
    peak = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal active, peak
        if is_warning_query(request):
            return httpx.Response(200, json=collection())
        if is_watch_query(request):
            return httpx.Response(200, json=collection(watch_feature(zones=zones)))
        with lock:
            active += 1
            peak = max(peak, active)
        time.sleep(0.01)
        with lock:
            active -= 1
        return httpx.Response(200, json=zone(VIRGINIA))

    assert len(service(handler).collection()["features"]) == len(zones)
    assert 1 < peak <= WATCH_ZONE_WORKERS


def test_untrusted_affected_zone_urls_are_never_fetched() -> None:
    requested_hosts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested_hosts.append(request.url.host)
        if is_warning_query(request):
            return httpx.Response(200, json=collection())
        if is_watch_query(request):
            return httpx.Response(200, json=collection(watch_feature(zones=["https://example.com/zones/county/VAC061"])))
        raise AssertionError("untrusted zone URL was fetched")

    result = service(handler).collection()
    assert result["sources"]["watches"] == "partial"
    assert result["features"] == []
    assert requested_hosts == ["api.weather.gov", "api.weather.gov"]


def test_both_queries_failing_on_a_cold_cache_raises() -> None:
    with pytest.raises(AlertsUnavailable):
        service(lambda request: httpx.Response(500)).collection()


def test_both_queries_failing_serves_warm_payload_and_keeps_retrying() -> None:
    state = {"up": True, "calls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        state["calls"] += 1
        if not state["up"]:
            return httpx.Response(500)
        return both_ok(request)

    instance = service(handler)
    assert len(instance.collection()["features"]) == 2
    state["up"] = False
    expire(instance)
    degraded = instance.collection()
    assert degraded["sources"] == {"warnings": "unavailable", "watches": "unavailable"}
    assert len(degraded["features"]) == 2
    before = state["calls"]
    instance.collection()
    assert state["calls"] > before


def test_alert_route_does_not_cache_whole_source_stale_payload(monkeypatch) -> None:
    stale = {
        "type": "FeatureCollection",
        "features": [],
        "sources": {"warnings": "unavailable", "watches": "unavailable"},
    }
    monkeypatch.setattr(main.alerts_service, "collection", lambda: stale)

    response = Response()
    assert main.alerts(response) is stale
    assert response.headers["Cache-Control"] == "no-cache"

    current = {**stale, "sources": {"warnings": "ok", "watches": "partial"}}
    monkeypatch.setattr(main.alerts_service, "collection", lambda: current)
    response = Response()
    assert main.alerts(response) is current
    assert response.headers["Cache-Control"] == "public, max-age=60"


def test_repeat_inside_ttl_does_not_refetch() -> None:
    state = {"calls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        state["calls"] += 1
        return both_ok(request)

    instance = service(handler)
    instance.collection()
    initial = state["calls"]
    instance.collection()
    assert state["calls"] == initial
