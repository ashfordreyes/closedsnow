import io

import numpy as np
import pytest
from PIL import Image

from app.radar import GEOD, PRODUCTS, TILE, _pixel_offsets, _pool, _supersample, _value_range, render_tile

RADAR_LAT, RADAR_LON = 35.66, -78.49
GATE_SPACING = 250.0


def sweep(rays: int = 720, gates: int = 1192, fill: float = np.nan) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    azimuth = np.arange(rays) * (360.0 / rays)
    ranges = GATE_SPACING * (np.arange(gates) + 0.5)
    return azimuth, ranges, np.full((rays, gates), fill, dtype=np.float32)


def decode(png: bytes) -> np.ndarray:
    return np.array(Image.open(io.BytesIO(png)))


def tile_of(lat: float, lon: float, z: int) -> tuple[int, int]:
    world = 2**z
    x = int((lon + 180) / 360 * world)
    y = int((1 - np.arcsinh(np.tan(np.radians(lat))) / np.pi) / 2 * world)
    return x, y


def test_coarse_grid_matches_direct_geodesic_inverse() -> None:
    """The projection shortcut must stay far inside one 0.5 deg x 250 m radar bin."""
    for z, x, y in ((3, 2, 3), (6, 17, 25), (9, 140, 203), (11, 562, 814)):
        east, north = _pixel_offsets(z, x, y, TILE, RADAR_LAT, RADAR_LON)
        world = TILE * 2**z
        px, py = np.meshgrid(x * TILE + np.arange(TILE) + 0.5, y * TILE + np.arange(TILE) + 0.5)
        lon = px / world * 360 - 180
        lat = np.degrees(np.arctan(np.sinh(np.pi * (1 - 2 * py / world))))
        bearing, _, distance = GEOD.inv(np.full_like(lon, RADAR_LON), np.full_like(lat, RADAR_LAT), lon, lat)
        gap = np.abs(((np.degrees(np.arctan2(east, north)) - bearing + 180) % 360) - 180)
        assert gap.max() < 0.15
        assert np.abs(np.hypot(east, north) - distance).max() < 70.0


def test_supersampling_collapses_to_raw_bins_when_zoomed_in() -> None:
    """Once a pixel is finer than a gate, sampling is plain nearest neighbour, which is
    what draws the true bin polygons instead of a resampled approximation."""
    assert _supersample(6, RADAR_LAT, GATE_SPACING) == 4
    assert _supersample(9, RADAR_LAT, GATE_SPACING) == 1
    assert _supersample(12, RADAR_LAT, GATE_SPACING) == 1


def test_pooling_preserves_extremes_rather_than_averaging() -> None:
    block = np.full((TILE * 2, TILE * 2), np.nan, dtype=np.float32)
    block[0, 0], block[0, 1] = 62.0, 10.0
    assert _pool(block, 2, "max")[0, 0] == 62.0
    assert _pool(block, 2, "min")[0, 0] == 10.0

    couplet = np.full((TILE * 2, TILE * 2), np.nan, dtype=np.float32)
    couplet[0, 0], couplet[0, 1] = 30.0, -30.0
    # A mean would cancel these to zero and erase the rotation signature.
    assert abs(_pool(couplet, 2, "abs")[0, 0]) == 30.0

    assert np.isnan(_pool(np.full((TILE * 2, TILE * 2), np.nan, dtype=np.float32), 2, "max")).all()


def test_single_bin_lands_at_its_true_bearing_and_range() -> None:
    azimuth, ranges, values = sweep()
    target_ray, target_gate = 180, 200  # due south, 50 km out
    values[target_ray, target_gate] = 60.0
    lon, lat, _ = GEOD.fwd(RADAR_LON, RADAR_LAT, azimuth[target_ray], ranges[target_gate])
    z = 12
    x, y = tile_of(lat, lon, z)
    rgba = decode(render_tile(azimuth, ranges, values, 0.0, PRODUCTS["reflectivity"], RADAR_LAT, RADAR_LON, z, x, y))
    painted = rgba[:, :, 3] > 0
    assert painted.any(), "the hot bin should be visible in the tile containing it"
    expected_colour = PRODUCTS["reflectivity"].colors[
        np.digitize(values[target_ray, target_gate], PRODUCTS["reflectivity"].breaks)
    ]
    assert (rgba[painted][:, :3] == expected_colour).all()


