from __future__ import annotations

import hashlib
import io
import os
import re
import threading
import time
import zipfile
import xml.etree.ElementTree as ET
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, replace
from email.utils import parsedate_to_datetime
from functools import lru_cache
from typing import Any

import httpx
import numpy as np
from PIL import Image
from pyproj import CRS, Transformer

from .alerts import DEFAULT_USER_AGENT
from .cache import Cache
from .radar import LOCK_TABLE_SIZE, TILE


SPC_DAY1_OUTLOOK_URL = "https://www.spc.noaa.gov/products/outlook/day1otlk_cat.nolyr.geojson"
SPC_MLCAPE_URL = "https://www.spc.noaa.gov/exper/mesoanalysis/s19/mlcp/mlcp_sf.gif"
# Unlike CAPE, snow squall parameter has no separate "filled" suffix on SPC's sector-19
# product page (its `filled_suffix()` only appends `_sf` for params in the `filled[]`
# array, which `snsq` isn't in) -- this plain URL is always the live, current analysis.
SPC_SNSQ_URL = "https://www.spc.noaa.gov/exper/mesoanalysis/s19/snsq/snsq.gif"
SPC_MD_INDEX_URL = "https://www.spc.noaa.gov/products/md/ActiveMD.kmz"
SPC_PROVIDER = "NOAA Storm Prediction Center"

OUTLOOK_TTL_S = 120.0
CAPE_TTL_S = 300.0
SNSQ_TTL_S = 300.0
MESOSCALE_DISCUSSION_TTL_S = 120.0
MESOSCALE_DISCUSSION_WORKERS = 8
UPSTREAM_TIMEOUT_S = 8.0
CAPE_CACHE_VERSION = "v1"
CAPE_MAX_ZOOM = 12
CAPE_FRAME_ID_LENGTH = 16
SNSQ_CACHE_VERSION = "v1"
SNSQ_MAX_ZOOM = 12
SNSQ_FRAME_ID_LENGTH = 16

# SPC sector 19's legacy cartography parameters, shared by every sector-19 mesoanalysis
# product (CAPE, snow squall parameter, etc). The source is a Lambert-conformal
# 1000 x 750 image with a 40 km mesh shown at 8.3 pixels per mesh interval. Its reference
# point appears at pixel (375, 500), exactly as `carto.js` on the SPC product page defines.
SPC_SECTOR19_SIZE = (1000, 750)
SPC_SECTOR19_CENTER = (-103.2, 32.6)  # longitude, latitude
SPC_SECTOR19_REFERENCE_PIXEL = (375.0, 500.0)
SPC_SECTOR19_METRES_PER_PIXEL = 40_000.0 / 8.3
SECTOR19_BOUNDS = [-130.8, 19.3, -62.3, 51.0]


OUTLOOK_CATEGORIES: dict[str, tuple[int, str, str, str]] = {
    "TSTM": (1, "General thunderstorms", "#C1E9C1", "#55BB55"),
    "MRGL": (2, "Marginal risk", "#66A366", "#005500"),
    "SLGT": (3, "Slight risk", "#FFE066", "#DDAA00"),
    "ENH": (4, "Enhanced risk", "#FFA366", "#FF6600"),
    "MDT": (5, "Moderate risk", "#FF6666", "#FF0000"),
    "HIGH": (6, "High risk", "#EE99EE", "#CC00CC"),
}


class OverlayUnavailable(RuntimeError):
    pass


class RasterFrameExpired(LookupError):
    """A tile was requested for a sector-19 raster frame no longer in cache."""


