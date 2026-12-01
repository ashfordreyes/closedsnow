from __future__ import annotations

import gzip
import io
import struct
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import fsspec
import numpy as np
from PIL import Image

from .cache import Cache
from .radar import LOCK_TABLE_SIZE, PRODUCTS, TILE, _pool, _quantize, _value_range

SOURCE_BUCKET = "noaa-mrms-pds"
SOURCE_PREFIX = "CONUS/MergedReflectivityQCComposite_00.50"
LATEST_LOOKUP_TTL_S = 60.0
# This MRMS product uses a stable CONUS grid. Keep its tiny metadata separate from the
# 24.5-million-cell raster so polling /latest never downloads or expands the raster.
MRMS_WIDTH = 7000
MRMS_HEIGHT = 3500
MRMS_GEOMETRY = (54.995, -129.995, 0.01, 0.01)  # north latitude, west longitude, dx, dy
MRMS_BOUNDS = [
    MRMS_GEOMETRY[1],
    MRMS_GEOMETRY[0] - MRMS_GEOMETRY[3] * (MRMS_HEIGHT - 1),
    MRMS_GEOMETRY[1] + MRMS_GEOMETRY[2] * (MRMS_WIDTH - 1),
    MRMS_GEOMETRY[0],
]


class FrameExpired(LookupError):
    pass


@dataclass
class CompositeFrame:
    frame: str
    observed_at: str
    bounds: list[float]
    path: str


class CompositeService:
    _locks: OrderedDict[tuple, threading.Lock] = OrderedDict()
    _locks_guard = threading.Lock()

    def __init__(self, cache: Cache) -> None:
        self.cache = cache
        self.fs = fsspec.filesystem("s3", anon=True)
        self._latest: tuple[float, CompositeFrame] | None = None
        # Cloud Run is capped at one instance. Holding its current ~24.5 MB uint8 grid
        # prevents every visible map tile from downloading and inflating grid.npz again.
        self._memory_grid: tuple[str, np.ndarray, tuple[float, float, float, float]] | None = None
        self._memory_grid_guard = threading.Lock()

    def _lock(self, key: tuple) -> threading.Lock:
        with self._locks_guard:
            lock = self._locks.pop(key, None) or threading.Lock()
            self._locks[key] = lock
            while len(self._locks) > LOCK_TABLE_SIZE:
                self._locks.popitem(last=False)
            return lock

    def latest(self) -> CompositeFrame:
        if self._latest and time.monotonic() - self._latest[0] < LATEST_LOOKUP_TTL_S:
            return self._latest[1]
        today = datetime.now(timezone.utc).date()
        for day in (today, today - timedelta(days=1)):
            try:
                entries = self.fs.ls(f"{SOURCE_BUCKET}/{SOURCE_PREFIX}/{day:%Y%m%d}/", detail=True, refresh=True)
            except FileNotFoundError:
                continue
            files = [e for e in entries if e["name"].endswith(".grib2.gz")]
            if files:
                item = max(files, key=lambda e: e.get("LastModified", ""))
                name = item["name"]
                frame = name.rsplit("/", 1)[-1].removesuffix(".grib2.gz")
                # Timestamp format is stable in the upstream filename; it is metadata only.
                stamp = frame.rsplit("_", 1)[-1]
                observed = datetime.strptime(stamp, "%Y%m%d-%H%M%S").replace(tzinfo=timezone.utc).isoformat()
                result = CompositeFrame(frame, observed, list(MRMS_BOUNDS), name)
                self._latest = (time.monotonic(), result)
                return result
        raise LookupError("No recent MRMS composite is available")

    def _grid_from_memory(self, frame: str) -> tuple[np.ndarray, tuple[float, float, float, float]] | None:
        with self._memory_grid_guard:
            if self._memory_grid and self._memory_grid[0] == frame:
                return self._memory_grid[1], self._memory_grid[2]
        return None

    def _remember_grid(self, frame: str, values: np.ndarray, geometry: tuple[float, float, float, float]) -> tuple[np.ndarray, tuple[float, float, float, float]]:
        values.flags.writeable = False
        with self._memory_grid_guard:
            self._memory_grid = (frame, values, geometry)
        return values, geometry

    def _grid(self, frame: CompositeFrame) -> tuple[np.ndarray, tuple[float, float, float, float]]:
        memory = self._grid_from_memory(frame.frame)
        if memory:
            return memory
        key = f"composite/{frame.frame}/grid.npz"
        blob = self.cache.get(key)
        if blob:
            with np.load(io.BytesIO(blob)) as saved:
                values = saved["values"]
                geometry = tuple(float(v) for v in saved["geometry"])
            return self._remember_grid(frame.frame, values, geometry)
        with self._lock(("grid", frame.frame)):
            memory = self._grid_from_memory(frame.frame)
            if memory:
                return memory
            blob = self.cache.get(key)
            if blob:
                with np.load(io.BytesIO(blob)) as saved:
                    values = saved["values"]
                    geometry = tuple(float(v) for v in saved["geometry"])
                return self._remember_grid(frame.frame, values, geometry)
            try:
                raw = self.fs.open(frame.path, "rb").read()
            except FileNotFoundError as error:
                raise FrameExpired("This composite frame has expired") from error
            values, geometry = decode_grib2(raw)
            low, high = _value_range(PRODUCTS["reflectivity"])
            quantized = _quantize(values, low, high)
            encoded = io.BytesIO()
            np.savez_compressed(encoded, values=quantized, geometry=np.asarray(geometry, dtype=np.float64))
            self.cache.put(key, encoded.getvalue(), "application/octet-stream")
            return self._remember_grid(frame.frame, quantized, geometry)

    def tile(self, frame: CompositeFrame, z: int, x: int, y: int) -> bytes:
        key = f"composite/{frame.frame}/{z}/{x}/{y}.png"
        cached = self.cache.get(key)
        if cached:
            return cached
        with self._lock(("tile", frame.frame, z, x, y)):
            cached = self.cache.get(key)
            if cached:
                return cached
            values, (lat0, lon0, di, dj) = self._grid(frame)
            factor = max(1, min(4, round(360 / (TILE * 2**z * di))))
            size = TILE * factor
            px = (np.arange(size) + .5) / size
            world_x = (x + px) / 2**z
            lon = world_x * 360 - 180
            world_y = (y + px) / 2**z
            lat = np.degrees(np.arctan(np.sinh(np.pi * (1 - 2 * world_y))))
            cols = np.rint((lon - lon0) / di).astype(int)
            rows = np.rint((lat0 - lat) / dj).astype(int)
            sampled = np.full((size, size), np.nan, dtype=np.float32)
            okx = (cols >= 0) & (cols < values.shape[1]); oky = (rows >= 0) & (rows < values.shape[0])
            valid = oky[:, None] & okx[None, :]
            # Quantized values are decoded only for the tile; the cached frame remains 24.5MB.
            low, high = _value_range(PRODUCTS["reflectivity"])
            source = values[rows.clip(0, values.shape[0]-1)[:, None], cols.clip(0, values.shape[1]-1)[None, :]]
            sampled[valid & (source != 0)] = low + (source[valid & (source != 0)] - 1) * (high - low) / 254
            pooled = _pool(sampled, factor, "max")
            spec = PRODUCTS["reflectivity"]
            rgba = np.zeros((TILE, TILE, 4), dtype=np.uint8)
            visible = np.isfinite(pooled) & (pooled >= spec.breaks[0])
            rgba[visible, :3] = spec.colors[np.digitize(pooled[visible], spec.breaks)]
            rgba[visible, 3] = 255
            output = io.BytesIO(); Image.fromarray(rgba, "RGBA").save(output, "PNG")
            result = output.getvalue(); self.cache.put(key, result, "image/png")
            return result


