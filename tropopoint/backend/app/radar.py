from __future__ import annotations

import io
import json
import math
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import fsspec
import numpy as np
import xradar as xd
from PIL import Image
from pyproj import Geod

from .cache import Cache
from .stations import STATION_ALTITUDES_M

SOURCE_BUCKET = "unidata-nexrad-level2"
GEOD = Geod(ellps="WGS84")
TILE = 256
MAX_SUPERSAMPLE = 4
#: One station's volume is ~14 sweeps x 5 moments, so a small cache thrashes straight
#: back to the blob store as soon as a user walks the elevation list.
SWEEP_ARRAY_CACHE_SIZE = 48
#: Below the 60s client poll interval, so it absorbs bursts (sweep/product switches,
#: multiple tabs on one station) without meaningfully delaying a genuinely new volume.
LATEST_LOOKUP_TTL_S = 20.0
#: Enough concurrent single-flight keys to cover every sweep/product of several stations
#: being viewed at once, which is all that is ever in flight together.
LOCK_TABLE_SIZE = 512
#: Cap on the /volume endpoint's decimated grid, chosen so a full ~15-sweep volume stays
#: well under 1.5 MB uncompressed.
VOLUME_AZIMUTH_RAYS = 360
VOLUME_RANGE_BINS = 256
#: Same 4/3 effective-earth model as the frontend's `beamHeightM`/`beamPoint`
#: (`frontend/lib/beam.ts`) — the two must never disagree about where a beam sits.
EFFECTIVE_EARTH_RADIUS_M = (4 / 3) * 6_371_000
#: Output raster size for /cross-section.png: wide enough to read as a smooth slice at
#: typical panel widths without the per-request render becoming the long pole.
CROSS_SECTION_RANGE_BINS = 480
CROSS_SECTION_HEIGHT_BINS = 240
#: Cached products derived from a decoded moment must move together when extraction or
#: rendering semantics change. Raw metadata and the original Level II volume deliberately
#: remain outside this namespace so a deploy can rebuild derivatives without downloading
#: the source frame again.
DERIVED_CACHE_VERSION = "v2"


@dataclass
class Product:
    id: str
    field: str
    label: str
    unit: str
    colors: np.ndarray
    breaks: np.ndarray
    #: A real observation below this value is intentionally not painted. ``None`` means
    #: every finite value is visible (important for velocity, where 0 m/s is real data).
    visible_min: float | None = None
    #: How several radar bins landing in one screen pixel collapse to one value.
    #: "max" keeps the strongest echo, "abs" the largest outbound/inbound speed so a
    #: rotation couplet survives downsampling, "min" the lowest correlation because
    #: non-meteorological targets are what low RHOHV is used to find.
    aggregate: str = "max"


PRODUCTS: dict[str, Product] = {
    "reflectivity": Product(
        "reflectivity", "DBZH", "Reflectivity (REF)", "dBZ",
        np.array([
            [205, 245, 255], [154, 225, 255], [92, 196, 255], [0, 160, 255],
            [0, 102, 255], [0, 51, 204], [0, 230, 0], [0, 190, 0],
            [0, 145, 0], [255, 255, 0], [255, 210, 0], [255, 150, 0],
            [255, 70, 0], [230, 0, 0], [180, 0, 0], [255, 0, 255],
            [150, 70, 200], [255, 255, 255], [160, 160, 160],
        ], dtype=np.uint8),
        np.array([-10, -5, 0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55, 60, 65, 70, 75], dtype=float),
        visible_min=-10.0,
    ),
    "velocity": Product(
        "velocity", "VRADH", "Velocity (VEL)", "m/s",
        np.array([
            [0, 45, 55], [0, 70, 65], [0, 90, 65], [0, 110, 60],
            [0, 130, 55], [0, 150, 50], [0, 170, 45], [0, 190, 40],
            [0, 210, 50], [0, 230, 80], [60, 245, 120], [135, 245, 175],
            [225, 225, 225],
            [245, 175, 175], [245, 120, 120], [240, 75, 75], [230, 35, 35],
            [210, 0, 0], [185, 0, 0], [160, 0, 0], [135, 0, 0],
            [115, 0, 0], [95, 0, 25], [105, 0, 80], [145, 0, 145],
        ], dtype=np.uint8),
        np.array([
            -60, -55, -50, -45, -40, -35, -30, -25, -20, -15, -10, -5,
            5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55, 60,
        ], dtype=float),
        aggregate="abs",
    ),
    "spectrum_width": Product(
        "spectrum_width", "WRADH", "Spectrum width (SW)", "m/s",
        np.array([[0, 169, 255], [0, 211, 79], [255, 240, 0], [255, 139, 0], [227, 0, 0], [196, 0, 219]], dtype=np.uint8),
        np.array([2, 4, 6, 8, 10], dtype=float),
    ),
    "differential_reflectivity": Product(
        "differential_reflectivity", "ZDR", "Differential reflectivity (ZDR)", "dB",
        np.array([[0, 169, 255], [0, 211, 79], [255, 240, 0], [255, 139, 0], [227, 0, 0], [196, 0, 219]], dtype=np.uint8),
        np.array([-1, 0.5, 2, 3.5, 5], dtype=float),
    ),
    "correlation_coefficient": Product(
        "correlation_coefficient", "RHOHV", "Correlation coefficient (CC)", "ρhv",
        np.array([[196, 0, 219], [227, 0, 0], [255, 139, 0], [255, 240, 0], [0, 211, 79], [0, 169, 255]], dtype=np.uint8),
        np.array([0.7, 0.8, 0.9, 0.95, 0.99], dtype=float),
        aggregate="min",
    ),
}