def normalize_day1_outlook(payload: dict[str, Any]) -> dict[str, Any]:
    """Reduce SPC's document to the categorical fields the map actually renders."""
    features: list[dict[str, Any]] = []
    issued_at: str | None = None
    valid_at: str | None = None
    expires_at: str | None = None
    for feature in payload.get("features") or []:
        properties = feature.get("properties") or {}
        category = str(properties.get("LABEL") or "").upper()
        definition = OUTLOOK_CATEGORIES.get(category)
        geometry = feature.get("geometry")
        if definition is None or not isinstance(geometry, dict) or geometry.get("type") not in {"Polygon", "MultiPolygon"}:
            continue
        order, label, fill, stroke = definition
        features.append({
            "type": "Feature",
            "geometry": geometry,
            "properties": {
                "category": category,
                "label": label,
                "fill": fill,
                "stroke": stroke,
                "order": order,
            },
        })
        issued_at = issued_at or _string(properties.get("ISSUE_ISO"))
        valid_at = valid_at or _string(properties.get("VALID_ISO"))
        expires_at = expires_at or _string(properties.get("EXPIRE_ISO"))
    if not features:
        raise ValueError("SPC Day 1 outlook contains no recognized categories")
    features.sort(key=lambda item: item["properties"]["order"])
    return {
        "type": "FeatureCollection",
        "features": features,
        "provider": SPC_PROVIDER,
        "status": "ok",
        "issued_at": issued_at,
        "valid_at": valid_at,
        "expires_at": expires_at,
    }


def _string(value: Any) -> str | None:
    return str(value) if value not in (None, "") else None


class Day1OutlookService:
    def __init__(self, client: httpx.Client | None = None) -> None:
        self._client = client or httpx.Client(timeout=UPSTREAM_TIMEOUT_S, follow_redirects=True)
        self._lock = threading.Lock()
        self._cached: tuple[float, dict[str, Any]] | None = None

    def collection(self) -> dict[str, Any]:
        cached = self._cached
        if cached and time.monotonic() - cached[0] < OUTLOOK_TTL_S:
            return cached[1]
        with self._lock:
            cached = self._cached
            if cached and time.monotonic() - cached[0] < OUTLOOK_TTL_S:
                return cached[1]
            try:
                response = self._client.get(
                    SPC_DAY1_OUTLOOK_URL,
                    headers={"User-Agent": os.getenv("NWS_USER_AGENT", DEFAULT_USER_AGENT), "Accept": "application/geo+json"},
                )
                response.raise_for_status()
                collection = normalize_day1_outlook(response.json())
            except Exception as error:
                if cached:
                    # Keep the last forecast visible, but do not refresh its timestamp: the
                    # next request retries SPC rather than pinning stale data for another TTL.
                    return {**cached[1], "status": "stale"}
                raise OverlayUnavailable("SPC Day 1 convective outlook is unavailable") from error
            self._cached = (time.monotonic(), collection)
            return collection


@dataclass(frozen=True)
class CapeFrame:
    frame: str
    observed_at: str
    bounds: list[float]
    provider: str = SPC_PROVIDER
    status: str = "ok"


@dataclass(frozen=True)
class SnowSquallFrame:
    frame: str
    observed_at: str
    bounds: list[float]
    provider: str = SPC_PROVIDER
    status: str = "ok"


@lru_cache(maxsize=1)
def _sector19_transformer() -> Transformer:
    crs = CRS.from_proj4(
        "+proj=lcc +lat_1=35 +lat_2=45 +lat_0=0 +lon_0=-98 "
        "+R=6371000 +units=m +no_defs"
    )
    return Transformer.from_crs("EPSG:4326", crs, always_xy=True)