def decode_grib2(raw: bytes) -> tuple[np.ndarray, tuple[float, float, float, float]]:
    data = gzip.decompress(raw)
    sections: dict[int, bytes] = {}; offset = 16
    while data[offset:offset + 4] != b"7777":
        length = struct.unpack(">I", data[offset:offset + 4])[0]
        if length < 5: raise ValueError("Invalid GRIB2 section length")
        section = data[offset:offset + length]; sections[section[4]] = section; offset += length
    s3, s5, s7 = sections[3], sections[5], sections[7]
    if len(s3) < 72 or len(s5) < 19 or len(s7) < 6: raise ValueError("MRMS GRIB2 section is truncated")
    if struct.unpack(">H", s3[12:14])[0] != 0: raise ValueError("MRMS grid definition template changed")
    if struct.unpack(">H", s5[9:11])[0] != 41: raise ValueError("MRMS data representation template changed")
    if s3[71] != 0: raise ValueError("MRMS grid scanning mode changed")
    ni, nj = struct.unpack(">II", s3[30:38])
    basic_angle, subdivisions = struct.unpack(">II", s3[38:46])
    angle_unit = basic_angle / subdivisions if basic_angle not in (0, 0xFFFFFFFF) and subdivisions not in (0, 0xFFFFFFFF) else 1e-6
    lat0_raw, lon0_raw = struct.unpack(">ii", s3[46:54]); di_raw, dj_raw = struct.unpack(">II", s3[63:71])
    reference = struct.unpack(">f", s5[11:15])[0]; binary = struct.unpack(">h", s5[15:17])[0]; decimal = struct.unpack(">h", s5[17:19])[0]
    image = Image.open(io.BytesIO(s7[5:])); pixels = np.asarray(image, dtype=np.uint16)
    if pixels.shape != (nj, ni): raise ValueError(f"MRMS PNG dimensions {pixels.shape} do not match grid {(nj, ni)}")
    values = (reference + pixels.astype(np.float32) * 2**binary) / 10**decimal
    values[(pixels == 0) | (pixels == 9000)] = np.nan
    lat0 = lat0_raw * angle_unit
    lon0 = ((lon0_raw * angle_unit + 180) % 360) - 180
    return values, (lat0, lon0, di_raw * angle_unit, dj_raw * angle_unit)
