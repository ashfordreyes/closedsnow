from fastapi import Response

from app.main import latest
from app.radar import Frame, _root_altitude


def test_root_altitude_prefers_the_volumes_own_finite_value() -> None:
    class Node:
        values = 231.4

    class Root:
        altitude = Node()

    assert _root_altitude(Root(), "KFCX") == 231.4


def test_root_altitude_falls_back_to_override_when_volume_lacks_it() -> None:
    class Root:
        altitude = None

    assert _root_altitude(Root(), "KFCX") == 876


def test_root_altitude_falls_back_to_override_when_volume_value_is_non_finite() -> None:
    class Node:
        values = float("nan")

    class Root:
        altitude = Node()

    assert _root_altitude(Root(), "KFCX") == 876


def test_root_altitude_is_none_for_an_unknown_station_with_no_volume_value() -> None:
    class Root:
        altitude = None

    assert _root_altitude(Root(), "KXXX") is None


def test_latest_response_includes_altitude_m(monkeypatch) -> None:
    frame = Frame(
        "KTLX", "frame1", "2026-01-01T00:00:00Z", 35.33, -97.28,
        [{"id": "sweep_0", "elevation_deg": 0.5, "products": ["reflectivity"], "mode": "surveillance", "range_max_m": 230000.0}],
        altitude_m=370.0,
    )

    class FakeRadar:
        def latest(self, station: str) -> Frame:
            return frame

    monkeypatch.setattr("app.main.radar", FakeRadar())

    body = latest("KTLX", Response())

    assert body["altitude_m"] == 370.0


def test_latest_response_omits_nothing_when_altitude_is_unknown(monkeypatch) -> None:
    frame = Frame(
        "KTLX", "frame1", "2026-01-01T00:00:00Z", 35.33, -97.28,
        [{"id": "sweep_0", "elevation_deg": 0.5, "products": ["reflectivity"], "mode": "surveillance", "range_max_m": 230000.0}],
    )

    class FakeRadar:
        def latest(self, station: str) -> Frame:
            return frame

    monkeypatch.setattr("app.main.radar", FakeRadar())

    body = latest("KTLX", Response())

    assert body["altitude_m"] is None
