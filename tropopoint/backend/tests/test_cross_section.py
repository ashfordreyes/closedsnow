import io
import json

import numpy as np
import pytest
from PIL import Image

from conftest import FakeCache
from app.radar import (
    CROSS_SECTION_HEIGHT_BINS,
    CROSS_SECTION_RANGE_BINS,
    Frame,
    FrameExpired,
    RadarService,
    _beam_point,
    _derived_key,
    _interpolate_columns,
)


def test_beam_point_height_and_ground_range_grow_with_slant_range() -> None:
    near_height, near_ground = _beam_point(50_000.0, 2.0)
    far_height, far_ground = _beam_point(150_000.0, 2.0)
    assert far_height > near_height > 0
    assert far_ground > near_ground > 0
    # A beam tilted upward always lands short of its own slant range along the ground.
    assert near_ground < 50_000.0


def test_interpolate_columns_takes_the_midpoint_between_bracketing_sweeps() -> None:
    heights = np.array([[0.0], [10.0]])
    values = np.array([[0.0], [10.0]], dtype=np.float32)
    y_edges = np.array([-1.0, 0.0, 5.0, 10.0, 11.0])

    grid = _interpolate_columns(heights, values, y_edges)

    assert np.isnan(grid[0, 0])  # below the lowest sweep
    assert grid[1, 0] == pytest.approx(0.0)
    assert grid[2, 0] == pytest.approx(5.0)
    assert grid[3, 0] == pytest.approx(10.0)
    assert np.isnan(grid[4, 0])  # above the highest sweep


def test_interpolate_columns_no_data_on_either_side_stays_no_data() -> None:
    heights = np.array([[0.0], [10.0]])
    values = np.array([[np.nan], [10.0]], dtype=np.float32)
    y_edges = np.array([5.0])

    grid = _interpolate_columns(heights, values, y_edges)

    assert np.isnan(grid[0, 0])


def _fake_service_with_frame() -> tuple[RadarService, Frame]:
    service = object.__new__(RadarService)
    service.cache = FakeCache()
    frame = Frame(
        "KTLX", "frame1", "2026-01-01T00:00:00Z", 35.33, -97.28,
        [
            {"id": "sweep_0", "elevation_deg": 0.5, "products": ["reflectivity"], "mode": "surveillance", "range_max_m": 230000.0},
            {"id": "sweep_1", "elevation_deg": 1.5, "products": ["reflectivity"], "mode": "surveillance", "range_max_m": 230000.0},
        ],
        altitude_m=370.0,
    )
    service.cache.put("frames/KTLX/frame1/metadata.json", json.dumps(frame.__dict__).encode(), "application/json")
    return service, frame


def test_cross_section_metadata_reports_extent_and_reciprocal_bearing() -> None:
    service, _ = _fake_service_with_frame()

    metadata = service.cross_section_metadata("KTLX", "frame1", "reflectivity", azimuth_deg=270.0, range_km=50.0)

    assert metadata["azimuth_deg"] == 270.0
    assert metadata["reciprocal_azimuth_deg"] == 90.0
    assert metadata["elevations_deg"] == [0.5, 1.5]
    assert metadata["height_top_m"] > 0


def test_cross_section_metadata_raises_frame_expired_when_metadata_blob_is_missing() -> None:
    service = object.__new__(RadarService)
    service.cache = FakeCache()
    with pytest.raises(FrameExpired):
        service.cross_section_metadata("KTLX", "gone", "reflectivity", 0.0, 50.0)


def test_cross_section_renders_a_cached_png_of_the_expected_size(monkeypatch) -> None:
    service, _ = _fake_service_with_frame()

    def fake_sweep_arrays(station, frame_id, sweep, product, shared=None):
        rays, gates = 360, 300
        azimuth = np.arange(rays) * (360.0 / rays)
        ranges = 250.0 * (np.arange(gates) + 0.5)
        values = np.full((rays, gates), 20.0, dtype=np.float32)
        elevation = 0.5 if sweep == "sweep_0" else 1.5
        return azimuth, ranges, values, elevation

    monkeypatch.setattr(service, "sweep_arrays", fake_sweep_arrays)

    png_bytes = service.cross_section("KTLX", "frame1", "reflectivity", azimuth_deg=270.0, range_km=50.0)
    image = Image.open(io.BytesIO(png_bytes))
    assert image.size == (CROSS_SECTION_RANGE_BINS, CROSS_SECTION_HEIGHT_BINS)
    assert _derived_key(
        "KTLX", "frame1", "reflectivity", "cross-section", 270, "50.png",
    ) in service.cache.store
    assert "frames/KTLX/frame1/reflectivity/cross-section/270/50.png" not in service.cache.store

    # A second call at the same rounded azimuth/range must be served entirely from cache.
    monkeypatch.setattr(service, "sweep_arrays", lambda *_: (_ for _ in ()).throw(AssertionError("should not recompute")))
    cached_png = service.cross_section("KTLX", "frame1", "reflectivity", azimuth_deg=270.0, range_km=50.0)
    assert cached_png == png_bytes