@dataclass
class Sweep:
    """One elevation cut. NEXRAD split cuts pair a long-range surveillance scan with a
    shorter Doppler scan at the same elevation, so `mode` is what tells them apart."""

    id: str
    elevation_deg: float
    products: list[str]
    mode: str
    range_max_m: float


@dataclass
class Frame:
    station: str
    frame: str
    observed_at: str
    latitude: float
    longitude: float
    sweeps: list[dict[str, object]]
    #: Defaulted because `_cache_frame` rehydrates via `Frame(**json.loads(cached))`, and
    #: metadata blobs cached before this field existed have no such key.
    altitude_m: float | None = None


def _derived_key(station: str, frame_id: str, *parts: object) -> str:
    """One version boundary for every artifact built from decoded moment values."""
    suffix = "/".join(str(part) for part in parts)
    return f"frames/{station}/{frame_id}/derived/{DERIVED_CACHE_VERSION}/{suffix}"


class FrameExpired(LookupError):
    """The cached Level II volume backing this frame is gone; the client must reload."""


class RadarService:
    def __init__(self, cache: Cache) -> None:
        self.cache = cache
        self.fs = fsspec.filesystem("s3", anon=True)
        self._sweeps: OrderedDict[tuple[str, str, str, str], tuple] = OrderedDict()
        self._latest_lookup: dict[str, tuple[float, str, str]] = {}

    def source_available(self) -> bool | None:
        """Return whether the public NOAA Level II archive can list a current prefix.

        The loader itself discovers volumes through S3 listings.  Bucket metadata is a
        different permission and gave false outage reports in deployments that could
        still load radar data.
        """
        today = datetime.now(timezone.utc).date()
        missing = 0
        for day in (today, today - timedelta(days=1)):
            try:
                self.fs.ls(f"{SOURCE_BUCKET}/{day:%Y/%m/%d}/", detail=False, refresh=True)
                return True
            except FileNotFoundError:
                missing += 1
            except Exception:
                return None
        return False if missing == 2 else None

    #: Single-flight: one lock per expensive key, so a burst of tile requests for a cold
    #: sweep performs one decode instead of one decode per request. Handlers are sync
    #: `def`, so FastAPI runs them on the threadpool and these are real races.
    #:
    #: Process-wide rather than per-instance, because it coordinates work against a shared
    #: cache rather than holding any instance state. Bounded because keys carry frame ids
    #: and would otherwise accumulate an entry per frame forever; evicting a lock that is
    #: still held only risks a duplicate decode, which is exactly what the unlocked code
    #: did, and both writers publish identical bytes.
    _locks: OrderedDict[tuple, threading.Lock] = OrderedDict()
    _locks_guard = threading.Lock()

    def _lock(self, key: tuple) -> threading.Lock:
        with self._locks_guard:
            lock = self._locks.pop(key, None) or threading.Lock()
            self._locks[key] = lock
            while len(self._locks) > LOCK_TABLE_SIZE:
                self._locks.popitem(last=False)
            return lock

    def latest(self, station: str) -> Frame:
        station = station.upper()
        lookup = getattr(self, "_latest_lookup", None)
        if lookup is None:
            lookup = self._latest_lookup = {}
        cached = lookup.get(station)
        if cached and time.monotonic() - cached[0] < LATEST_LOOKUP_TTL_S:
            return self._cache_frame(station, cached[1], cached[2])
        today = datetime.now(timezone.utc).date()
        for day in (today, today - timedelta(days=1)):
            try:
                files = self.fs.ls(f"{SOURCE_BUCKET}/{day:%Y/%m/%d}/{station}", detail=True, refresh=True)
            except FileNotFoundError:
                continue
            volume = max((item for item in files if "LastModified" in item and not item["name"].endswith("_MDM")), key=lambda item: item["LastModified"], default=None)
            if volume:
                path = volume["name"]
                frame_id = path.rsplit("/", 1)[-1]
                lookup[station] = (time.monotonic(), frame_id, path)
                return self._cache_frame(station, frame_id, path)
        raise LookupError("No recent radar volume is available for this station")

    def _cache_frame(self, station: str, frame_id: str, path: str) -> Frame:
        key = f"frames/{station}/{frame_id}/metadata.json"
        cached = self.cache.get(key)
        if cached:
            return Frame(**json.loads(cached))
        with self._lock(("frame", station, frame_id)):
            # Re-check inside the lock: whoever won the race has already published the
            # metadata, and the losers must read it rather than repeat the download.
            cached = self.cache.get(key)
            if cached:
                return Frame(**json.loads(cached))
            return self._build_frame(station, frame_id, path, key)

    def _build_frame(self, station: str, frame_id: str, path: str, key: str) -> Frame:
        volume = self.fs.open(path, "rb").read()
        tree = _decode(volume)
        sweeps: list[dict[str, object]] = []
        for name, node in tree.match("sweep_*").items():
            dataset = node.to_dataset(inherit="all_coords")
            products = [product.id for product in PRODUCTS.values() if product.field in dataset]
            if products:
                sweeps.append(Sweep(
                    name.rsplit("/", 1)[-1],
                    float(dataset.sweep_fixed_angle.values),
                    products,
                    "doppler" if PRODUCTS["velocity"].field in dataset else "surveillance",
                    float(dataset.range.values[-1]),
                ).__dict__)
        if not sweeps:
            raise LookupError("The latest volume contains no renderable sweeps")
        root = tree["/"]
        frame = Frame(station, frame_id, _iso_utc(root.time_coverage_end.values), float(root.latitude.values), float(root.longitude.values), sweeps, altitude_m=_root_altitude(root, station))
        self.cache.put(f"frames/{station}/{frame_id}/volume.bin", volume, "application/octet-stream")
        self.cache.put(key, json.dumps(frame.__dict__).encode(), "application/json")
        self._prewarm_default_sweep(station, frame_id, sweeps[0], tree)
        return frame

    def _prewarm_default_sweep(self, station: str, frame_id: str, sweep: dict, tree) -> None:
        """Extract the lowest elevation's moments from the volume we have already decoded.

        This is the sweep the client gets by default, and the decode that would otherwise
        pay for it has just happened here to enumerate the sweep list. Reusing that tree
        makes the first tile of a new frame a pure render rather than a second full parse.
        A failure here is not fatal: the arrays are a cache, and `sweep_arrays` will
        rebuild any that are missing.
        """
        for product in sweep["products"]:
            key = _derived_key(station, frame_id, sweep["id"], product, "arrays.npz")
            try:
                arrays = _sweep_arrays_from_tree(tree, str(sweep["id"]), product)
            except LookupError:
                continue
            self.cache.put(key, _encode_arrays(arrays), "application/octet-stream")

    def sweep_arrays(self, station: str, frame_id: str, sweep: str, product: str, shared: "_LazyTree | None" = None) -> tuple[np.ndarray, np.ndarray, np.ndarray, float]:
        """Return (azimuth_deg, range_m, values, elevation_deg) for one sweep and moment.

        Decoding a Level II volume takes seconds, so the extracted arrays are cached both
        in the blob store (~0.2 MB) and in process. Without this every tile of every
        viewport pays a full volume parse.

        `shared` lets a caller that wants many elevations at once — the volume build —
        supply one tree for all of them, instead of each sweep triggering its own parse.
        It already holds the volume, so it needs no single-flight lock of its own.
        """
        identity = (station, frame_id, sweep, product)
        hit = self._sweeps.get(identity)
        if hit is not None:
            self._sweeps.move_to_end(identity)
            return hit
        key = _derived_key(station, frame_id, sweep, product, "arrays.npz")
        arrays = self._load_arrays(key)
        if arrays is None and shared is not None:
            arrays = _sweep_arrays_from_tree(shared.tree(), sweep, product)
            self.cache.put(key, _encode_arrays(arrays), "application/octet-stream")
        elif arrays is None:
            with self._lock(("arrays",) + identity):
                # Re-check under the lock. Without this every tile in the opening
                # viewport decodes the same volume independently.
                arrays = self._load_arrays(key)
                if arrays is None:
                    arrays = self._extract_sweep(station, frame_id, sweep, product)
                    self.cache.put(key, _encode_arrays(arrays), "application/octet-stream")
        self._sweeps[identity] = arrays
        if len(self._sweeps) > SWEEP_ARRAY_CACHE_SIZE:
            self._sweeps.popitem(last=False)
        return arrays

    def _load_arrays(self, key: str) -> tuple[np.ndarray, np.ndarray, np.ndarray, float] | None:
        blob = self.cache.get(key)
        if not blob:
            return None
        with np.load(io.BytesIO(blob)) as stored:
            return (stored["azimuth"], stored["range"], stored["values"], float(stored["elevation"]))

    def _extract_sweep(self, station: str, frame_id: str, sweep: str, product: str) -> tuple[np.ndarray, np.ndarray, np.ndarray, float]:
        raw = self.cache.get(f"frames/{station}/{frame_id}/volume.bin")
        if not raw:
            raise FrameExpired("This radar frame has expired")
        return _sweep_arrays_from_tree(_decode(raw), sweep, product)

    def tile(self, station: str, frame_id: str, sweep: str, product: str, z: int, x: int, y: int) -> bytes:
        key = _derived_key(station, frame_id, sweep, product, z, x, f"{y}.png")
        cached = self.cache.get(key)
        if cached:
            return cached
        spec = PRODUCTS.get(product)
        if spec is None:
            raise LookupError("Unknown radar product")
        metadata = self.cache.get(f"frames/{station}/{frame_id}/metadata.json")
        if not metadata:
            raise FrameExpired("This radar frame has expired")
        frame = Frame(**json.loads(metadata))
        azimuth, ranges, values, elevation = self.sweep_arrays(station, frame_id, sweep, product)
        png = render_tile(azimuth, ranges, values, elevation, spec, frame.latitude, frame.longitude, z, x, y)
        self.cache.put(key, png, "image/png")
        return png

    def volume_metadata(self, station: str, frame_id: str, product: str) -> dict[str, object]:
        """The volume's JSON description, without materialising its binary payload.

        The 3D client asks for metadata and bytes separately. Serving metadata through
        `volume()` meant a cold request built the entire quantized stack and discarded it.
        """
        cached = self.cache.get(_derived_key(station, frame_id, product, "volume.json"))
        if cached:
            return json.loads(cached)
        return self.volume(station, frame_id, product)[1]

    def volume(self, station: str, frame_id: str, product: str) -> tuple[bytes, dict[str, object]]:
        """Every sweep carrying `product`, decimated and quantized into one uint8 buffer,
        for the 3D scene to build a full elevation-cut stack from a single request.

        Cached the same way as `tile()`: once built, both the payload and its metadata
        come straight out of the blob store.
        """
        bin_key = _derived_key(station, frame_id, product, "volume.bin")
        meta_key = _derived_key(station, frame_id, product, "volume.json")
        cached_bin = self.cache.get(bin_key)
        cached_meta = self.cache.get(meta_key)
        if cached_bin and cached_meta:
            return cached_bin, json.loads(cached_meta)
        with self._lock(("volume", station, frame_id, product)):
            cached_bin = self.cache.get(bin_key)
            cached_meta = self.cache.get(meta_key)
            if cached_bin and cached_meta:
                return cached_bin, json.loads(cached_meta)
            return self._build_volume(station, frame_id, product, bin_key, meta_key)

    def _build_volume(self, station: str, frame_id: str, product: str, bin_key: str, meta_key: str) -> tuple[bytes, dict[str, object]]:
        spec = PRODUCTS.get(product)
        if spec is None:
            raise LookupError("Unknown radar product")
        metadata_blob = self.cache.get(f"frames/{station}/{frame_id}/metadata.json")
        if not metadata_blob:
            raise FrameExpired("This radar frame has expired")
        frame = Frame(**json.loads(metadata_blob))
        value_min, value_max = _value_range(spec)

        buffers: list[bytes] = []
        sweeps_meta: list[dict[str, object]] = []
        offset = 0
        # A volume spans every elevation, so the naive loop re-parsed the same Level II
        # file once per sweep. `shared` decodes at most once, and only if some sweep is
        # not already cached.
        shared = _LazyTree(lambda: self.cache.get(f"frames/{station}/{frame_id}/volume.bin"))
        for entry in frame.sweeps:
            if product not in entry["products"]:
                continue
            sweep_id = str(entry["id"])
            azimuth, ranges, values, elevation = self.sweep_arrays(station, frame_id, sweep_id, product, shared)
            decimated, range_start, range_step = _decimate_sweep(azimuth, ranges, values, spec.aggregate)
            decimated = np.where(_visible_mask(decimated, spec), decimated, np.nan)
            quantized = _quantize(decimated, value_min, value_max)
            payload = quantized.tobytes()
            buffers.append(payload)
            sweeps_meta.append({
                "id": sweep_id,
                "elevation_deg": elevation,
                # Split cuts and SAILS repeats have slightly different measured means
                # despite representing the same commanded tilt. Keep both values: beam
                # placement uses the measured angle, while volume interpolation groups by
                # this stable nominal identity.
                "nominal_elevation_deg": float(entry["elevation_deg"]),
                "mode": entry["mode"],
                "azimuth_deg": [float(degree) for degree in range(VOLUME_AZIMUTH_RAYS)],
                "range_start_m": range_start,
                "range_step_m": range_step,
                "range_count": VOLUME_RANGE_BINS,
                "offset": offset,
                "length": len(payload),
            })
            offset += len(payload)
        if not sweeps_meta:
            raise LookupError(f"{spec.label} not available for this station's current volume")

        blob = b"".join(buffers)
        metadata = {
            "frame": frame_id,
            "observed_at": frame.observed_at,
            "latitude": frame.latitude,
            "longitude": frame.longitude,
            "altitude_m": frame.altitude_m,
            "product": {"id": spec.id, "label": spec.label, "unit": spec.unit, "colors": spec.colors.tolist(), "breaks": spec.breaks.tolist()},
            "value_min": value_min,
            "value_max": value_max,
            "sweeps": sweeps_meta,
        }
        self.cache.put(bin_key, blob, "application/octet-stream")
        self.cache.put(meta_key, json.dumps(metadata).encode(), "application/json")
        return blob, metadata

    def cross_section_metadata(self, station: str, frame_id: str, product: str, azimuth_deg: float, range_km: float) -> dict[str, object]:
        """The cross-section's JSON description, without rendering its PNG.

        Cheap by construction: unlike a volume, a cross-section's extent (top height, real
        sweep elevations) needs only one beam-height sample per sweep, not the full
        (height x range) grid — so this never falls back to the expensive render the way
        `volume_metadata` does.
        """
        metadata_blob = self.cache.get(f"frames/{station}/{frame_id}/metadata.json")
        if not metadata_blob:
            raise FrameExpired("This radar frame has expired")
        frame = Frame(**json.loads(metadata_blob))
        spec = PRODUCTS.get(product)
        if spec is None:
            raise LookupError("Unknown radar product")
        entries = _cross_section_entries(frame, product)
        if not entries:
            raise LookupError(f"{spec.label} not available for this station's current volume")
        elevations = sorted(float(entry["elevation_deg"]) for entry in entries)
        height_top_m = float(max(_beam_point(range_km * 1000, elevation)[0] for elevation in elevations)) * 1.05
        forward = azimuth_deg % 360
        return {
            "frame": frame_id,
            "observed_at": frame.observed_at,
            "latitude": frame.latitude,
            "longitude": frame.longitude,
            "altitude_m": frame.altitude_m,
            "product": {"id": spec.id, "label": spec.label, "unit": spec.unit, "colors": spec.colors.tolist(), "breaks": spec.breaks.tolist()},
            "azimuth_deg": forward,
            "reciprocal_azimuth_deg": (forward + 180) % 360,
            "range_km": range_km,
            "height_top_m": height_top_m,
            "elevations_deg": elevations,
        }

    def cross_section(self, station: str, frame_id: str, product: str, azimuth_deg: float, range_km: float) -> bytes:
        """A synthesized vertical (height x range) slice through the volume along one
        bearing, radar-centered with the reciprocal bearing on the other side — NEXRAD has
        no native RHI scan, so this is built the same way any "pseudo-RHI" tool builds one:
        pull the nearest ray to the requested bearing from every elevation, then linearly
        interpolate between the two sweeps whose beam heights bracket each output row.

        Cached by rounded azimuth and range so repeated dial nudges within a degree reuse
        the same PNG instead of re-rendering.
        """
        key = _derived_key(
            station, frame_id, product, "cross-section",
            round(azimuth_deg), f"{round(range_km)}.png",
        )
        cached = self.cache.get(key)
        if cached:
            return cached
        identity = ("cross-section", station, frame_id, product, round(azimuth_deg), round(range_km))
        with self._lock(identity):
            cached = self.cache.get(key)
            if cached:
                return cached
            spec = PRODUCTS.get(product)
            if spec is None:
                raise LookupError("Unknown radar product")
            metadata_blob = self.cache.get(f"frames/{station}/{frame_id}/metadata.json")
            if not metadata_blob:
                raise FrameExpired("This radar frame has expired")
            frame = Frame(**json.loads(metadata_blob))
            png = self._render_cross_section(station, frame_id, frame, spec, azimuth_deg, range_km)
            self.cache.put(key, png, "image/png")
            return png

    def _render_cross_section(self, station: str, frame_id: str, frame: "Frame", spec: Product, azimuth_deg: float, range_km: float) -> bytes:
        forward = azimuth_deg % 360
        reciprocal = (forward + 180) % 360
        shared = _LazyTree(lambda: self.cache.get(f"frames/{station}/{frame_id}/volume.bin"))

        columns = []
        for entry in _cross_section_entries(frame, spec.id):
            sweep_id = str(entry["id"])
            azimuth, ranges, values, elevation = self.sweep_arrays(station, frame_id, sweep_id, spec.id, shared)
            height_m, ground_range_m = _beam_point(ranges, elevation)
            columns.append({
                "elevation": elevation,
                "ground_range_m": ground_range_m,
                "height_m": height_m,
                "forward_values": values[_nearest_ray(azimuth, forward)],
                "reciprocal_values": values[_nearest_ray(azimuth, reciprocal)],
            })
        if not columns:
            raise LookupError(f"{spec.label} not available for this station's current volume")
        columns.sort(key=lambda column: column["elevation"])

        range_m = range_km * 1000
        height_top_m = max(_beam_point(range_m, column["elevation"])[0] for column in columns) * 1.05
        x_edges = np.linspace(-range_m, range_m, CROSS_SECTION_RANGE_BINS)
        y_edges = np.linspace(0.0, height_top_m, CROSS_SECTION_HEIGHT_BINS)
        ground_range_query = np.abs(x_edges)
        forward_side = x_edges >= 0

        # For each sweep, the nearest gate to every output column's ground range —
        # vectorized across all CROSS_SECTION_RANGE_BINS columns at once.
        heights_by_sweep = np.empty((len(columns), CROSS_SECTION_RANGE_BINS), dtype=np.float64)
        values_by_sweep = np.full((len(columns), CROSS_SECTION_RANGE_BINS), np.nan, dtype=np.float32)
        for row, column in enumerate(columns):
            gate = np.searchsorted(column["ground_range_m"], ground_range_query)
            gate = np.clip(gate, 0, len(column["ground_range_m"]) - 1)
            closer_left = (gate > 0) & (np.abs(column["ground_range_m"][np.maximum(gate - 1, 0)] - ground_range_query) < np.abs(column["ground_range_m"][gate] - ground_range_query))
            gate = np.where(closer_left, gate - 1, gate)
            heights_by_sweep[row] = column["height_m"][gate]
            values = np.where(forward_side, column["forward_values"][gate], column["reciprocal_values"][gate])
            # ``clip`` above finds a usable index for vectorization, but that last gate
            # is not evidence beyond its measured coverage.
            values_by_sweep[row] = np.where(ground_range_query <= column["ground_range_m"][-1], values, np.nan)

        grid = _interpolate_columns(heights_by_sweep, values_by_sweep, y_edges)

        rgba = np.zeros((CROSS_SECTION_HEIGHT_BINS, CROSS_SECTION_RANGE_BINS, 4), dtype=np.uint8)
        valid = _visible_mask(grid, spec)
        rgba[valid, :3] = spec.colors[np.digitize(grid[valid], spec.breaks)]
        rgba[valid, 3] = 255
        # Row 0 of the grid is height 0; image row 0 is the top of the frame, so flip.
        output = io.BytesIO()
        Image.fromarray(rgba[::-1], "RGBA").save(output, "PNG")
        return output.getvalue()


