from __future__ import annotations

import math
import os
import secrets
import threading
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.requests import Request
from fastapi.responses import JSONResponse

from .alerts import ALERTS_TTL_S, AlertsService, AlertsUnavailable
from .cache import Cache
from .radar import PRODUCTS, FrameExpired, RadarService
from .composite import CompositeService, FrameExpired as CompositeFrameExpired
from .goes import SECTOR_CADENCE_S, GoesService, FrameExpired as GoesFrameExpired
from .overlays import (
    CAPE_MAX_ZOOM,
    CAPE_TTL_S,
    MESOSCALE_DISCUSSION_TTL_S,
    OUTLOOK_TTL_S,
    SNSQ_MAX_ZOOM,
    SNSQ_TTL_S,
    CapeService,
    Day1OutlookService,
    MesoscaleDiscussionService,
    OverlayUnavailable,
    RasterFrameExpired,
    SnowSquallService,
)
from .ratelimit import TokenBucket, client_key
from .stations import STATIONS

@asynccontextmanager
async def lifespan(_app: FastAPI):
    radar_api_secret()
    if os.getenv("TROPOPOINT_GOES_PREFETCH", "1") != "0":
        goes.start_prefetch()
    yield


app = FastAPI(title="NEXRAD Level II Radar API", lifespan=lifespan)
allowed_origin = os.getenv("RADAR_ALLOWED_ORIGIN", "http://localhost:3000")
app.add_middleware(CORSMiddleware, allow_origins=[allowed_origin], allow_methods=["GET"], allow_headers=[])
radar = RadarService(Cache())
composite = CompositeService(radar.cache)
goes = GoesService(radar.cache)
alerts_service = AlertsService()
day1_outlook_service = Day1OutlookService()
cape_service = CapeService(radar.cache)
snowsquall_service = SnowSquallService(radar.cache)
mesoscale_discussion_service = MesoscaleDiscussionService()
stations = {station["id"]: station for station in STATIONS}
STATUS_TTL_S = 30.0
_status_snapshot: tuple[float, dict[str, object]] | None = None
_status_lock = threading.Lock()


def radar_api_secret() -> str:
    """Return the deployment secret, allowing only the explicit local-dev value locally."""
    secret = os.getenv("RADAR_API_SECRET")
    if secret == "local-dev" and not os.getenv("K_SERVICE"):
        return secret
    if not secret or len(secret.encode()) < 32:
        raise RuntimeError("RADAR_API_SECRET must be at least 32 bytes (use local-dev only for local development)")
    return secret


# Per-client request budget (ADR-0054). 0 turns it off. Registered before the secret check, so the
# secret check runs first and only requests that came through the gateway spend tokens.
RATE_PER_MINUTE = float(os.getenv("RADAR_RATE_PER_MINUTE", "1200"))
RATE_BURST = int(os.getenv("RADAR_RATE_BURST", "400"))
rate_limiter = TokenBucket(RATE_PER_MINUTE, RATE_BURST) if RATE_PER_MINUTE > 0 else None


@app.middleware("http")
async def rate_limit(request: Request, call_next):
    if rate_limiter is not None and request.url.path != "/healthz":
        wait = rate_limiter.take(client_key(request.headers, request.client.host if request.client else None))
        if wait is not None:
            return JSONResponse(status_code=429, content={"detail": "Too many requests. Slow down and try again."},
                                headers={"Retry-After": str(max(1, math.ceil(wait)))})
    return await call_next(request)


@app.middleware("http")
async def require_api_secret(request: Request, call_next):
    """Only the gateway, which adds the secret server-side, may call this service (ADR-0039)."""
    expected = radar_api_secret()
    if not secrets.compare_digest(request.headers.get("x-radar-api-secret", ""), expected):
        return JSONResponse(status_code=401, content={"detail": "Backend rejected the request: API secret mismatch."})
    return await call_next(request)


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/v1/status")
def service_status() -> dict[str, object]:
    """Live dependency checks for the advanced status menu.

    Each dependency is isolated so one outage still reports the state of the others.
    """
    global _status_snapshot
    with _status_lock:
        cached = _status_snapshot
        if cached and time.monotonic() - cached[0] < STATUS_TTL_S:
            return cached[1]

        alert_snapshot = alerts_service.snapshot()
        sources = alert_snapshot.get("sources", {}) if alert_snapshot else {}
        services: dict[str, bool | None] = {
            "backend": True,
            "radar_archive": radar.source_available(),
            "goes_archive": goes.source_available(),
            "cache": radar.cache.available(),
            "nws_warnings": _source_status(sources.get("warnings")),
            "nws_watches": _source_status(sources.get("watches")),
        }
        result: dict[str, object] = {
            "status": "ok" if all(value is True for value in services.values()) else "degraded",
            "cache_label": "Radar cache (Cloud Storage)" if radar.cache.bucket else "Radar cache (local disk)",
            "services": services,
        }
        _status_snapshot = (time.monotonic(), result)
        return result


