from __future__ import annotations

import io
import logging
import re
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from functools import lru_cache

import fsspec
import numpy as np
import xarray as xr
from PIL import Image
from pyproj import CRS, Transformer

from .cache import Cache
from .goes_geocolor import ir_grayscale
from .radar import LOCK_TABLE_SIZE, TILE

SOURCE_BUCKETS = {"east": "noaa-goes19", "west": "noaa-goes18"}
#: Hard cutover longitude between GOES-East and GOES-West full-disk coverage. Evaluated
#: per output pixel (not per tile), so a tile straddling this meridian legitimately
#: renders half from each satellite.
SEAM_LON_DEG = -105.0
#: Single-band Clean IR (channel 13) products. The multi-band MCMIP files hold all 16
#: channels (~367 MB for Full Disk vs ~24 MB here) and we only ever read channel 13.
SECTOR_PRODUCTS = {"full-disk": "ABI-L2-CMIPF", "conus": "ABI-L2-CMIPC"}
#: Nominal scan cadence per sector, surfaced to clients so they can judge data age.
SECTOR_CADENCE_S = {"full-disk": 600, "conus": 300}
LATEST_LOOKUP_TTL_S = 60.0
PREFETCH_INTERVAL_S = 45.0

#: Coarse client-facing bounds, only used for an initial map fit — not tile geometry.
FULL_DISK_BOUNDS = [-180.0, -81.0, 180.0, 81.0]
CONUS_BOUNDS = [-135.0, 10.0, -60.0, 55.0]

_SCAN_TOKEN_RE = re.compile(r"_s(\d{14})")
_CHANNEL_13_RE = re.compile(r"C13_G")
_FRAME_ID_RE = re.compile(r"([ew])(\d{14})")


log = logging.getLogger(__name__)


class FrameExpired(LookupError):
    """The cached scan backing this GOES frame is gone; the client must reload."""


@dataclass
class GoesFrame:
    sector: str
    frame: str
    observed_at: str
    bounds: list[float]
    #: side -> S3 path. Empty once a frame is reconstructed purely from cached grids
    #: (see `GoesService.resolve_frame`) — at that point every grid is already on disk
    #: and the source path is never needed again.
    sources: dict[str, str] = field(default_factory=dict)
    #: side -> scan-start token, the piece of `frame` identifying that side's grid cache.
    tokens: dict[str, str] = field(default_factory=dict)


def _scan_token(path: str) -> str | None:
    match = _SCAN_TOKEN_RE.search(path)
    return match.group(1) if match else None