def _nearest_ray(azimuth: np.ndarray, bearing: float) -> int:
    """Index of the ray closest to `bearing`, matching `render_tile`'s azimuth lookup."""
    return int(np.argmin(np.abs(((azimuth - bearing + 180) % 360) - 180)))


def _cross_section_entries(frame: Frame, product: str) -> list[dict[str, object]]:
    """Choose the widest product-bearing sweep for each nominal elevation.

    Split cuts commonly repeat an elevation with short Doppler and long surveillance
    scans.  Treating both as vertical brackets creates zero-height spans; one widest
    representative makes the metadata and rendered slice describe the same real tilts.
    """
    selected: dict[float, dict[str, object]] = {}
    for entry in frame.sweeps:
        if product not in entry["products"]:
            continue
        elevation = float(entry["elevation_deg"])
        key = round(elevation, 3)
        current = selected.get(key)
        if current is None or float(entry["range_max_m"]) > float(current["range_max_m"]):
            selected[key] = entry
    return sorted(selected.values(), key=lambda entry: float(entry["elevation_deg"]))


def _beam_point(slant_range_m, elevation_deg: float):
    """Backend twin of the frontend's `beamPoint` (`frontend/lib/beam.ts`): the exact
    forward model from a gate's along-beam distance to its true height and ground range,
    under the same 4/3 effective-earth refraction model — so a cross-section column and
    the 3D mesh can never disagree about where a return sits."""
    elevation_rad = math.radians(elevation_deg)
    ae = EFFECTIVE_EARTH_RADIUS_M
    slant = np.asarray(slant_range_m, dtype=np.float64)
    height_m = np.sqrt(slant ** 2 + ae ** 2 + 2 * slant * ae * math.sin(elevation_rad)) - ae
    ground_range_m = ae * np.arcsin((slant * math.cos(elevation_rad)) / (ae + height_m))
    return height_m, ground_range_m


