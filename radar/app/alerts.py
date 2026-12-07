from __future__ import annotations

import os
import re
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterable
from urllib.parse import urlsplit

import httpx

#: Warnings carry NWS-drawn storm polygons. Watches generally have ``geometry: null``;
#: their authoritative county and marine-zone shapes are linked from ``affectedZones``.
NWS_ALERTS_URL = "https://api.weather.gov/alerts/active"
NWS_WARNING_EVENTS = "Severe Thunderstorm Warning,Tornado Warning"
NWS_WATCH_EVENTS = "Severe Thunderstorm Watch,Tornado Watch"
DEFAULT_USER_AGENT = "ClosedSnow (contact: set NWS_USER_AGENT)"

#: NWS issues on a roughly one-minute granularity and asks callers not to poll harder, so
#: this doubles as the handler's ``Cache-Control`` age.
ALERTS_TTL_S = 60.0
UPSTREAM_TIMEOUT_S = 5.0

#: Zone boundaries change far less often than alerts. A bounded day-long cache avoids
#: refetching the same county once per minute without pinning old NWS geometry forever.
ZONE_GEOMETRY_TTL_S = 24 * 60 * 60.0
ZONE_GEOMETRY_CACHE_SIZE = 4096
WATCH_ZONE_WORKERS = 8

#: [west, south, east, north]. Matches the station catalog's contiguous-U.S. scope; Alaska,
#: Hawaii and the territories have no stations to sit under their alerts.
CONUS_BBOX = (-125.0, 24.0, -66.5, 50.0)

TORNADO_WARNING = "tornado-warning"
SEVERE_WARNING = "severe-thunderstorm-warning"
TORNADO_WATCH = "tornado-watch"
SEVERE_WATCH = "severe-thunderstorm-watch"

#: Watches paint first so warnings nested inside them draw on top.
KIND_ORDER = {TORNADO_WATCH: 0, SEVERE_WATCH: 0, SEVERE_WARNING: 1, TORNADO_WARNING: 2}

_NWS_WARNING_EVENT_KINDS = {
    "tornado warning": TORNADO_WARNING,
    "severe thunderstorm warning": SEVERE_WARNING,
}
_NWS_WATCH_EVENT_KINDS = {
    "tornado watch": TORNADO_WATCH,
    "severe thunderstorm watch": SEVERE_WATCH,
}
_VTEC_WATCH_NUMBER = re.compile(r"\.[A-Z]{2}\.A\.(\d{4})\.", re.IGNORECASE)
_TEXT_WATCH_NUMBER = re.compile(
    r"\b(?:TORNADO|SEVERE THUNDERSTORM)\s+WATCH(?:\s+NUMBER)?\s+(\d{1,4})\b",
    re.IGNORECASE,
)


class AlertsUnavailable(RuntimeError):
    """Neither alert query answered and no cached payload is warm enough to serve."""


@dataclass(frozen=True)
class _SourceLoad:
    features: list[dict[str, Any]]
    state: str = "ok"


@dataclass(frozen=True)
class _WatchZone:
    watch_identifier: str
    feature_identifier: str
    kind: str
    headline: str
    expires: Any
    url: str


def _first(properties: dict[str, Any], *names: str) -> Any:
    """Read the first present key, trying each name as given and case variants."""
    for name in names:
        for candidate in (name, name.upper(), name.lower()):
            if candidate in properties and properties[candidate] not in (None, ""):
                return properties[candidate]
    return None


def _coordinates(geometry: Any) -> Iterable[list[float]]:
    """Every position in a geometry, whatever its nesting depth."""
    if isinstance(geometry, dict):
        yield from _coordinates(geometry.get("coordinates"))
        yield from _coordinates(geometry.get("geometries"))
    elif isinstance(geometry, (list, tuple)):
        if len(geometry) >= 2 and all(isinstance(value, (int, float)) for value in geometry[:2]):
            yield [float(geometry[0]), float(geometry[1])]
        else:
            for item in geometry:
                yield from _coordinates(item)