def _source_status(source: object) -> bool | None:
    if source == "ok":
        return True
    if source == "unavailable":
        return False
    return None


@app.get("/v1/stations")
def list_stations(response: Response) -> list[dict[str, object]]:
    # A hand-maintained constant that changes when the code does, not at runtime.
    response.headers["Cache-Control"] = "public, max-age=86400"
    return STATIONS


@app.get("/v1/alerts")
def alerts(response: Response) -> dict[str, object]:
    """Active severe-weather polygons for the contiguous U.S., as GeoJSON.

    National rather than per-station: the overlay is meaningful before any site is selected,
    and one shared document means the upstreams see one request per TTL no matter how many
    browsers are watching.
    """
    try:
        collection = alerts_service.collection()
    except AlertsUnavailable as error:
        raise HTTPException(503, str(error)) from error
    # Matches the service's own TTL while either source is current. When both upstream
    # queries failed the service deliberately keeps its old timestamp so the next request
    # retries immediately; do not let an intermediary pin that stale payload for a new TTL.
    sources = collection.get("sources")
    all_sources_unavailable = (
        isinstance(sources, dict)
        and bool(sources)
        and all(state == "unavailable" for state in sources.values())
    )
    response.headers["Cache-Control"] = (
        "no-cache" if all_sources_unavailable else f"public, max-age={int(ALERTS_TTL_S)}"
    )
    return collection


def _set_overlay_cache_control(response: Response, status: object, ttl_s: float) -> None:
    # A stale response preserves a useful layer through a provider outage, but clients
    # must revalidate it so recovery is observed promptly rather than after another TTL.
    response.headers["Cache-Control"] = (
        "no-cache" if status == "stale" else f"public, max-age={int(ttl_s)}"
    )


@app.get("/v1/outlooks/day1")
def day1_outlook(response: Response) -> dict[str, object]:
    try:
        collection = day1_outlook_service.collection()
    except OverlayUnavailable as error:
        raise HTTPException(503, str(error)) from error
    _set_overlay_cache_control(response, collection.get("status"), OUTLOOK_TTL_S)
    return collection


@app.get("/v1/cape/latest")
def cape_latest(response: Response) -> dict[str, object]:
    try:
        frame = cape_service.latest()
    except OverlayUnavailable as error:
        raise HTTPException(503, str(error)) from error
    _set_overlay_cache_control(response, frame.status, CAPE_TTL_S)
    return {
        "frame": frame.frame,
        "observed_at": frame.observed_at,
        "bounds": frame.bounds,
        "provider": frame.provider,
        "status": frame.status,
        "max_zoom": CAPE_MAX_ZOOM,
        "tile_template": f"/v1/cape/frames/{frame.frame}/tiles/{{z}}/{{x}}/{{y}}.png",
    }