def _interpolate_columns(heights_by_sweep: np.ndarray, values_by_sweep: np.ndarray, y_edges: np.ndarray) -> np.ndarray:
    """Vertically interpolate each column between the real sweeps that bracket every
    output height row, elevation-adjacent pair by pair. A row outside every bracket (below
    the lowest sweep, above the highest, or where either bracketing sweep is no-data) stays
    NaN rather than inventing a return — the same rule the 3D viewer's client-side ring
    interpolation follows for the same reason.
    """
    sweeps, columns = heights_by_sweep.shape
    grid = np.full((len(y_edges), columns), np.nan, dtype=np.float32)
    for lower in range(sweeps - 1):
        h0, h1 = heights_by_sweep[lower], heights_by_sweep[lower + 1]
        v0, v1 = values_by_sweep[lower], values_by_sweep[lower + 1]
        span = h1 - h0
        with np.errstate(invalid="ignore", divide="ignore"):
            t = (y_edges[:, None] - h0[None, :]) / span[None, :]
        bracket = (t >= 0) & (t <= 1) & (span[None, :] > 0) & ~np.isnan(v0)[None, :] & ~np.isnan(v1)[None, :]
        interpolated = v0[None, :] + t * (v1[None, :] - v0[None, :])
        grid = np.where(bracket, interpolated, grid)
    return grid