def _sector19_source_indices(lon: np.ndarray, lat: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    transformer = _sector19_transformer()
    center_x, center_y = transformer.transform(*SPC_SECTOR19_CENTER)
    projected_x, projected_y = transformer.transform(lon, lat)
    finite = np.isfinite(projected_x) & np.isfinite(projected_y)
    cols = np.full(projected_x.shape, -1, dtype=np.intp)
    rows = np.full(projected_y.shape, -1, dtype=np.intp)
    cols[finite] = np.rint(
        SPC_SECTOR19_REFERENCE_PIXEL[0] + (projected_x[finite] - center_x) / SPC_SECTOR19_METRES_PER_PIXEL
    ).astype(np.intp)
    rows[finite] = np.rint(
        SPC_SECTOR19_REFERENCE_PIXEL[1] - (projected_y[finite] - center_y) / SPC_SECTOR19_METRES_PER_PIXEL
    ).astype(np.intp)
    width, height = SPC_SECTOR19_SIZE
    valid = finite & (cols >= 0) & (cols < width) & (rows >= 0) & (rows < height)
    return cols, rows, valid


def _decode_cape_contours(raw: bytes) -> np.ndarray:
    """Keep SPC's labeled red MLCAPE contours and discard its baked-in map/CIN layers."""
    image = Image.open(io.BytesIO(raw)).convert("RGBA")
    if image.size != SPC_SECTOR19_SIZE:
        raise ValueError(f"SPC MLCAPE image dimensions changed from {SPC_SECTOR19_SIZE} to {image.size}")
    rgba = np.asarray(image, dtype=np.uint8)
    red = rgba[:, :, 0].astype(np.int16)
    green = rgba[:, :, 1].astype(np.int16)
    blue = rgba[:, :, 2].astype(np.int16)
    visible = (rgba[:, :, 3] > 0) & ((red - green) >= 90) & ((red - blue) >= 90)
    contours = np.zeros_like(rgba)
    contours[visible, :3] = rgba[visible, :3]
    contours[visible, 3] = 255
    contours.flags.writeable = False
    return contours


def _decode_snsq(raw: bytes) -> np.ndarray:
    """Keep SPC's filled snow-squall-risk pixels and discard its baked-in state/county lines."""
    image = Image.open(io.BytesIO(raw)).convert("RGBA")
    if image.size != SPC_SECTOR19_SIZE:
        raise ValueError(f"SPC snow squall parameter image dimensions changed from {SPC_SECTOR19_SIZE} to {image.size}")
    rgba = np.asarray(image, dtype=np.uint8)
    red = rgba[:, :, 0].astype(np.int16)
    green = rgba[:, :, 1].astype(np.int16)
    blue = rgba[:, :, 2].astype(np.int16)
    saturation = np.maximum(np.maximum(red, green), blue) - np.minimum(np.minimum(red, green), blue)
    # The map's baked-in state/county outlines are drawn in near-neutral grays; every
    # filled risk category is a strongly saturated blue, cyan, purple or magenta.
    visible = (rgba[:, :, 3] > 0) & (saturation > 20)
    filled = np.zeros_like(rgba)
    filled[visible, :3] = rgba[visible, :3]
    filled[visible, 3] = 255
    filled.flags.writeable = False
    return filled


class _Sector19RasterService:
    """Shared mechanics for a live SPC sector-19 mesoanalysis raster: fetch the current
    GIF, decode it once, cache it by content hash, and serve reprojected XYZ tiles from
    that cache. Subclasses fix the upstream URL, decode function and frame type; the
    cartography (reprojection into source pixels) is identical across every product."""

    #: One bounded lock table shared by every sector-19 raster service (mirrors radar.py's
    #: single global LOCK_TABLE_SIZE cap). Keys are prefixed with `cache_prefix` so distinct
    #: overlays never serialize on the same key.
    _locks: OrderedDict[tuple, threading.Lock] = OrderedDict()
    _locks_guard = threading.Lock()

    cache_prefix: str
    product_label: str
    source_url: str
    ttl_s: float
    max_zoom: int
    frame_id_length: int
    cache_version: str
    bounds: list[float]

    def __init__(self, cache: Cache, client: httpx.Client | None = None) -> None:
        self.cache = cache
        self._client = client or httpx.Client(timeout=UPSTREAM_TIMEOUT_S, follow_redirects=True)
        self._latest: tuple[float, Any] | None = None
        self._memory_image: tuple[str, np.ndarray] | None = None
        self._memory_guard = threading.Lock()

    def _decode(self, raw: bytes) -> np.ndarray:
        raise NotImplementedError

    def _make_frame(self, frame_id: str, observed_at: str) -> Any:
        raise NotImplementedError

    def _lock(self, key: tuple) -> threading.Lock:
        key = (self.cache_prefix, *key)
        with self._locks_guard:
            lock = self._locks.pop(key, None) or threading.Lock()
            self._locks[key] = lock
            while len(self._locks) > LOCK_TABLE_SIZE:
                self._locks.popitem(last=False)
            return lock

    def latest(self) -> Any:
        cached = self._latest
        if cached and time.monotonic() - cached[0] < self.ttl_s:
            return cached[1]
        with self._lock(("latest",)):
            cached = self._latest
            if cached and time.monotonic() - cached[0] < self.ttl_s:
                return cached[1]
            try:
                response = self._client.get(
                    self.source_url,
                    headers={"User-Agent": os.getenv("NWS_USER_AGENT", DEFAULT_USER_AGENT), "Accept": "image/gif"},
                )
                response.raise_for_status()
                raw = response.content
                image = self._decode(raw)
                frame_id = hashlib.sha256(raw).hexdigest()[: self.frame_id_length]
                observed_at = _http_date(response.headers.get("last-modified"))
                frame = self._make_frame(frame_id, observed_at)
            except Exception as error:
                if cached:
                    return replace(cached[1], status="stale")
                raise OverlayUnavailable(f"SPC {self.product_label} is unavailable") from error
            try:
                self.cache.put(f"{self.cache_prefix}/{frame_id}/source.gif", raw, "image/gif")
            except Exception as error:
                if cached:
                    return replace(cached[1], status="stale")
                raise OverlayUnavailable(f"The {self.product_label} cache is unavailable") from error
            with self._memory_guard:
                self._memory_image = (frame_id, image)
            self._latest = (time.monotonic(), frame)
            return frame

    def _image(self, frame: str) -> np.ndarray:
        with self._memory_guard:
            if self._memory_image and self._memory_image[0] == frame:
                return self._memory_image[1]
        try:
            raw = self.cache.get(f"{self.cache_prefix}/{frame}/source.gif")
        except Exception as error:
            raise OverlayUnavailable(f"The {self.product_label} cache is unavailable") from error
        if raw is None:
            raise RasterFrameExpired(f"This {self.product_label} frame has expired")
        try:
            image = self._decode(raw)
        except (OSError, ValueError) as error:
            raise OverlayUnavailable(f"The cached {self.product_label} cannot be decoded") from error
        with self._memory_guard:
            self._memory_image = (frame, image)
        return image

    def tile(self, frame: str, z: int, x: int, y: int) -> bytes:
        if len(frame) != self.frame_id_length or any(character not in "0123456789abcdef" for character in frame):
            raise LookupError(f"Unknown {self.product_label} frame")
        if z < 0 or z > self.max_zoom or x < 0 or y < 0 or x >= 2**z or y >= 2**z:
            raise LookupError(f"{self.product_label} tile is outside the supported map grid")
        key = f"{self.cache_prefix}/{frame}/derived-{self.cache_version}/{z}/{x}/{y}.png"
        try:
            cached = self.cache.get(key)
        except Exception as error:
            raise OverlayUnavailable(f"The {self.product_label} tile cache is unavailable") from error
        if cached:
            return cached
        with self._lock(("tile", frame, z, x, y)):
            try:
                cached = self.cache.get(key)
            except Exception as error:
                raise OverlayUnavailable(f"The {self.product_label} tile cache is unavailable") from error
            if cached:
                return cached
            result = self._render(frame, z, x, y)
            try:
                self.cache.put(key, result, "image/png")
            except Exception as error:
                raise OverlayUnavailable(f"The {self.product_label} tile cache is unavailable") from error
            return result

    def _render(self, frame: str, z: int, x: int, y: int) -> bytes:
        source = self._image(frame)
        positions = (np.arange(TILE) + 0.5) / TILE
        lon = (x + positions) / 2**z * 360 - 180
        world_y = (y + positions) / 2**z
        lat = np.degrees(np.arctan(np.sinh(np.pi * (1 - 2 * world_y))))
        lon_grid, lat_grid = np.meshgrid(lon, lat)
        cols, rows, valid = _sector19_source_indices(lon_grid, lat_grid)
        rgba = np.zeros((TILE, TILE, 4), dtype=np.uint8)
        rgba[valid] = source[rows[valid], cols[valid]]
        output = io.BytesIO()
        Image.fromarray(rgba, "RGBA").save(output, "PNG")
        return output.getvalue()


class CapeService(_Sector19RasterService):
    cache_prefix = "cape"
    product_label = "CAPE analysis"
    source_url = SPC_MLCAPE_URL
    ttl_s = CAPE_TTL_S
    max_zoom = CAPE_MAX_ZOOM
    frame_id_length = CAPE_FRAME_ID_LENGTH
    cache_version = CAPE_CACHE_VERSION
    bounds = SECTOR19_BOUNDS

    def _decode(self, raw: bytes) -> np.ndarray:
        return _decode_cape_contours(raw)

    def _make_frame(self, frame_id: str, observed_at: str) -> CapeFrame:
        return CapeFrame(frame_id, observed_at, list(self.bounds))


class SnowSquallService(_Sector19RasterService):
    cache_prefix = "snowsquall"
    product_label = "snow squall parameter analysis"
    source_url = SPC_SNSQ_URL
    ttl_s = SNSQ_TTL_S
    max_zoom = SNSQ_MAX_ZOOM
    frame_id_length = SNSQ_FRAME_ID_LENGTH
    cache_version = SNSQ_CACHE_VERSION
    bounds = SECTOR19_BOUNDS

    def _decode(self, raw: bytes) -> np.ndarray:
        return _decode_snsq(raw)

    def _make_frame(self, frame_id: str, observed_at: str) -> SnowSquallFrame:
        return SnowSquallFrame(frame_id, observed_at, list(self.bounds))


def _http_date(value: str | None) -> str:
    if not value:
        return ""
    try:
        return parsedate_to_datetime(value).isoformat()
    except (TypeError, ValueError, OverflowError):
        return ""


# --- Active Mesoscale Discussions ---------------------------------------------------
#
# SPC publishes no GeoJSON feed for active MDs. `ActiveMD.kmz` is a KML *index*: a folder
# of NetworkLinks, one per active discussion, each pointing at that discussion's own
# `MDnnnn.kmz` (built for Google Earth's live-refresh mechanic, not for direct rendering).
# The polygon and discussion text live only in the per-MD file, so ingestion is a real
# fan-out: fetch the index, then fetch every linked MD concurrently.

_KML_NS = "{http://www.opengis.net/kml/2.2}"

_MD_FIELD_PATTERNS: dict[str, re.Pattern[str]] = {
    "number": re.compile(r"Mesoscale Discussion\s+(\d+)"),
    "issued": re.compile(r"Issued:\s*(.+)"),
    "areas": re.compile(r"Areas affected\.\.\.(.+)"),
    "concerning": re.compile(r"Concerning\.\.\.(.+)"),
    "valid": re.compile(r"Valid\s+(.+)"),
    "url": re.compile(r"Visit\s+(\S+)\s+for more info"),
}


def _kml_root(raw_kmz: bytes) -> ET.Element:
    with zipfile.ZipFile(io.BytesIO(raw_kmz)) as archive:
        kml_name = next(name for name in archive.namelist() if name.lower().endswith(".kml"))
        return ET.fromstring(archive.read(kml_name))


def _parse_md_index(raw_kmz: bytes) -> list[str]:
    """Return each active Mesoscale Discussion's detail-KMZ URL from SPC's index KMZ."""
    root = _kml_root(raw_kmz)
    hrefs: list[str] = []
    for link in root.iter(f"{_KML_NS}NetworkLink"):
        href = link.find(f"{_KML_NS}Link/{_KML_NS}href")
        if href is not None and href.text and href.text.strip():
            hrefs.append(href.text.strip())
    return hrefs


def normalize_mesoscale_discussion(raw_kmz: bytes) -> dict[str, Any] | None:
    """Reduce one SPC MDnnnn.kmz to a GeoJSON feature, or None if it has no usable polygon."""
    root = _kml_root(raw_kmz)
    document = root.find(f"{_KML_NS}Document")
    if document is None:
        return None
    description = document.findtext(f"{_KML_NS}description") or ""
    fields: dict[str, str] = {}
    # SPC soft-wraps long fields onto a bare newline instead of another <br />, so a single
    # logical line can span several physical lines; split on both to recover each field.
    for line in re.split(r"<br\s*/?>|\r?\n", description):
        line = line.strip()
        if not line:
            continue
        for key, pattern in _MD_FIELD_PATTERNS.items():
            if key in fields:
                continue
            match = pattern.match(line)
            if match:
                fields[key] = match.group(1).strip()
                break
    coordinates = document.find(
        f".//{_KML_NS}Polygon/{_KML_NS}outerBoundaryIs/{_KML_NS}LinearRing/{_KML_NS}coordinates"
    )
    ring: list[list[float]] = []
    if coordinates is not None and coordinates.text:
        for token in coordinates.text.split():
            parts = token.split(",")
            if len(parts) >= 2:
                ring.append([float(parts[0]), float(parts[1])])
    if len(ring) < 4 or "number" not in fields:
        return None
    return {
        "type": "Feature",
        "geometry": {"type": "Polygon", "coordinates": [ring]},
        "properties": {
            "number": fields["number"],
            "issued": fields.get("issued"),
            "areas": fields.get("areas"),
            "concerning": fields.get("concerning"),
            "valid": fields.get("valid"),
            "url": fields.get("url"),
        },
    }


class MesoscaleDiscussionService:
    def __init__(self, client: httpx.Client | None = None) -> None:
        self._client = client or httpx.Client(timeout=UPSTREAM_TIMEOUT_S, follow_redirects=True)
        self._lock = threading.Lock()
        self._cached: tuple[float, dict[str, Any]] | None = None

    def _headers(self) -> dict[str, str]:
        return {
            "User-Agent": os.getenv("NWS_USER_AGENT", DEFAULT_USER_AGENT),
            "Accept": "application/vnd.google-earth.kmz",
        }

    def _fetch(self, url: str) -> bytes:
        response = self._client.get(url, headers=self._headers())
        response.raise_for_status()
        return response.content

    def collection(self) -> dict[str, Any]:
        cached = self._cached
        if cached and time.monotonic() - cached[0] < MESOSCALE_DISCUSSION_TTL_S:
            return cached[1]
        with self._lock:
            cached = self._cached
            if cached and time.monotonic() - cached[0] < MESOSCALE_DISCUSSION_TTL_S:
                return cached[1]
            return self._refresh()

    def _refresh(self) -> dict[str, Any]:
        try:
            hrefs = _parse_md_index(self._fetch(SPC_MD_INDEX_URL))
        except Exception as error:
            if self._cached:
                return {**self._cached[1], "status": "stale"}
            raise OverlayUnavailable("SPC active mesoscale discussions are unavailable") from error

        features: list[dict[str, Any]] = []
        if hrefs:
            # Bound parallelism the same way alerts.py fans out NWS watch-zone lookups:
            # prompt for the usual handful of active MDs without opening dozens of sockets.
            with ThreadPoolExecutor(max_workers=min(MESOSCALE_DISCUSSION_WORKERS, len(hrefs)), thread_name_prefix="spc-md") as executor:
                futures = {executor.submit(self._load_one, href): href for href in hrefs}
                for future in as_completed(futures):
                    try:
                        feature = future.result()
                    except Exception:
                        continue
                    if feature:
                        features.append(feature)
        features.sort(key=lambda feature: int(feature["properties"]["number"]))
        collection = {"type": "FeatureCollection", "features": features, "provider": SPC_PROVIDER, "status": "ok"}
        self._cached = (time.monotonic(), collection)
        return collection

    def _load_one(self, href: str) -> dict[str, Any] | None:
        return normalize_mesoscale_discussion(self._fetch(href))