def _parse_scan_time(token: str) -> datetime | None:
    try:
        return datetime.strptime(token[:13], "%Y%j%H%M%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _frame_id(sides: tuple[str, ...], tokens: dict[str, str]) -> str:
    return "".join(f"{side[0]}{tokens[side]}" for side in sides if side in tokens)


def _parse_frame_id(frame_id: str) -> dict[str, str]:
    sides = {"e": "east", "w": "west"}
    return {sides[letter]: token for letter, token in _FRAME_ID_RE.findall(frame_id)}


@lru_cache(maxsize=8)
def _geos_transformer(height: float, semi_major: float, semi_minor: float, lon_origin: float) -> Transformer:
    crs = CRS.from_proj4(f"+proj=geos +h={height} +a={semi_major} +b={semi_minor} +lon_0={lon_origin} +sweep=x +units=m +no_defs")
    return Transformer.from_crs("EPSG:4326", crs, always_xy=True)


def _grid_from_dataset(dataset: xr.Dataset) -> tuple[np.ndarray, tuple[float, ...]]:
    """Extract Band 13 grayscale plus this file's own fixed-grid geometry.

    Read per-file rather than hardcoded: GOES-18/19's nominal orbital positions differ
    from older textbook constants, and a wrong `perspective_point_height` or `lon_0`
    silently misplaces every pixel.
    """
    proj = dataset["goes_imager_projection"].attrs
    height = float(proj["perspective_point_height"])
    semi_major = float(proj["semi_major_axis"])
    semi_minor = float(proj["semi_minor_axis"])
    lon_origin = float(proj["longitude_of_projection_origin"])
    x = np.asarray(dataset["x"].values, dtype=np.float64)
    y = np.asarray(dataset["y"].values, dtype=np.float64)
    gray = ir_grayscale(dataset)
    geometry = (height, semi_major, semi_minor, lon_origin, float(x[0]), float(x[1] - x[0]), float(y[0]), float(y[1] - y[0]))
    return gray, geometry


class GoesService:
    _locks: OrderedDict[tuple, threading.Lock] = OrderedDict()
    _locks_guard = threading.Lock()

    def __init__(self, cache: Cache) -> None:
        self.cache = cache
        self.fs = fsspec.filesystem("s3", anon=True)
        self._latest: dict[str, tuple[float, GoesFrame]] = {}
        #: Newest frame whose grids are all cached; set only by the prefetch thread.
        self._ready: dict[str, GoesFrame] = {}
        #: sector -> True while a newer scan exists upstream than the one being served.
        self._pending: dict[str, bool] = {}
        self._prefetcher: threading.Thread | None = None

    def _lock(self, key: tuple) -> threading.Lock:
        with self._locks_guard:
            lock = self._locks.pop(key, None) or threading.Lock()
            self._locks[key] = lock
            while len(self._locks) > LOCK_TABLE_SIZE:
                self._locks.popitem(last=False)
            return lock

    def source_available(self) -> bool | None:
        now = datetime.now(timezone.utc)
        missing = 0
        for bucket in SOURCE_BUCKETS.values():
            try:
                self.fs.ls(f"{bucket}/{SECTOR_PRODUCTS['conus']}/{now:%Y}/{now.timetuple().tm_yday:03d}/{now:%H}/", detail=False, refresh=True)
                return True
            except FileNotFoundError:
                missing += 1
            except Exception:
                return None
        return False if missing == len(SOURCE_BUCKETS) else None

    def latest(self, sector: str) -> GoesFrame:
        """The frame to serve. With the prefetcher running that is the newest frame that
        is already fully cached, so a client never waits on a multi-megabyte download."""
        if sector not in SECTOR_PRODUCTS:
            raise LookupError("Unknown GOES sector")
        ready = self._ready.get(sector)
        if ready is not None:
            return ready
        return self._discover_cached(sector)

    def newer_scan_pending(self, sector: str) -> bool:
        return self._pending.get(sector, False)

    def _discover_cached(self, sector: str) -> GoesFrame:
        cached = self._latest.get(sector)
        if cached and time.monotonic() - cached[0] < LATEST_LOOKUP_TTL_S:
            return cached[1]
        result = self._discover(sector)
        self._latest[sector] = (time.monotonic(), result)
        return result

    def _discover(self, sector: str) -> GoesFrame:
        product = SECTOR_PRODUCTS[sector]
        sides = ("east",) if sector == "conus" else ("east", "west")
        now = datetime.now(timezone.utc)
        sources: dict[str, str] = {}
        tokens: dict[str, str] = {}
        observed_at = ""
        for side in sides:
            bucket = SOURCE_BUCKETS[side]
            for hour in (now, now - timedelta(hours=1)):
                prefix = f"{bucket}/{product}/{hour:%Y}/{hour.timetuple().tm_yday:03d}/{hour:%H}/"
                try:
                    files = self.fs.ls(prefix, detail=True, refresh=True)
                except FileNotFoundError:
                    continue
                # The single-band product publishes one file per channel in the same prefix.
                item = max((entry for entry in files if "LastModified" in entry and _CHANNEL_13_RE.search(entry["name"])),
                           key=lambda entry: entry["LastModified"], default=None)
                if not item:
                    continue
                token = _scan_token(item["name"])
                if token is None:
                    continue
                sources[side] = item["name"]
                tokens[side] = token
                scan_time = _parse_scan_time(token)
                if scan_time and scan_time.isoformat() > observed_at:
                    observed_at = scan_time.isoformat()
                break
        if not sources:
            raise LookupError("No recent GOES imagery is available")
        bounds = list(CONUS_BOUNDS if sector == "conus" else FULL_DISK_BOUNDS)
        return GoesFrame(sector, _frame_id(sides, tokens), observed_at, bounds, sources, tokens)

    def start_prefetch(self) -> None:
        """Start the background thread that keeps the newest scan's grids cached."""
        if self._prefetcher is not None:
            return
        self._prefetcher = threading.Thread(target=self._prefetch_loop, name="goes-prefetch", daemon=True)
        self._prefetcher.start()

    def _prefetch_loop(self) -> None:
        while True:
            for sector in SECTOR_PRODUCTS:
                try:
                    self.prefetch(sector)
                except Exception:
                    log.exception("GOES prefetch failed for %s", sector)
            time.sleep(PREFETCH_INTERVAL_S)

    def prefetch(self, sector: str) -> None:
        """Download and decode the newest scan for `sector`, then publish it as ready."""
        found = self._discover(sector)
        ready = self._ready.get(sector)
        if ready is not None and ready.frame == found.frame:
            self._pending[sector] = False
            return
        self._pending[sector] = ready is not None
        with ThreadPoolExecutor(max_workers=len(found.tokens)) as pool:
            futures = [pool.submit(self._side_grid, sector, side, token, found.sources.get(side))
                       for side, token in found.tokens.items()]
            for future in futures:
                future.result()
        self._ready[sector] = found
        self._pending[sector] = False

    def resolve_frame(self, sector: str, frame_id: str) -> GoesFrame | None:
        """Rebuild a frame descriptor for an id that `latest()` no longer returns.

        Valid only if every side's grid this frame needs is still cached — that grid,
        not the source S3 path, is all `tile()` actually needs at this point.
        """
        tokens = _parse_frame_id(frame_id)
        if not tokens:
            return None
        for side, token in tokens.items():
            if not self.cache.get(f"goes/{sector}/{side}/{token}/grid.npz"):
                return None
        bounds = list(CONUS_BOUNDS if sector == "conus" else FULL_DISK_BOUNDS)
        return GoesFrame(sector, frame_id, "", bounds, {}, tokens)

    def _side_grid(self, sector: str, side: str, token: str, path: str | None) -> tuple[np.ndarray, tuple[float, ...]]:
        key = f"goes/{sector}/{side}/{token}/grid.npz"
        cached = self.cache.get(key)
        if cached:
            return _decode_grid(cached)
        with self._lock(("grid", sector, side, token)):
            cached = self.cache.get(key)
            if cached:
                return _decode_grid(cached)
            if path is None:
                raise FrameExpired("This GOES frame has expired")
            try:
                raw = self.fs.open(path, "rb").read()
            except FileNotFoundError as error:
                raise FrameExpired("This GOES frame has expired") from error
            with xr.open_dataset(io.BytesIO(raw), engine="h5netcdf") as dataset:
                gray, geometry = _grid_from_dataset(dataset.load())
            encoded = io.BytesIO()
            np.savez_compressed(encoded, values=gray, geometry=np.asarray(geometry, dtype=np.float64))
            self.cache.put(key, encoded.getvalue(), "application/octet-stream")
            return gray, geometry

    def tile(self, current: GoesFrame, z: int, x: int, y: int) -> bytes:
        key = f"goes/{current.sector}/{current.frame}/{z}/{x}/{y}.png"
        cached = self.cache.get(key)
        if cached:
            return cached
        with self._lock(("tile", current.sector, current.frame, z, x, y)):
            cached = self.cache.get(key)
            if cached:
                return cached
            png = self._render(current, z, x, y)
            self.cache.put(key, png, "image/png")
            return png

    def _render(self, current: GoesFrame, z: int, x: int, y: int) -> bytes:
        px = (np.arange(TILE) + .5) / TILE
        world_x = (x + px) / 2**z
        lon = world_x * 360 - 180
        world_y = (y + px) / 2**z
        lat = np.degrees(np.arctan(np.sinh(np.pi * (1 - 2 * world_y))))
        lon_grid, lat_grid = np.meshgrid(lon, lat)

        sampled = np.zeros((TILE, TILE), dtype=np.uint8)
        for side, token in current.tokens.items():
            if current.sector == "full-disk" and len(current.tokens) > 1:
                mask = (lon_grid >= SEAM_LON_DEG) if side == "east" else (lon_grid < SEAM_LON_DEG)
            else:
                mask = np.ones_like(lon_grid, dtype=bool)
            if not mask.any():
                continue
            gray, geometry = self._side_grid(current.sector, side, token, current.sources.get(side))
            height, semi_major, semi_minor, lon_origin, x0, dx, y0, dy = geometry
            transformer = _geos_transformer(height, semi_major, semi_minor, lon_origin)
            proj_x, proj_y = transformer.transform(lon_grid[mask], lat_grid[mask])
            # A point outside this satellite's visible disk projects to NaN/inf, not an
            # out-of-range number — cast only where finite so that never becomes a stray
            # in-bounds index.
            finite = np.isfinite(proj_x) & np.isfinite(proj_y)
            cols = np.full(proj_x.shape, -1, dtype=int)
            rows = np.full(proj_y.shape, -1, dtype=int)
            cols[finite] = np.rint((proj_x[finite] / height - x0) / dx)
            rows[finite] = np.rint((proj_y[finite] / height - y0) / dy)
            valid = (cols >= 0) & (cols < gray.shape[1]) & (rows >= 0) & (rows < gray.shape[0])
            values = np.zeros(cols.shape, dtype=np.uint8)
            values[valid] = gray[rows[valid], cols[valid]]
            sampled[mask] = values

        rgba = np.zeros((TILE, TILE, 4), dtype=np.uint8)
        visible = sampled > 0
        rgba[visible, :3] = sampled[visible, None]
        rgba[visible, 3] = 255
        output = io.BytesIO()
        Image.fromarray(rgba, "RGBA").save(output, "PNG")
        return output.getvalue()


def _decode_grid(blob: bytes) -> tuple[np.ndarray, tuple[float, ...]]:
    with np.load(io.BytesIO(blob)) as saved:
        return saved["values"], tuple(float(v) for v in saved["geometry"])