class _LazyTree:
    """Decodes a volume at most once, and only if something actually asks for it."""

    def __init__(self, load_raw) -> None:
        self._load_raw = load_raw
        self._tree = None

    def tree(self):
        if self._tree is None:
            raw = self._load_raw()
            if not raw:
                raise FrameExpired("This radar frame has expired")
            self._tree = _decode(raw)
        return self._tree


def _decode(raw: bytes):
    """Parse a Level II volume into an xradar datatree.

    Every caller goes through here so the `incomplete_sweep` policy is stated once. The
    parse covers all elevations no matter which one is wanted, which is why callers are
    expected to extract everything they need from a single tree rather than call this
    repeatedly.
    """
    return xd.io.open_nexradlevel2_datatree([raw], incomplete_sweep="drop")


def _moment_values(moment) -> np.ndarray:
    """Return decoded float32 moment values with Level II reserved codes masked.

    xradar 0.12 applies CF scale/offset decoding but the NEXRAD moment has no
    ``_FillValue``. Encoded codes 0 (below threshold/missing) and 1 (range folded)
    consequently survive as ordinary finite values. Recovering the encoded integer is
    safer than masking physical thresholds: for velocity, a real 0 m/s is code 129.
    """
    decoded = np.asarray(moment.values)
    output = decoded.astype(np.float32, copy=True)

    scale = moment.encoding.get("scale_factor", moment.attrs.get("scale_factor"))
    offset = moment.encoding.get("add_offset", moment.attrs.get("add_offset"))
    encoded_dtype = moment.encoding.get("dtype")
    try:
        scale = float(scale)
        offset = float(offset)
        dtype = np.dtype(encoded_dtype)
    except (TypeError, ValueError):
        return output
    if dtype.kind not in "ui" or not np.isfinite(scale) or scale == 0 or not np.isfinite(offset):
        return output

    codes = np.rint((decoded - offset) / scale)
    reconstructed = offset + codes * scale
    tolerance = max(
        abs(scale) * 1e-6,
        np.finfo(np.float64).eps * max(abs(offset), 1.0) * 8,
    )
    encoded_value = np.isclose(decoded, reconstructed, rtol=0, atol=tolerance)
    reserved = np.isfinite(decoded) & encoded_value & ((codes == 0) | (codes == 1))
    output[reserved] = np.nan
    return output


