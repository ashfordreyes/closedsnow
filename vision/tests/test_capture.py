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


def jittered_registry(**capture) -> ConfigurationRegistry:
    payload = registry_payload()
    payload["cameras"][0]["capture"].update(interval_minutes=10, max_interval_minutes=20, daylight_only=False, **capture)
    return ConfigurationRegistry.from_dict(payload)


def test_jittered_camera_waits_a_random_10_to_20_minutes(paths):
    import random

    registry = jittered_registry()
    camera = FakeCamera(*(noise_jpeg(seed) for seed in range(60)))
    assert capture_once(registry, paths, fetch=camera, now=NOON, rng=random.Random(1))[0].status == "saved"
    due_file = paths.raw / RESORT / CAMERA / ".next_due"
    wait = (datetime.fromisoformat(due_file.read_text().strip()) - NOON).total_seconds() / 60
    assert 10 <= wait <= 20
    from datetime import timedelta

    assert capture_once(registry, paths, fetch=camera, now=NOON + timedelta(minutes=9))[0].status == "not_due"
    assert len(camera.calls) == 1
    assert capture_once(registry, paths, fetch=camera, now=NOON + timedelta(minutes=21))[0].status == "saved"


def test_gaps_stay_in_range_and_vary(paths):
    import random

    registry = jittered_registry()
    camera = FakeCamera(*(noise_jpeg(seed) for seed in range(40)))
    rng = random.Random(7)
    gaps = set()
    from datetime import timedelta

    now = NOON
    for _ in range(40):
        capture_once(registry, paths, fetch=camera, now=now, rng=rng)
        due = datetime.fromisoformat((paths.raw / RESORT / CAMERA / ".next_due").read_text().strip())
        gaps.add(round((due - now).total_seconds()))
        assert 600 <= (due - now).total_seconds() <= 1200
        now = due + timedelta(seconds=1)  # capture truncates to whole seconds
    assert len(gaps) > 30


def test_jittered_camera_is_captured_at_night_and_errors_reschedule(paths):
    registry = jittered_registry()
    camera = FakeCamera(noise_jpeg(1))
    assert capture_once(registry, paths, fetch=camera, now=MIDNIGHT)[0].status == "saved"

    def boom(url, agent, timeout):
        raise OSError("down")

    from datetime import timedelta

    assert capture_once(registry, paths, fetch=boom, now=MIDNIGHT + timedelta(minutes=30))[0].status == "error"
    assert capture_once(registry, paths, fetch=boom, now=MIDNIGHT + timedelta(minutes=31))[0].status == "not_due"


def test_camera_without_max_interval_is_captured_every_run(registry, paths):
    camera = FakeCamera(noise_jpeg(1), noise_jpeg(2))
    assert capture_once(registry, paths, fetch=camera, now=NOON)[0].status == "saved"
    assert capture_once(registry, paths, fetch=camera, now=NOON.replace(minute=1))[0].status == "saved"
    assert not (paths.raw / RESORT / CAMERA / ".next_due").exists()


def test_registry_accepts_empty_rois_and_rejects_bad_max_interval():
    import pytest
    from snowmaking.registry import RegistryError

    payload = registry_payload()
    payload["cameras"][0]["views"][0]["rois"] = []
    ConfigurationRegistry.from_dict(payload)
    payload["cameras"][0]["capture"]["max_interval_minutes"] = 5  # below interval_minutes (15)
    with pytest.raises(RegistryError):
        ConfigurationRegistry.from_dict(payload)
