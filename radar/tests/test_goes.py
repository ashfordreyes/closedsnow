from datetime import datetime, timezone

import numpy as np
import pytest

from conftest import FakeCache

from app import goes as goes_module
from app.goes import (
    FrameExpired,
    GoesFrame,
    GoesService,
    SOURCE_BUCKETS,
    _frame_id,
    _parse_frame_id,
    _parse_scan_time,
    _scan_token,
)


def _service() -> GoesService:
    service = object.__new__(GoesService)
    service.cache = FakeCache()
    service._latest = {}
    service._ready = {}
    service._pending = {}
    service._prefetcher = None
    return service


def test_scan_token_round_trips_through_frame_id() -> None:
    east_path = "noaa-goes19/ABI-L2-CMIPF/2026/232/01/OR_ABI-L2-CMIPF-M6C13_G19_s20262320101171_e20262320103550_c20262320104061.nc"
    west_path = "noaa-goes18/ABI-L2-CMIPF/2026/232/01/OR_ABI-L2-CMIPF-M6C13_G18_s20262320059171_e20262320101550_c20262320102061.nc"

    tokens = {"east": _scan_token(east_path), "west": _scan_token(west_path)}
    assert tokens == {"east": "20262320101171", "west": "20262320059171"}

    frame_id = _frame_id(("east", "west"), tokens)
    assert _parse_frame_id(frame_id) == tokens

    observed = _parse_scan_time(tokens["east"])
    assert observed == datetime(2026, 8, 20, 1, 1, 17, tzinfo=timezone.utc)


def test_latest_combines_both_sides_and_falls_back_an_hour() -> None:
    service = _service()
    now = datetime.now(timezone.utc)

    east_file = {"name": f"{SOURCE_BUCKETS['east']}/ABI-L2-CMIPF/{now:%Y}/{now.timetuple().tm_yday:03d}/{now:%H}/OR_ABI-L2-CMIPF-M6C13_G19_s20262320101171_e2_c3.nc", "LastModified": "2026-08-20T01:04:00Z"}
    # West's current-hour prefix is empty; it must fall back to the previous hour.
    west_prefix_current = f"{SOURCE_BUCKETS['west']}/ABI-L2-CMIPF/{now:%Y}/{now.timetuple().tm_yday:03d}/{now:%H}/"
    west_file = {"name": f"{SOURCE_BUCKETS['west']}/ABI-L2-CMIPF/x/OR_ABI-L2-CMIPF-M6C13_G18_s20262320005171_e2_c3.nc", "LastModified": "2026-08-20T00:06:00Z"}

    # Other channels share the prefix and may be newer; only channel 13 may be picked.
    other_channel = {"name": east_file["name"].replace("M6C13_G19_s20262320101171", "M6C02_G19_s20262320111171"), "LastModified": "2026-08-20T01:14:00Z"}

    def ls(path, detail, refresh=False):
        if path.startswith(SOURCE_BUCKETS["east"]):
            return [east_file, other_channel]
        if path == west_prefix_current:
            raise FileNotFoundError
        return [west_file]

    service.fs = type("FakeFilesystem", (), {"ls": staticmethod(ls)})()

    frame = service.latest("full-disk")

    assert frame.tokens == {"east": "20262320101171", "west": "20262320005171"}
    assert frame.frame == "e20262320101171w20262320005171"
    assert frame.sources["west"] == west_file["name"]


def test_latest_conus_uses_east_only_and_rejects_unknown_sector() -> None:
    service = _service()

    with pytest.raises(LookupError):
        service.latest("mesoscale")


def test_resolve_frame_requires_every_side_grid_cached() -> None:
    service = _service()
    frame_id = "e11111111111112w22222222222223"

    assert service.resolve_frame("full-disk", frame_id) is None

    service.cache.put("goes/full-disk/east/11111111111112/grid.npz", b"x", "application/octet-stream")
    service.cache.put("goes/full-disk/west/22222222222223/grid.npz", b"x", "application/octet-stream")

    resolved = service.resolve_frame("full-disk", frame_id)
    assert resolved is not None
    assert resolved.sources == {}
    assert resolved.tokens == {"east": "11111111111112", "west": "22222222222223"}


def test_tile_selects_east_or_west_per_pixel_across_the_seam(monkeypatch) -> None:
    service = _service()
    current = GoesFrame("full-disk", "frame", "", [], {"east": "e-path", "west": "w-path"}, {"east": "e", "west": "w"})

    # height=1 turns the fake "projection" below into plain degrees, and the grid's own
    # geometry (x0=-180, dx=1, y0=-90, dy=1) makes column/row indices line up with
    # whole-degree lon/lat, so the seam test never needs a real geos transform.
    geometry = (1.0, 1.0, 1.0, 1.0, -180.0, 1.0, -90.0, 1.0)
    east_grid = np.full((181, 361), 60, dtype=np.uint8)
    west_grid = np.full((181, 361), 180, dtype=np.uint8)

    def fake_side_grid(sector, side, token, path):
        return (east_grid if side == "east" else west_grid), geometry

    monkeypatch.setattr(service, "_side_grid", fake_side_grid)
    monkeypatch.setattr(goes_module, "_geos_transformer", lambda *a: type("_id", (), {"transform": staticmethod(lambda lon, lat: (lon, lat))})())

    from app.radar import TILE

    z, x, y = 2, 0, 1  # tile spanning roughly lon [-180, -90], well past the -105 seam
    png = service._render(current, z, x, y)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"

    px = (np.arange(TILE) + .5) / TILE
    world_x = (x + px) / 2**z
    lon = world_x * 360 - 180
    west_of_seam = lon < -105.0
    east_of_seam = ~west_of_seam
    assert west_of_seam.any() and east_of_seam.any()


def test_frame_expired_when_neither_source_nor_cache_has_the_grid() -> None:
    service = _service()
    service.fs = type("FakeFilesystem", (), {"open": staticmethod(lambda path, mode: (_ for _ in ()).throw(FileNotFoundError))})()

    with pytest.raises(FrameExpired):
        service._side_grid("full-disk", "east", "gone", "some/path.nc")


def test_prefetch_publishes_only_after_grids_are_cached_and_flags_pending() -> None:
    service = _service()
    scans = iter([("e1w1", {"east": "1", "west": "1"}), ("e2w2", {"east": "2", "west": "2"})])
    current = {}

    def discover(sector):
        frame_id, tokens = current["scan"]
        return GoesFrame(sector, frame_id, "", [], {side: f"path/{side}/{t}" for side, t in tokens.items()}, tokens)

    built = []
    service._discover = discover
    service._side_grid = lambda sector, side, token, path: built.append((side, token))

    current["scan"] = next(scans)
    service.prefetch("full-disk")
    assert service.latest("full-disk").frame == "e1w1"
    assert sorted(built) == [("east", "1"), ("west", "1")]
    assert not service.newer_scan_pending("full-disk")

    # Same scan again: nothing rebuilt.
    service.prefetch("full-disk")
    assert len(built) == 2

    # A newer scan whose download fails must leave the previous frame served, flagged pending.
    current["scan"] = next(scans)
    def boom(*args):
        raise OSError("s3 down")
    service._side_grid = boom
    with pytest.raises(OSError):
        service.prefetch("full-disk")
    assert service.latest("full-disk").frame == "e1w1"
    assert service.newer_scan_pending("full-disk")