def _sweep_arrays_from_tree(tree, sweep: str, product: str) -> tuple[np.ndarray, np.ndarray, np.ndarray, float]:
    """Pull one moment of one elevation out of an already-decoded volume."""
    spec = PRODUCTS[product]
    path = sweep if sweep in tree else f"/{sweep}"
    if path not in tree or spec.field not in tree[path].ds:
        raise LookupError(f"{spec.label} not available for this sweep")
    dataset = tree[path].to_dataset(inherit="all_coords")
    return (
        np.asarray(dataset.azimuth.values, dtype=np.float64),
        np.asarray(dataset.range.values, dtype=np.float64),
        _moment_values(dataset[spec.field]),
        float(np.nanmean(dataset.elevation.values)),
    )


def _encode_arrays(arrays: tuple[np.ndarray, np.ndarray, np.ndarray, float]) -> bytes:
    buffer = io.BytesIO()
    np.savez_compressed(buffer, azimuth=arrays[0], range=arrays[1], values=arrays[2], elevation=arrays[3])
    return buffer.getvalue()


def _iso_utc(value) -> str:
    """NumPy stringifies datetime64 with nanoseconds and no zone, which JS cannot parse."""
    return datetime.fromisoformat(str(value)[:26]).replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")


def _root_altitude(root, station: str) -> float | None:
    """Tower altitude in metres above sea level, from the volume header where present and
    finite, else the user-maintained override table, else unknown."""
    node = getattr(root, "altitude", None)
    if node is not None:
        try:
            value = float(node.values)
            if math.isfinite(value):
                return value
        except (TypeError, ValueError):
            pass
    return STATION_ALTITUDES_M.get(station)