def _intersects_conus(geometry: Any) -> bool:
    west, south, east, north = CONUS_BBOX
    longitudes: list[float] = []
    latitudes: list[float] = []
    for longitude, latitude in _coordinates(geometry):
        longitudes.append(longitude)
        latitudes.append(latitude)
    if not longitudes:
        return False
    return min(longitudes) <= east and max(longitudes) >= west and min(latitudes) <= north and max(latitudes) >= south


def _polygonal_geometry(geometry: Any) -> dict[str, Any] | None:
    """Flatten NWS zone GeometryCollections to one MapLibre-friendly MultiPolygon."""
    polygons: list[Any] = []

    def collect(item: Any) -> None:
        if not isinstance(item, dict):
            return
        geometry_type = item.get("type")
        coordinates = item.get("coordinates")
        if geometry_type == "Polygon" and isinstance(coordinates, list):
            polygons.append(coordinates)
        elif geometry_type == "MultiPolygon" and isinstance(coordinates, list):
            polygons.extend(coordinates)
        elif geometry_type == "GeometryCollection":
            for child in item.get("geometries") or []:
                collect(child)

    collect(geometry)
    return {"type": "MultiPolygon", "coordinates": polygons} if polygons else None


def _feature(
    kind: str,
    identifier: Any,
    headline: Any,
    expires: Any,
    geometry: Any,
    feature_identifier: Any = None,
) -> dict[str, Any]:
    """One property vocabulary for warnings and watch-zone shapes."""
    result = {
        "type": "Feature",
        "geometry": geometry,
        "properties": {
            "kind": kind,
            "id": str(identifier) if identifier is not None else None,
            "headline": str(headline) if headline is not None else None,
            "expires": str(expires) if expires is not None else None,
        },
    }
    if feature_identifier is not None:
        # A watch is one alert represented by many zone features. Keep its shared identity
        # in properties for legend/hover grouping and its per-zone identity at GeoJSON level.
        result["id"] = str(feature_identifier)
    return result


def normalize_warnings(payload: dict[str, Any]) -> list[dict[str, Any]]:
    features = []
    for feature in payload.get("features") or []:
        properties = feature.get("properties") or {}
        kind = _NWS_WARNING_EVENT_KINDS.get(str(properties.get("event", "")).strip().lower())
        geometry = feature.get("geometry")
        # Warning polygons are storm-based. Substituting zones when geometry is absent would
        # make a different, county-shaped warning than the one NWS issued.
        if not kind or not geometry or not _intersects_conus(geometry):
            continue
        features.append(_feature(
            kind,
            feature.get("id") or properties.get("id"),
            _first(properties, "headline", "event"),
            _first(properties, "expires", "ends"),
            geometry,
        ))
    return features


