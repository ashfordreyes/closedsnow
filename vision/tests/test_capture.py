from __future__ import annotations

from datetime import datetime, timezone
import json

from conftest import CAMERA, RESORT, noise_jpeg, registry_payload
from snowmaking.capture import capture_once, frame_filename, frame_path, parse_frame_time, sun_elevation_deg
from snowmaking.registry import ConfigurationRegistry

NOON = datetime(2026, 12, 7, 17, 0, tzinfo=timezone.utc)  # 12:00 local, sun up
MIDNIGHT = datetime(2026, 12, 7, 5, 0, tzinfo=timezone.utc)  # midnight local


class FakeCamera:
    def __init__(self, *payloads: bytes):
        self.payloads = list(payloads)
        self.calls: list[tuple[str, str]] = []

    def __call__(self, url, user_agent, timeout):
        self.calls.append((url, user_agent))
        return self.payloads.pop(0)


def test_file_naming_and_folder_layout(paths):
    moment = datetime(2026, 12, 7, 17, 5, 9, tzinfo=timezone.utc)
    assert frame_filename(RESORT, CAMERA, moment) == f"{RESORT}_{CAMERA}_2026-12-07T17-05-09Z.jpg"
    target = frame_path(paths.raw, RESORT, CAMERA, moment)
    assert target.relative_to(paths.raw).as_posix() == f"{RESORT}/{CAMERA}/2026/12/07/{RESORT}_{CAMERA}_2026-12-07T17-05-09Z.jpg"
    assert parse_frame_time(target) == moment


def test_sun_elevation_is_sane():
    assert sun_elevation_deg(38.4, -78.76, NOON) > 20
    assert sun_elevation_deg(38.4, -78.76, MIDNIGHT) < -20
    summer_noon = datetime(2026, 6, 21, 16, 40, tzinfo=timezone.utc)
    assert 70 < sun_elevation_deg(38.4, -78.76, summer_noon) < 80


def test_saves_then_skips_identical_frame_then_saves_new_one(registry, paths):
    first, other = noise_jpeg(1), noise_jpeg(2)
    camera = FakeCamera(first, first, other)
    saved = capture_once(registry, paths, fetch=camera, now=NOON)[0]
    assert saved.status == "saved" and saved.path
    assert (paths.raw / RESORT / CAMERA).is_dir()
    same = capture_once(registry, paths, fetch=camera, now=NOON.replace(minute=15))[0]
    assert same.status == "skipped_duplicate"
    newer = capture_once(registry, paths, fetch=camera, now=NOON.replace(minute=30))[0]
    assert newer.status == "saved"
    assert len(list(paths.raw.rglob("*.jpg"))) == 2
    assert all("ClosedSnow" in agent for _url, agent in camera.calls)


def test_night_frames_are_not_even_fetched(registry, paths):
    camera = FakeCamera(noise_jpeg(1))
    result = capture_once(registry, paths, fetch=camera, now=MIDNIGHT)[0]
    assert result.status == "skipped_night"
    assert camera.calls == []
    assert not paths.raw.exists()


def test_no_url_means_no_request(paths):
    registry = ConfigurationRegistry.from_dict(registry_payload(url=None))
    camera = FakeCamera()
    result = capture_once(registry, paths, fetch=camera, now=NOON)[0]
    assert result.status == "no_url" and camera.calls == []


def test_non_image_goes_to_quarantine_with_reason(registry, paths):
    result = capture_once(registry, paths, fetch=FakeCamera(b"<html>not a camera</html>"), now=NOON)[0]
    assert result.status == "quarantined"
    reasons = list(paths.quarantine.rglob("*.reason.json"))
    assert reasons and "not a readable image" in json.loads(reasons[0].read_text())["reason"]
    assert not list(paths.raw.rglob("*.jpg"))


def test_fetch_errors_are_reported_not_raised(registry, paths):
    def broken(url, agent, timeout):
        raise TimeoutError("camera is slow")

    result = capture_once(registry, paths, fetch=broken, now=NOON)[0]
    assert result.status == "error" and "camera is slow" in result.detail