def _pixel_offsets(z: int, x: int, y: int, samples: int, radar_lat: float, radar_lon: float) -> tuple[np.ndarray, np.ndarray]:
    """East/north metre offsets from the radar for every sample position in a tile.

    Running the geodesic inverse per sample dominates render time, so it is evaluated on a
    coarse control grid and bilinearly interpolated. Cartesian offsets are interpolated
    rather than azimuth/range because bearing changes arbitrarily fast near the radar
    while east/north stay near-linear in Mercator pixel space.
    """
    control = 65 if z < 6 else 17
    edges = np.linspace(0.0, float(TILE), control)
    grid_x, grid_y = np.meshgrid((x * TILE) + edges, (y * TILE) + edges)
    world = TILE * 2**z
    lon = grid_x / world * 360 - 180
    lat = np.degrees(np.arctan(np.sinh(np.pi * (1 - 2 * grid_y / world))))
    bearing, _, distance = GEOD.inv(np.full_like(lon, radar_lon), np.full_like(lat, radar_lat), lon, lat)
    radians = np.radians(bearing)
    east, north = distance * np.sin(radians), distance * np.cos(radians)

    position = ((np.arange(samples) + 0.5) / samples) * (control - 1)
    index = np.clip(position.astype(int), 0, control - 2)
    weight = position - index

    def interpolate(field: np.ndarray) -> np.ndarray:
        top = field[index][:, index] * (1 - weight) + field[index][:, index + 1] * weight
        bottom = field[index + 1][:, index] * (1 - weight) + field[index + 1][:, index + 1] * weight
        return top * (1 - weight)[:, None] + bottom * weight[:, None]

    return interpolate(east), interpolate(north)


def _supersample(z: int, latitude: float, gate_spacing: float) -> int:
    """Samples per pixel edge, so that no radar gate inside a pixel goes unseen.

    Below one gate per pixel this returns 1 and sampling is plain nearest-neighbour,
    which draws the raw bins themselves — increasingly elongated with range.
    """
    ground_per_pixel = 40075016.686 * np.cos(np.radians(latitude)) / (TILE * 2**z)
    return int(np.clip(round(ground_per_pixel / gate_spacing), 1, MAX_SUPERSAMPLE))


def _reduce(values: np.ndarray, aggregate: str, axis: int = -1) -> np.ndarray:
    """Collapse one axis of `values` under a product's aggregate rule, treating an
    all-NaN group as no data. Shared by tile pooling and volume decimation so the two
    can never disagree on what a product's aggregate rule means."""
    empty = np.all(np.isnan(values), axis=axis)
    with np.errstate(invalid="ignore"):
        if aggregate == "min":
            pooled = np.nanmin(np.where(np.isnan(values), np.inf, values), axis=axis)
        elif aggregate == "abs":
            best = np.nanargmax(np.where(np.isnan(values), -1.0, np.abs(values)), axis=axis)
            pooled = np.squeeze(np.take_along_axis(values, np.expand_dims(best, axis), axis=axis), axis=axis)
        else:
            pooled = np.nanmax(np.where(np.isnan(values), -np.inf, values), axis=axis)
    return np.where(empty, np.nan, pooled)


def _pool(values: np.ndarray, factor: int, aggregate: str) -> np.ndarray:
    if factor == 1:
        return values
    blocks = values.reshape(TILE, factor, TILE, factor).transpose(0, 2, 1, 3).reshape(TILE, TILE, factor * factor)
    return _reduce(blocks, aggregate)


def _visible_mask(values: np.ndarray, product: Product) -> np.ndarray:
    """Visibility shared by radar tiles, cross-sections, and quantized 3D volumes."""
    visible = np.isfinite(values)
    if product.visible_min is not None:
        visible &= values >= product.visible_min
    return visible