def _strings(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings(item)


def _watch_number(properties: dict[str, Any]) -> str | None:
    """Extract SPC's stable watch number from VTEC, with issued text as a fallback."""
    parameters = properties.get("parameters") or {}
    vtec = _first(parameters, "VTEC") if isinstance(parameters, dict) else None
    for value in _strings(vtec):
        match = _VTEC_WATCH_NUMBER.search(value)
        if match:
            return str(int(match.group(1)))
    for name in ("headline", "description", "instruction"):
        for value in _strings(properties.get(name)):
            match = _TEXT_WATCH_NUMBER.search(value)
            if match:
                return str(int(match.group(1)))
    return None


def _zone_url(value: Any) -> str | None:
    """Accept only canonical NWS zone resources; affectedZones is a trust boundary."""
    if not isinstance(value, str):
        return None
    parsed = urlsplit(value)
    if parsed.scheme != "https" or parsed.netloc.lower() != "api.weather.gov":
        return None
    path = parsed.path.rstrip("/")
    parts = path.split("/")
    # County, forecast, fire, coastal and offshore zones all use /zones/{type}/{id}.
    if len(parts) != 4 or parts[1] != "zones" or not parts[2] or not parts[3]:
        return None
    return f"https://api.weather.gov{path}"


def _watch_zones(payload: dict[str, Any]) -> tuple[list[_WatchZone], bool]:
    """Normalize active watches to unique (watch, zone) requests.

    The same SPC watch is repeated by several forecast offices and by update products.
    Dedupe on its stable number plus zone URL, not the update-specific alert URN.
    """
    requests: dict[tuple[str, str], _WatchZone] = {}
    incomplete = False
    for feature in payload.get("features") or []:
        properties = feature.get("properties") or {}
        kind = _NWS_WATCH_EVENT_KINDS.get(str(properties.get("event", "")).strip().lower())
        if not kind:
            continue
        number = _watch_number(properties)
        alert_id = feature.get("id") or properties.get("id")
        identity = f"{kind}:{number}" if number else f"{kind}:{alert_id}"
        label = "Tornado Watch" if kind == TORNADO_WATCH else "Severe Thunderstorm Watch"
        headline = f"{label} {number}" if number else str(_first(properties, "headline", "event") or label)
        raw_zones = properties.get("affectedZones") or []
        if not isinstance(raw_zones, (list, tuple)):
            raw_zones = [raw_zones]
        accepted = 0
        for raw_url in raw_zones:
            url = _zone_url(raw_url)
            if url is None:
                incomplete = True
                continue
            accepted += 1
            zone_path = url.removeprefix("https://api.weather.gov/zones/").replace("/", ":")
            feature_identifier = f"{identity}:{zone_path}"
            requests[(identity, url)] = _WatchZone(
                identity,
                feature_identifier,
                kind,
                headline,
                _first(properties, "expires", "ends"),
                url,
            )
        if not accepted:
            incomplete = True
    return list(requests.values()), incomplete


class AlertsService:
    """Active warning polygons and watch zones, cached once for all clients."""

    def __init__(self, client: httpx.Client | None = None) -> None:
        self._client = client or httpx.Client(timeout=UPSTREAM_TIMEOUT_S, follow_redirects=True)
        self._lock = threading.Lock()
        self._cached: tuple[float, dict[str, Any]] | None = None
        self._source_features: dict[str, list[dict[str, Any]]] = {}
        self._zone_geometries: OrderedDict[str, tuple[float, Any]] = OrderedDict()

    def _headers(self) -> dict[str, str]:
        # NWS rejects requests without a descriptive User-Agent naming a contact.
        return {"User-Agent": os.getenv("NWS_USER_AGENT", DEFAULT_USER_AGENT), "Accept": "application/geo+json"}

    def _fetch(self, url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        response = self._client.get(url, params=params, headers=self._headers())
        response.raise_for_status()
        return response.json()

    def collection(self) -> dict[str, Any]:
        cached = self._cached
        if cached and time.monotonic() - cached[0] < ALERTS_TTL_S:
            return cached[1]
        # Single-flight: a burst of clients on a cold cache performs one refresh. Handlers
        # are sync ``def``, so FastAPI runs them on the threadpool and this is a real race.
        with self._lock:
            cached = self._cached
            if cached and time.monotonic() - cached[0] < ALERTS_TTL_S:
                return cached[1]
            return self._refresh()

    def snapshot(self) -> dict[str, Any] | None:
        """Return the last collection without refreshing or taking the single-flight lock."""
        cached = self._cached
        return cached[1] if cached else None

    def _refresh(self) -> dict[str, Any]:
        sources: dict[str, str] = {}
        features: list[dict[str, Any]] = []
        for name, load in (("warnings", self._load_warnings), ("watches", self._load_watches)):
            try:
                loaded = load()
                source_features = loaded.features
                sources[name] = loaded.state
                # A partial watch refresh already carries cached geometry for every current
                # zone it could preserve. Retain that merged result for the next outage.
                self._source_features[name] = source_features
            except Exception:
                # A recoverable failure of one query must not erase that source while the
                # other query succeeds. Keep its last served features and report the outage.
                source_features = self._source_features.get(name, [])
                sources[name] = "unavailable"
            features.extend(source_features)
        if all(state == "unavailable" for state in sources.values()):
            stale = self._cached
            if stale:
                # Do not refresh the timestamp: the next request retries NWS immediately.
                return {**stale[1], "sources": sources}
            raise AlertsUnavailable("Severe weather alerts are unavailable")
        features.sort(key=lambda item: KIND_ORDER.get(item["properties"]["kind"], 0))
        collection = {"type": "FeatureCollection", "features": features, "sources": sources,
                      "updated_at": datetime.now(timezone.utc).isoformat()}
        self._cached = (time.monotonic(), collection)
        return collection

    def _load_warnings(self) -> _SourceLoad:
        payload = self._fetch(NWS_ALERTS_URL, {"status": "actual", "message_type": "alert,update", "event": NWS_WARNING_EVENTS})
        return _SourceLoad(normalize_warnings(payload))

    def _zone_from_cache(self, url: str) -> Any | None:
        cached = self._zone_geometries.get(url)
        if cached is None:
            return None
        if time.monotonic() - cached[0] >= ZONE_GEOMETRY_TTL_S:
            self._zone_geometries.pop(url, None)
            return None
        self._zone_geometries.move_to_end(url)
        return cached[1]

    def _remember_zone(self, url: str, geometry: Any) -> None:
        self._zone_geometries[url] = (time.monotonic(), geometry)
        self._zone_geometries.move_to_end(url)
        while len(self._zone_geometries) > ZONE_GEOMETRY_CACHE_SIZE:
            self._zone_geometries.popitem(last=False)

    def _fetch_zone_geometry(self, url: str) -> Any:
        geometry = _polygonal_geometry(self._fetch(url).get("geometry"))
        if not geometry or not _intersects_conus(geometry):
            raise LookupError("NWS affected zone has no contiguous-U.S. geometry")
        return geometry

    def _load_watches(self) -> _SourceLoad:
        payload = self._fetch(NWS_ALERTS_URL, {"status": "actual", "message_type": "alert,update", "event": NWS_WATCH_EVENTS})
        requests, incomplete = _watch_zones(payload)

        geometries: dict[str, Any] = {}
        missing: set[str] = set()
        for request in requests:
            geometry = self._zone_from_cache(request.url)
            if geometry is None:
                missing.add(request.url)
            else:
                geometries[request.url] = geometry

        failed: set[str] = set()
        if missing:
            # A national watch may name hundreds of zones. Bound parallelism so one refresh
            # is prompt without opening hundreds of sockets toward api.weather.gov.
            with ThreadPoolExecutor(max_workers=min(WATCH_ZONE_WORKERS, len(missing)), thread_name_prefix="nws-zone") as executor:
                futures = {executor.submit(self._fetch_zone_geometry, url): url for url in missing}
                for future in as_completed(futures):
                    url = futures[future]
                    try:
                        geometry = future.result()
                    except Exception:
                        failed.add(url)
                        continue
                    geometries[url] = geometry
                    self._remember_zone(url, geometry)

        previous = {
            feature.get("id"): feature
            for feature in self._source_features.get("watches", [])
            if feature.get("id") is not None
        }
        features: list[dict[str, Any]] = []
        for request in requests:
            geometry = geometries.get(request.url)
            if geometry is not None:
                features.append(_feature(
                    request.kind,
                    request.watch_identifier,
                    request.headline,
                    request.expires,
                    geometry,
                    request.feature_identifier,
                ))
            elif request.feature_identifier in previous:
                # A single failed zone lookup must not punch a hole in an otherwise current
                # watch. Keep that exact last-good watch-zone feature and retry next TTL.
                features.append(previous[request.feature_identifier])

        state = "partial" if incomplete or failed else "ok"
        return _SourceLoad(features, state)
