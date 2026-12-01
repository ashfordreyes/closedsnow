import json
import threading
import time
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest
import xarray as xr

from conftest import FakeCache

from app.radar import (
    DERIVED_CACHE_VERSION,
    Frame,
    LATEST_LOOKUP_TTL_S,
    SOURCE_BUCKET,
    RadarService,
    _derived_key,
    _sweep_arrays_from_tree,
)


@pytest.mark.parametrize(
    ("parts", "suffix"),
    [
        (("sweep_0", "velocity", "arrays.npz"), "sweep_0/velocity/arrays.npz"),
        (("sweep_0", "velocity", 9, 140, "203.png"), "sweep_0/velocity/9/140/203.png"),
        (("velocity", "volume.bin"), "velocity/volume.bin"),
        (("reflectivity", "cross-section", 270, "50.png"), "reflectivity/cross-section/270/50.png"),
    ],
)
def test_derived_cache_keys_share_one_version_namespace(parts: tuple[object, ...], suffix: str) -> None:
    assert _derived_key("KTLX", "frame1", *parts) == f"frames/KTLX/frame1/derived/{DERIVED_CACHE_VERSION}/{suffix}"


def test_xradar_reserved_moment_codes_are_no_data_but_real_zero_survives() -> None:
    raw = xr.Dataset(
        {
            "VRADH": (
                ("azimuth", "range"),
                np.array([[0, 1, 129, 139, 130]], dtype=np.uint8),
                {"scale_factor": 0.5, "add_offset": -64.5},
            ),
        },
        coords={
            "azimuth": np.array([0.0]),
            "range": np.array([2125.0, 2375.0, 2625.0, 2875.0, 3125.0]),
            "elevation": ("azimuth", np.array([0.5])),
        },
    )
    dataset = xr.decode_cf(raw, mask_and_scale=True).load()
    # Reproduce xradar 0.12: CF decoding moved scale/offset to encoding, but there is no
    # fill value to mask NEXRAD's reserved raw codes 0 and 1.
    assert dataset.VRADH.values[0, :4].tolist() == [-64.5, -64.0, 0.0, 5.0]
    assert "_FillValue" not in dataset.VRADH.encoding
    dataset.VRADH.values[0, -1] = np.nan

    class Node:
        def __init__(self, data: xr.Dataset) -> None:
            self.ds = data

        def to_dataset(self, inherit: str = "all_coords") -> xr.Dataset:
            return self.ds

    _, _, values, elevation = _sweep_arrays_from_tree(
        {"/sweep_0": Node(dataset)}, "sweep_0", "velocity",
    )

    assert values.dtype == np.float32
    assert np.isnan(values[0, 0])  # encoded 0: below threshold / missing
    assert np.isnan(values[0, 1])  # encoded 1: range folded
    assert values[0, 2] == 0.0  # encoded 129: a real calm radial velocity
    assert values[0, 3] == 5.0
    assert np.isnan(values[0, 4])  # existing decoded no-data remains no-data
    assert elevation == 0.5


def test_latest_selects_newest_file_and_falls_back_to_yesterday(monkeypatch) -> None:
    today = datetime.now(timezone.utc).date()
    today_prefix = f"{SOURCE_BUCKET}/{today:%Y/%m/%d}/KTLX"
    yesterday_prefix = f"{SOURCE_BUCKET}/{today - timedelta(days=1):%Y/%m/%d}/KTLX"
    older = {"name": f"{yesterday_prefix}/older", "LastModified": datetime(2026, 1, 1, tzinfo=timezone.utc)}
    newer = {"name": f"{yesterday_prefix}/newer", "LastModified": datetime(2026, 1, 2, tzinfo=timezone.utc)}

    service = object.__new__(RadarService)
    service.fs = type("FakeFilesystem", (), {"ls": lambda self, path, detail, refresh=False: {today_prefix: [], yesterday_prefix: [older, newer]}[path]})()
    monkeypatch.setattr(service, "_cache_frame", lambda station, frame, path: (station, frame, path))

    assert service.latest("ktlx") == ("KTLX", "newer", newer["name"])

    service.fs = type("FakeFilesystem", (), {"ls": lambda self, path, detail, refresh=False: [older, newer]})()
    assert service.latest("KTLX") == ("KTLX", "newer", newer["name"])