def _value_range(product: Product) -> tuple[float, float]:
    """[value_min, value_max] for uint8 quantization: the product's own break span, padded
    by one break-width at open ends so values near the extremes don't clip to the rails.
    A product with an explicit visible floor starts exactly there, matching the 2D view."""
    breaks = product.breaks
    low_pad = float(breaks[1] - breaks[0])
    high_pad = float(breaks[-1] - breaks[-2])
    low = product.visible_min if product.visible_min is not None else float(breaks[0]) - low_pad
    return float(low), float(breaks[-1]) + high_pad


def _quantize(values: np.ndarray, value_min: float, value_max: float) -> np.ndarray:
    """0 = no data; 1..255 linear across [value_min, value_max]."""
    scaled = (values - value_min) / (value_max - value_min)
    levels = np.clip(np.round(scaled * 254) + 1, 1, 255)
    return np.where(np.isnan(values), 0, levels).astype(np.uint8)


def _group_indices(buckets: np.ndarray, count: int) -> tuple[np.ndarray, np.ndarray]:
    """Members of every bucket, as one sorted index array plus its group boundaries.

    Replaces a `np.flatnonzero(buckets == b)` per bucket, which scanned the whole array
    616 times per sweep. The sort is stable, so each group holds exactly the same indices
    in exactly the same ascending order the scan produced — the reductions downstream are
    bit-for-bit unchanged.
    """
    order = np.argsort(buckets, kind="stable")
    starts = np.searchsorted(buckets[order], np.arange(count + 1))
    return order, starts


def _decimate_sweep(azimuth: np.ndarray, ranges: np.ndarray, values: np.ndarray, aggregate: str) -> tuple[np.ndarray, float, float]:
    """Regrid one sweep onto a fixed VOLUME_AZIMUTH_RAYS x VOLUME_RANGE_BINS lattice.

    Range bins are uniform and span this sweep's own extent, since a short Doppler cut and
    a long surveillance cut need different bin widths to both fill 256 bins. Azimuth bins
    are whole compass degrees, matching VOLUME_AZIMUTH_RAYS exactly, so a sweep's ray count
    (typically 360 or 720) maps onto them without needing its own per-sweep step.

    Reducing range groups and then azimuth groups gives the same result as reducing the
    full 2D group at once: min/max/abs-max are all "pick the extremal single element"
    operations, so the champion of the whole group is always the champion of whichever
    sub-group contains it, and survives being champion-of-champions at the next stage.
    """
    range_step = float(ranges[-1] - ranges[0]) / (VOLUME_RANGE_BINS - 1)
    range_start = float(ranges[0])
    range_bucket = np.clip(np.round((ranges - range_start) / range_step).astype(np.intp), 0, VOLUME_RANGE_BINS - 1)
    by_range = np.full((values.shape[0], VOLUME_RANGE_BINS), np.nan, dtype=np.float32)
    order, starts = _group_indices(range_bucket, VOLUME_RANGE_BINS)
    for bucket in range(VOLUME_RANGE_BINS):
        columns = order[starts[bucket]:starts[bucket + 1]]
        if columns.size:
            by_range[:, bucket] = _reduce(values[:, columns], aggregate, axis=-1)

    azimuth_bucket = np.floor(azimuth).astype(np.intp) % VOLUME_AZIMUTH_RAYS
    decimated = np.full((VOLUME_AZIMUTH_RAYS, VOLUME_RANGE_BINS), np.nan, dtype=np.float32)
    order, starts = _group_indices(azimuth_bucket, VOLUME_AZIMUTH_RAYS)
    for bucket in range(VOLUME_AZIMUTH_RAYS):
        rows = order[starts[bucket]:starts[bucket + 1]]
        if rows.size:
            decimated[bucket] = _reduce(by_range[rows], aggregate, axis=0)

    return decimated, range_start, range_step


def render_tile(azimuth: np.ndarray, ranges: np.ndarray, values: np.ndarray, elevation: float, product: Product, radar_lat: float, radar_lon: float, z: int, x: int, y: int) -> bytes:
    gate_spacing = float(ranges[1] - ranges[0])
    factor = _supersample(z, radar_lat, gate_spacing)
    samples = TILE * factor
    east, north = _pixel_offsets(z, x, y, samples, radar_lat, radar_lon)
    ground = np.hypot(east, north)
    bearing = np.degrees(np.arctan2(east, north)) % 360

    # `ranges` is measured along the tilted beam, so ground distance has to be projected
    # back onto it before it can index a gate.
    slant = ground / np.cos(np.radians(elevation))

    right = np.searchsorted(azimuth, bearing) % len(azimuth)
    left = (right - 1) % len(azimuth)
    right_gap = np.abs(((azimuth[right] - bearing + 180) % 360) - 180)
    left_gap = np.abs(((azimuth[left] - bearing + 180) % 360) - 180)
    ray = np.where(right_gap < left_gap, right, left)

    gate = np.round((slant - ranges[0]) / gate_spacing)
    inside = (gate >= 0) & (gate < len(ranges))
    sampled = np.where(inside, values[ray, np.clip(gate, 0, len(ranges) - 1).astype(np.intp)], np.nan)

    pooled = _pool(sampled, factor, product.aggregate)
    rgba = np.zeros((TILE, TILE, 4), dtype=np.uint8)
    valid = _visible_mask(pooled, product)
    rgba[valid, :3] = product.colors[np.digitize(pooled[valid], product.breaks)]
    rgba[valid, 3] = 255
    output = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(output, "PNG")
    return output.getvalue()