@app.get("/v1/cape/frames/{frame}/tiles/{z}/{x}/{y}.png")
def cape_tile(frame: str, z: int, x: int, y: int) -> Response:
    try:
        payload = cape_service.tile(frame, z, x, y)
    except RasterFrameExpired as error:
        raise HTTPException(410, str(error)) from error
    except OverlayUnavailable as error:
        raise HTTPException(503, str(error)) from error
    except LookupError as error:
        raise HTTPException(404, str(error)) from error
    return Response(
        payload,
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


@app.get("/v1/snowsquall/latest")
def snowsquall_latest(response: Response) -> dict[str, object]:
    try:
        frame = snowsquall_service.latest()
    except OverlayUnavailable as error:
        raise HTTPException(503, str(error)) from error
    _set_overlay_cache_control(response, frame.status, SNSQ_TTL_S)
    return {
        "frame": frame.frame,
        "observed_at": frame.observed_at,
        "bounds": frame.bounds,
        "provider": frame.provider,
        "status": frame.status,
        "max_zoom": SNSQ_MAX_ZOOM,
        "tile_template": f"/v1/snowsquall/frames/{frame.frame}/tiles/{{z}}/{{x}}/{{y}}.png",
    }


@app.get("/v1/snowsquall/frames/{frame}/tiles/{z}/{x}/{y}.png")
def snowsquall_tile(frame: str, z: int, x: int, y: int) -> Response:
    try:
        payload = snowsquall_service.tile(frame, z, x, y)
    except RasterFrameExpired as error:
        raise HTTPException(410, str(error)) from error
    except OverlayUnavailable as error:
        raise HTTPException(503, str(error)) from error
    except LookupError as error:
        raise HTTPException(404, str(error)) from error
    return Response(
        payload,
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


@app.get("/v1/mesoscale-discussions/latest")
def mesoscale_discussions_latest(response: Response) -> dict[str, object]:
    try:
        collection = mesoscale_discussion_service.collection()
    except OverlayUnavailable as error:
        raise HTTPException(503, str(error)) from error
    _set_overlay_cache_control(response, collection.get("status"), MESOSCALE_DISCUSSION_TTL_S)
    return collection


@app.get("/v1/composite/latest")
def composite_latest(response: Response) -> dict[str, object]:
    try:
        frame = composite.latest()
    except LookupError as error:
        raise HTTPException(503, str(error)) from error
    response.headers["Cache-Control"] = "public, max-age=60"
    product = PRODUCTS["reflectivity"]
    return {"frame": frame.frame, "observed_at": frame.observed_at,
            "bounds": frame.bounds,
            "product": {"id": product.id, "label": product.label, "unit": product.unit, "colors": product.colors.tolist(), "breaks": product.breaks.tolist()},
            "tile_template": f"/v1/composite/frames/{frame.frame}/tiles/{{z}}/{{x}}/{{y}}.png"}

@app.get("/v1/composite/frames/{frame}/tiles/{z}/{x}/{y}.png")
def composite_tile(frame: str, z: int, x: int, y: int) -> Response:
    try:
        current = composite.latest()
        if current.frame != frame:
            # Frame-addressed URLs must never silently render new pixels under an old id.
            # A retained grid is enough to serve the immutable tile; otherwise it expired.
            if not composite.cache.get(f"composite/{frame}/grid.npz"):
                raise CompositeFrameExpired("This composite frame has expired")
            current = type(current)(frame, "", [], "")
        return Response(composite.tile(current, z, x, y), media_type="image/png", headers={"Cache-Control": "public, max-age=31536000, immutable"})
    except CompositeFrameExpired as error:
        raise HTTPException(410, str(error)) from error
    except LookupError as error:
        raise HTTPException(503, str(error)) from error


@app.get("/v1/goes/{sector}/latest")
def goes_latest(sector: str, response: Response) -> dict[str, object]:
    try:
        frame = goes.latest(sector)
    except LookupError as error:
        raise HTTPException(503, str(error)) from error
    response.headers["Cache-Control"] = "public, max-age=60"
    return {"sector": sector, "frame": frame.frame, "observed_at": frame.observed_at,
            "cadence_s": SECTOR_CADENCE_S[sector], "newer_scan_pending": goes.newer_scan_pending(sector),
            "bounds": frame.bounds,
            "tile_template": f"/v1/goes/{sector}/frames/{frame.frame}/tiles/{{z}}/{{x}}/{{y}}.png"}


@app.get("/v1/goes/{sector}/frames/{frame}/tiles/{z}/{x}/{y}.png")
def goes_tile(sector: str, frame: str, z: int, x: int, y: int) -> Response:
    if sector not in ("full-disk", "conus"):
        raise HTTPException(404, "Unknown GOES sector")
    try:
        current = goes.latest(sector)
        if current.frame != frame:
            resolved = goes.resolve_frame(sector, frame)
            if resolved is None:
                raise GoesFrameExpired("This GOES frame has expired")
            current = resolved
        return Response(goes.tile(current, z, x, y), media_type="image/png", headers={"Cache-Control": "public, max-age=31536000, immutable"})
    except GoesFrameExpired as error:
        raise HTTPException(410, str(error)) from error
    except LookupError as error:
        raise HTTPException(503, str(error)) from error


@app.get("/v1/radars/{station}/latest")
def latest(station: str, response: Response, sweep: str | None = None, product: str | None = None) -> dict[str, object]:
    if station.upper() not in stations:
        raise HTTPException(404, "Unknown contiguous-U.S. NEXRAD station")
    try:
        frame = radar.latest(station)
    except LookupError as error:
        raise HTTPException(503, str(error)) from error
    selected_sweep = sweep or str(frame.sweeps[0]["id"])
    sweep_entry = next((item for item in frame.sweeps if item["id"] == selected_sweep), None)
    if sweep_entry is None:
        raise HTTPException(404, "Sweep not found")
    available_products = sweep_entry["products"]
    selected_product = product if product in available_products else available_products[0]
    # Matches RadarService's latest-lookup TTL, so a browser repeat within the window
    # (tab switches, sweep/product changes) skips the round-trip entirely.
    response.headers["Cache-Control"] = "public, max-age=20"
    return {
        "station": stations[frame.station],
        "frame": frame.frame,
        "observed_at": frame.observed_at,
        "altitude_m": frame.altitude_m,
        "sweeps": frame.sweeps,
        "selected_sweep": selected_sweep,
        "products": [{"id": p.id, "label": p.label, "unit": p.unit, "colors": p.colors.tolist(), "breaks": p.breaks.tolist()} for p in PRODUCTS.values()],
        "selected_product": selected_product,
        "bounds": _bounds(frame.latitude, frame.longitude, float(sweep_entry["range_max_m"])),
        "tile_template": f"/v1/radars/{frame.station}/frames/{frame.frame}/sweeps/{selected_sweep}/products/{selected_product}/tiles/{{z}}/{{x}}/{{y}}.png",
    }


def _bounds(latitude: float, longitude: float, radius_m: float) -> list[float]:
    """Radar coverage as [west, south, east, north] so the map stops requesting tiles
    for the rest of the viewport, which would otherwise each cost a full render."""
    degrees_lat = radius_m / 111_320
    degrees_lon = degrees_lat / max(math.cos(math.radians(latitude)), 0.01)
    return [longitude - degrees_lon, latitude - degrees_lat, longitude + degrees_lon, latitude + degrees_lat]


@app.get("/v1/radars/{station}/frames/{frame}/sweeps/{sweep}/products/{product}/tiles/{z}/{x}/{y}.png")
def tile(station: str, frame: str, sweep: str, product: str, z: int, x: int, y: int) -> Response:
    if station.upper() not in stations:
        raise HTTPException(404, "Unknown contiguous-U.S. NEXRAD station")
    try:
        # The URL names a frame, and a frame's pixels never change, so this can be
        # cached forever. A new scan arrives under a new frame id and therefore a new URL.
        return Response(radar.tile(station.upper(), frame, sweep, product, z, x, y), media_type="image/png", headers={"Cache-Control": "public, max-age=31536000, immutable"})
    except FrameExpired as error:
        # 410 rather than 404 so the client knows to re-request the frame, not the tile.
        raise HTTPException(410, str(error)) from error
    except LookupError as error:
        raise HTTPException(404, str(error)) from error


@app.get("/v1/radars/{station}/frames/{frame}/products/{product}/volume")
def volume_metadata(station: str, frame: str, product: str, response: Response) -> dict[str, object]:
    if station.upper() not in stations:
        raise HTTPException(404, "Unknown contiguous-U.S. NEXRAD station")
    try:
        metadata = radar.volume_metadata(station.upper(), frame, product)
    except FrameExpired as error:
        raise HTTPException(410, str(error)) from error
    except LookupError as error:
        raise HTTPException(404, str(error)) from error
    response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    return {"station": stations[station.upper()], **metadata}


@app.get("/v1/radars/{station}/frames/{frame}/products/{product}/volume.bin")
def volume_bin(station: str, frame: str, product: str) -> Response:
    if station.upper() not in stations:
        raise HTTPException(404, "Unknown contiguous-U.S. NEXRAD station")
    try:
        payload, _ = radar.volume(station.upper(), frame, product)
    except FrameExpired as error:
        raise HTTPException(410, str(error)) from error
    except LookupError as error:
        raise HTTPException(404, str(error)) from error
    return Response(payload, media_type="application/octet-stream", headers={"Cache-Control": "public, max-age=31536000, immutable"})


@app.get("/v1/radars/{station}/frames/{frame}/products/{product}/cross-section")
def cross_section_metadata(station: str, frame: str, product: str, response: Response, azimuth_deg: float = 0, range_km: float = 50) -> dict[str, object]:
    if station.upper() not in stations:
        raise HTTPException(404, "Unknown contiguous-U.S. NEXRAD station")
    try:
        metadata = radar.cross_section_metadata(station.upper(), frame, product, azimuth_deg, range_km)
    except FrameExpired as error:
        raise HTTPException(410, str(error)) from error
    except LookupError as error:
        raise HTTPException(404, str(error)) from error
    response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    return {"station": stations[station.upper()], **metadata}


@app.get("/v1/radars/{station}/frames/{frame}/products/{product}/cross-section.png")
def cross_section_png(station: str, frame: str, product: str, azimuth_deg: float = 0, range_km: float = 50) -> Response:
    if station.upper() not in stations:
        raise HTTPException(404, "Unknown contiguous-U.S. NEXRAD station")
    try:
        # The URL names a frame plus a rounded bearing/range, and none of those change
        # meaning after the fact, so this can be cached forever like a tile.
        payload = radar.cross_section(station.upper(), frame, product, azimuth_deg, range_km)
    except FrameExpired as error:
        raise HTTPException(410, str(error)) from error
    except LookupError as error:
        raise HTTPException(404, str(error)) from error
    return Response(payload, media_type="image/png", headers={"Cache-Control": "public, max-age=31536000, immutable"})