def test_latest_reuses_lookup_within_ttl_and_relists_after(monkeypatch) -> None:
    prefix = f"{SOURCE_BUCKET}/{datetime.now(timezone.utc).date():%Y/%m/%d}/KTLX"
    volume = {"name": f"{prefix}/one", "LastModified": datetime(2026, 1, 1, tzinfo=timezone.utc)}
    calls: list[str] = []

    def ls(self, path, detail, refresh=False):
        calls.append(path)
        assert refresh is True
        return [volume]

    service = object.__new__(RadarService)
    service.fs = type("FakeFilesystem", (), {"ls": ls})()
    monkeypatch.setattr(service, "_cache_frame", lambda station, frame, path: (station, frame, path))

    clock = [1000.0]
    monkeypatch.setattr("app.radar.time.monotonic", lambda: clock[0])

    assert service.latest("KTLX") == ("KTLX", "one", volume["name"])
    assert len(calls) == 1

    clock[0] += LATEST_LOOKUP_TTL_S - 1
    assert service.latest("KTLX") == ("KTLX", "one", volume["name"])
    assert len(calls) == 1, "a lookup within the TTL should not re-list S3"

    clock[0] += 2
    assert service.latest("KTLX") == ("KTLX", "one", volume["name"])
    assert len(calls) == 2, "a lookup past the TTL should re-list S3"


def test_prewarm_caches_the_default_sweep_so_the_first_tile_needs_no_decode(monkeypatch) -> None:
    """The frame build already holds a decoded tree; the default sweep is taken from it.

    Without this the first tile of every new frame pays a second full-volume parse for
    the elevation the client is guaranteed to ask for.
    """
    arrays = (np.array([0.0, 1.0]), np.array([250.0, 500.0]), np.array([[10.0, 20.0], [30.0, 40.0]], dtype=np.float32), 0.5)
    monkeypatch.setattr("app.radar._sweep_arrays_from_tree", lambda tree, sweep, product: arrays)
    service = RadarService(FakeCache())

    service._prewarm_default_sweep("KTLX", "frame1", {"id": "sweep_0", "products": ["reflectivity", "velocity"]}, tree=object())

    assert _derived_key("KTLX", "frame1", "sweep_0", "reflectivity", "arrays.npz") in service.cache.store
    assert _derived_key("KTLX", "frame1", "sweep_0", "velocity", "arrays.npz") in service.cache.store

    # A fresh service shares only the blob store, so this proves the hit comes from the
    # cache rather than from the in-process sweep dictionary the prewarm never touched.
    reader = RadarService(service.cache)
    monkeypatch.setattr(reader, "_extract_sweep", lambda *_: pytest.fail("should not decode a prewarmed sweep"))
    azimuth, ranges, values, elevation = reader.sweep_arrays("KTLX", "frame1", "sweep_0", "reflectivity")
    assert elevation == 0.5
    assert np.array_equal(values, arrays[2])


def test_tile_uses_the_versioned_derived_cache_without_moving_raw_metadata(monkeypatch) -> None:
    service = object.__new__(RadarService)
    service.cache = FakeCache()
    frame = Frame(
        "KTLX", "frame1", "2026-01-01T00:00:00Z", 35.33, -97.28,
        [{"id": "sweep_0", "elevation_deg": 0.5, "products": ["velocity"], "mode": "doppler", "range_max_m": 90000.0}],
    )
    raw_metadata_key = "frames/KTLX/frame1/metadata.json"
    service.cache.put(raw_metadata_key, json.dumps(frame.__dict__).encode(), "application/json")
    arrays = (
        np.array([0.0, 180.0]), np.array([250.0, 500.0]),
        np.zeros((2, 2), dtype=np.float32), 0.5,
    )
    monkeypatch.setattr(service, "sweep_arrays", lambda *_: arrays)
    monkeypatch.setattr("app.radar.render_tile", lambda *_: b"png")

    assert service.tile("KTLX", "frame1", "sweep_0", "velocity", 9, 140, 203) == b"png"

    tile_key = _derived_key("KTLX", "frame1", "sweep_0", "velocity", 9, 140, "203.png")
    assert service.cache.store[tile_key] == b"png"
    assert raw_metadata_key in service.cache.store
    assert "frames/KTLX/frame1/sweep_0/velocity/9/140/203.png" not in service.cache.store


def test_concurrent_sweep_requests_decode_once(monkeypatch) -> None:
    """A fresh viewport requests many tiles of one sweep at once, and handlers are sync
    `def`, so FastAPI runs them on its threadpool. Without single-flight each of those
    threads parses the same multi-elevation volume independently."""
    decodes = []
    barrier = threading.Barrier(8)

    def slow_extract(station, frame_id, sweep, product):
        decodes.append(sweep)
        time.sleep(0.05)
        return (np.array([0.0]), np.array([250.0]), np.array([[10.0]], dtype=np.float32), 0.5)

    service = RadarService(FakeCache())
    monkeypatch.setattr(service, "_extract_sweep", slow_extract)

    results = []

    def request() -> None:
        barrier.wait()  # every thread misses the cache before any of them fills it
        results.append(service.sweep_arrays("KTLX", "frame1", "sweep_0", "reflectivity"))

    threads = [threading.Thread(target=request) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(results) == 8
    assert decodes == ["sweep_0"]