def test_cone_of_silence_and_beyond_max_range_stay_transparent() -> None:
    """Real NEXRAD sweeps start their first gate well away from the antenna, leaving a
    hole underneath the radar that must not be painted."""
    azimuth = np.arange(720) * 0.5
    ranges = 2125.0 + GATE_SPACING * np.arange(100)
    values = np.full((720, 100), 45.0, dtype=np.float32)
    z = 9
    x, y = tile_of(RADAR_LAT, RADAR_LON, z)
    rgba = decode(render_tile(azimuth, ranges, values, 0.0, PRODUCTS["reflectivity"], RADAR_LAT, RADAR_LON, z, x, y))
    east, north = _pixel_offsets(z, x, y, TILE, RADAR_LAT, RADAR_LON)
    ground = np.hypot(east, north)
    inner, outer = ranges[0] - GATE_SPACING / 2, ranges[-1] + GATE_SPACING / 2
    assert (rgba[:, :, 3][ground < inner] == 0).all()
    assert (rgba[:, :, 3][ground > outer] == 0).all()
    assert (rgba[:, :, 3][(ground > inner) & (ground < outer)] == 255).all()


def test_tilted_sweep_places_gates_at_their_ground_projection() -> None:
    """Range is measured along the beam, so a 19.5 deg cut must land ~6% closer in."""
    azimuth, ranges, values = sweep(gates=400, fill=45.0)
    elevation = 19.5
    z = 10
    edge = ranges[-1] * np.cos(np.radians(elevation))
    lon, lat, _ = GEOD.fwd(RADAR_LON, RADAR_LAT, 0.0, edge)
    x, y = tile_of(lat, lon, z)
    rgba = decode(render_tile(azimuth, ranges, values, elevation, PRODUCTS["reflectivity"], RADAR_LAT, RADAR_LON, z, x, y))
    east, north = _pixel_offsets(z, x, y, TILE, RADAR_LAT, RADAR_LON)
    ground = np.hypot(east, north)
    painted = rgba[:, :, 3] > 0
    # The echo must stop at the beam's ground projection, not at its slant range.
    assert painted.any() and not painted.all(), "this tile should straddle the sweep edge"
    assert ground[painted].max() <= edge + GATE_SPACING
    assert ground[~painted].min() >= edge - GATE_SPACING
    # Without the cos(elevation) correction the echo would have run on to ranges[-1].
    assert edge < ranges[-1] * 0.95


def test_reflectivity_clips_its_floor_but_velocity_does_not() -> None:
    azimuth, ranges, values = sweep(gates=100, fill=-30.0)
    z = 9
    x, y = tile_of(RADAR_LAT + 0.1, RADAR_LON, z)
    quiet = decode(render_tile(azimuth, ranges, values, 0.0, PRODUCTS["reflectivity"], RADAR_LAT, RADAR_LON, z, x, y))
    assert (quiet[:, :, 3] == 0).all(), "sub -10 dBZ noise should not be painted"

    values[:] = PRODUCTS["reflectivity"].visible_min
    floor = decode(render_tile(azimuth, ranges, values, 0.0, PRODUCTS["reflectivity"], RADAR_LAT, RADAR_LON, z, x, y))
    assert (floor[:, :, 3] > 0).any(), "the declared reflectivity floor is inclusive"

    values[:] = 0.0
    calm = decode(render_tile(azimuth, ranges, values, 0.0, PRODUCTS["velocity"], RADAR_LAT, RADAR_LON, z, x, y))
    assert (calm[:, :, 3] > 0).any(), "zero radial velocity is a real measurement"


@pytest.mark.parametrize("product", sorted(PRODUCTS))
def test_every_product_has_one_more_colour_than_break(product: str) -> None:
    spec = PRODUCTS[product]
    assert len(spec.colors) == len(spec.breaks) + 1
    assert spec.colors.dtype == np.uint8
    assert np.all(np.diff(spec.breaks) > 0)
    if spec.visible_min is not None:
        assert spec.visible_min <= spec.breaks[0]
    assert spec.aggregate in {"max", "min", "abs"}


def test_primary_palettes_have_fine_grained_bins_and_symmetric_velocity() -> None:
    reflectivity = PRODUCTS["reflectivity"]
    velocity = PRODUCTS["velocity"]

    assert len(reflectivity.colors) >= 16
    assert len(velocity.colors) >= 21
    assert np.array_equal(velocity.breaks, -velocity.breaks[::-1])
    center = velocity.colors[np.digitize(0.0, velocity.breaks)]
    assert center[0] == center[1] == center[2], "calm velocity should use a neutral color"


def test_reflectivity_quantization_starts_at_its_visible_floor() -> None:
    reflectivity = PRODUCTS["reflectivity"]
    value_min, _ = _value_range(reflectivity)
    assert value_min == reflectivity.visible_min
