import json

import numpy as np
import pytest

from conftest import FakeCache
from app.radar import (
    VOLUME_AZIMUTH_RAYS,
    VOLUME_RANGE_BINS,
    Frame,
    FrameExpired,
    PRODUCTS,
    RadarService,
    _decimate_sweep,
    _derived_key,
    _quantize,
    _reduce,
    _value_range,
    _visible_mask,
)


def test_reduce_picks_the_correct_extreme_per_aggregate() -> None:
    group = np.array([[5.0, -12.0, np.nan]], dtype=np.float32)
    assert _reduce(group, "max")[0] == 5.0
    assert _reduce(group, "min")[0] == -12.0
    assert _reduce(group, "abs")[0] == -12.0  # largest magnitude, sign preserved


def test_reduce_all_nan_group_stays_nan() -> None:
    group = np.full((1, 4), np.nan, dtype=np.float32)
    assert np.isnan(_reduce(group, "max")[0])


@pytest.mark.parametrize("aggregate", ["max", "min", "abs"])
def test_decimate_sweep_preserves_an_isolated_peak(aggregate: str) -> None:
    rays, gates = 360, 300
    azimuth = np.arange(rays) * (360.0 / rays)
    ranges = 250.0 * (np.arange(gates) + 0.5)
    values = np.full((rays, gates), np.nan, dtype=np.float32)
    peak = -63.0
    values[123, 210] = peak

    decimated, range_start, range_step = _decimate_sweep(azimuth, ranges, values, aggregate)

    assert decimated.shape == (VOLUME_AZIMUTH_RAYS, VOLUME_RANGE_BINS)
    # The peak is the only finite sample in the whole sweep, so it must survive under
    # every aggregate rule, and nothing else may appear alongside it.
    assert np.nanmin(decimated) == peak
    assert np.nanmax(decimated) == peak
    assert range_start == ranges[0]
    assert range_step > 0


def test_quantize_round_trip_stays_within_one_level() -> None:
    value_min, value_max = -30.0, 70.0
    values = np.array([[value_min, 0.0, value_max, np.nan]], dtype=np.float32)

    quantized = _quantize(values, value_min, value_max)

    assert quantized[0, -1] == 0  # no-data stays 0
    assert quantized[0, 0] == 1  # bottom rail
    assert quantized[0, 2] == 255  # top rail
    step = (value_max - value_min) / 254
    recovered = value_min + (quantized[0, :3].astype(np.float64) - 1) * step
    assert np.allclose(recovered, values[0, :3], atol=step)


def test_visible_floor_becomes_no_data_in_volume_but_velocity_zero_does_not() -> None:
    reflectivity = PRODUCTS["reflectivity"]
    reflectivity_values = np.array([[-30.0, reflectivity.visible_min]], dtype=np.float32)
    visible_reflectivity = np.where(
        _visible_mask(reflectivity_values, reflectivity), reflectivity_values, np.nan,
    )
    reflectivity_min, reflectivity_max = _value_range(reflectivity)
    encoded_reflectivity = _quantize(visible_reflectivity, reflectivity_min, reflectivity_max)
    assert encoded_reflectivity.tolist() == [[0, 1]]

    velocity = PRODUCTS["velocity"]
    velocity_values = np.array([[0.0]], dtype=np.float32)
    visible_velocity = np.where(_visible_mask(velocity_values, velocity), velocity_values, np.nan)
    velocity_min, velocity_max = _value_range(velocity)
    assert _quantize(visible_velocity, velocity_min, velocity_max)[0, 0] > 0


def test_volume_sweeps_tile_the_buffer_with_no_gap_or_overlap(monkeypatch) -> None:
    service = object.__new__(RadarService)
    service.cache = FakeCache()
    frame = Frame(
        "KTLX", "frame1", "2026-01-01T00:00:00Z", 35.33, -97.28,
        [
            {"id": "sweep_0", "elevation_deg": 0.5, "products": ["reflectivity"], "mode": "surveillance", "range_max_m": 230000.0},
            {"id": "sweep_1", "elevation_deg": 0.5, "products": ["reflectivity"], "mode": "doppler", "range_max_m": 90000.0},
        ],
        altitude_m=370.0,
    )
    service.cache.put("frames/KTLX/frame1/metadata.json", json.dumps(frame.__dict__).encode(), "application/json")

    def fake_sweep_arrays(station, frame_id, sweep, product, shared=None):
        rays, gates = 360, 300
        azimuth = np.arange(rays) * (360.0 / rays)
        ranges = 250.0 * (np.arange(gates) + 0.5)
        values = np.full((rays, gates), 20.0, dtype=np.float32)
        return azimuth, ranges, values, 0.5

    monkeypatch.setattr(service, "sweep_arrays", fake_sweep_arrays)

    blob, metadata = service.volume("KTLX", "frame1", "reflectivity")

    sweeps = metadata["sweeps"]
    assert len(sweeps) == 2
    expected_length = VOLUME_AZIMUTH_RAYS * VOLUME_RANGE_BINS
    running = 0
    for index, entry in enumerate(sweeps):
        assert entry["length"] == expected_length
        assert entry["offset"] == running
        assert entry["nominal_elevation_deg"] == frame.sweeps[index]["elevation_deg"]
        running += entry["length"]
    assert running == len(blob)
    assert _derived_key("KTLX", "frame1", "reflectivity", "volume.bin") in service.cache.store
    assert _derived_key("KTLX", "frame1", "reflectivity", "volume.json") in service.cache.store
    assert "frames/KTLX/frame1/reflectivity/volume.bin" not in service.cache.store

    # A second call must be served entirely from cache, not recomputed.
    monkeypatch.setattr(service, "sweep_arrays", lambda *_: (_ for _ in ()).throw(AssertionError("should not recompute")))
    cached_blob, cached_metadata = service.volume("KTLX", "frame1", "reflectivity")
    assert cached_blob == blob
    assert cached_metadata == metadata


def test_volume_raises_frame_expired_when_metadata_blob_is_missing() -> None:
    service = object.__new__(RadarService)
    service.cache = FakeCache()
    with pytest.raises(FrameExpired):
        service.volume("KTLX", "gone", "reflectivity")


def test_frame_constructs_from_metadata_predating_altitude() -> None:
    old_metadata = {
        "station": "KTLX", "frame": "frame1", "observed_at": "2026-01-01T00:00:00Z",
        "latitude": 35.33, "longitude": -97.28, "sweeps": [],
    }
    frame = Frame(**old_metadata)
    assert frame.altitude_m is None


def _decimate_reference(azimuth, ranges, values, aggregate):
    """Straightforward per-bucket scan, independent of the grouped implementation.

    `_decimate_sweep` sorts the sweep once and slices each bucket out of that ordering to
    avoid a full scan per bucket. That is only safe if it selects exactly the same members
    per bucket, so the fast path is checked against the obvious one.
    """
    range_step = float(ranges[-1] - ranges[0]) / (VOLUME_RANGE_BINS - 1)
    range_start = float(ranges[0])
    range_bucket = np.clip(np.round((ranges - range_start) / range_step).astype(np.intp), 0, VOLUME_RANGE_BINS - 1)
    by_range = np.full((values.shape[0], VOLUME_RANGE_BINS), np.nan, dtype=np.float32)
    for bucket in range(VOLUME_RANGE_BINS):
        columns = np.flatnonzero(range_bucket == bucket)
        if columns.size:
            by_range[:, bucket] = _reduce(values[:, columns], aggregate, axis=-1)

    azimuth_bucket = np.floor(azimuth).astype(np.intp) % VOLUME_AZIMUTH_RAYS
    decimated = np.full((VOLUME_AZIMUTH_RAYS, VOLUME_RANGE_BINS), np.nan, dtype=np.float32)
    for bucket in range(VOLUME_AZIMUTH_RAYS):
        rows = np.flatnonzero(azimuth_bucket == bucket)
        if rows.size:
            decimated[bucket] = _reduce(by_range[rows], aggregate, axis=0)
    return decimated


@pytest.mark.parametrize("aggregate", ["max", "min", "abs"])
def test_decimate_sweep_matches_a_per_bucket_scan(aggregate) -> None:
    rng = np.random.default_rng(7)
    rays, gates = 720, 1200
    # Not a whole number of rays per degree, and not aligned to bucket edges, so rows and
    # columns land in uneven groups rather than a tidy 2:1 split.
    azimuth = (np.arange(rays) * (360.0 / rays) + 0.37) % 360.0
    ranges = 250.0 * (np.arange(gates) + 0.5)
    values = rng.normal(0.0, 25.0, size=(rays, gates)).astype(np.float32)
    # "abs" picks the *signed* member of largest magnitude, so a tie between +v and -v is
    # exactly where a reordering of group members would show up as a sign flip.
    values[::3, ::5] = 30.0
    values[1::3, ::5] = -30.0
    values[rng.random(values.shape) < 0.1] = np.nan

    decimated, range_start, range_step = _decimate_sweep(azimuth, ranges, values, aggregate)

    expected = _decimate_reference(azimuth, ranges, values, aggregate)
    assert range_start == float(ranges[0])
    assert range_step == float(ranges[-1] - ranges[0]) / (VOLUME_RANGE_BINS - 1)
    assert np.array_equal(decimated, expected, equal_nan=True)
