"""check_webcam: reads vision's observations/latest.json (schema v1 or v2), ADR-0041."""

import json
from datetime import datetime, timezone

import pytest
from pydantic_ai.mcp import MCPToolset
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import FunctionModel

from guide import tools
from guide.harness import FALLBACK, Harness
from guide.mcp_server import server

NOW = datetime(2026, 12, 7, 15, 40, tzinfo=timezone.utc)  # one hour after the frames below
NO_MODEL = {
    "resort": "massanutten", "camera": "summit", "captured_at": "2026-12-07T14:40:00Z", "image_path": "raw/a.jpg",
    "available": False, "reason": "no promoted model", "model_id": None, "labels": [],
    "summary": "Summit cam, 9:40 AM: no camera reading (no promoted model).",
}
PLUME = {
    **NO_MODEL, "available": True, "reason": None, "model_id": "plume-1",
    "labels": [{"roi": "area1", "label": "snowmaking", "confidence": 0.93}],
    "summary": "Summit cam, 9:40 AM: snowmaking on (confidence 0.93). By area: area1 snowmaking on (0.93). "
               "Not checked: mud or bare ground, crowds, grooming.",
}
SCENE = {
    "available": True, "reason": None, "model_id": "scene-1", "image_width": 1920, "image_height": 1080,
    "attributes": [
        {"name": "bare_ground", "value": "some", "confidence": 0.81},
        {"name": "natural_snowfall", "value": "unknown", "confidence": 0.4},
    ],
    "detections": [{"class": "skier", "box": [1, 2, 3, 4], "confidence": 0.9}] * 12,
    "counts": {"skier": 12},
}


@pytest.fixture
def observations(tmp_path, monkeypatch):
    monkeypatch.setenv("CLOSEDSNOW_OBSERVATIONS", str(tmp_path))

    def write(*cameras, version=2):
        (tmp_path / "latest.json").write_text(
            json.dumps({"schema_version": version, "generated_at": "2026-12-07T14:41:00Z", "cameras": list(cameras)})
        )

    return write


def test_no_file_or_corrupt_file_says_so(tmp_path, monkeypatch):
    monkeypatch.setenv("CLOSEDSNOW_OBSERVATIONS", str(tmp_path))
    assert tools.check_webcam("massanutten").reason == "No webcam readings have been written yet."
    (tmp_path / "latest.json").write_text("{not json")
    assert tools.check_webcam("massanutten").reason == "The webcam readings file could not be read."


def test_unsupported_version_is_not_guessed(observations):
    observations(PLUME, version=3)
    assert tools.check_webcam("massanutten").available is False


def test_v1_no_model_is_unavailable_with_the_producers_reason(observations):
    observations(NO_MODEL, version=1)
    reading = tools.check_webcam("massanutten", now=NOW)
    assert (reading.available, reading.reason, reading.age_minutes) == (False, "no promoted model", 60)


def test_v1_plume_reading_has_age_and_dynamic_not_checked(observations):
    observations(PLUME, version=1)
    reading = tools.check_webcam("massanutten", now=NOW)
    assert reading.available and reading.scene is None
    assert (reading.age_minutes, reading.age_hours) == (60, 1.0)
    assert reading.plume_labels[0]["confidence"] == 0.93
    assert "Not checked" not in reading.summary
    assert reading.not_checked == (
        "Not checked: crowds, mud or bare ground, falling natural snow, snowcats, debris, grooming."
    )


def test_v2_scene_reading_reports_count_and_narrows_not_checked(observations):
    observations({**PLUME, "scene": SCENE})
    reading = tools.check_webcam("massanutten", now=NOW)
    assert reading.scene.skier_count == 12
    assert reading.scene.attributes == {"bare_ground": "some"}  # unknown values are dropped
    assert "crowds" not in reading.not_checked and "mud or bare ground" not in reading.not_checked
    assert "falling natural snow" in reading.not_checked  # its value was unknown


def test_scene_only_camera_is_available_and_zero_skiers_is_a_reading(observations):
    quiet = {**SCENE, "detections": [], "counts": {"skier": 0}}
    observations({**NO_MODEL, "scene": quiet})
    reading = tools.check_webcam("massanutten", now=NOW)
    assert reading.available and reading.scene.skier_count == 0 and reading.plume_labels == []


def test_unavailable_scene_leaves_crowd_unchecked(observations):
    gone = {**SCENE, "available": False, "reason": "no promoted scene model", "model_id": None,
            "attributes": [], "detections": [], "counts": {}}
    observations({**PLUME, "scene": gone})
    reading = tools.check_webcam("massanutten", now=NOW)
    assert reading.scene is None and reading.not_checked.startswith("Not checked: crowds")


def test_picks_newest_camera_or_the_named_one(observations):
    older = {**PLUME, "camera": "base", "captured_at": "2026-12-07T13:00:00Z"}
    observations(older, PLUME)
    assert tools.check_webcam("massanutten").camera == "summit"
    assert tools.check_webcam("massanutten", "base").camera == "base"
    other = tools.check_webcam("massanutten", "nope")
    assert other.available is False and "camera nope" in other.reason
    assert tools.check_webcam("wintergreen").available is False


def scripted(*answers):
    queue = list(answers)

    def model(messages, info):
        if not any(isinstance(p, ToolReturnPart) for m in messages for p in m.parts):
            return ModelResponse(parts=[ToolCallPart("check_webcam", {"resort": "massanutten"})])
        return ModelResponse(parts=[TextPart(queue.pop(0))])

    return FunctionModel(model)


async def test_answer_quotes_the_count_but_cannot_invent_one(observations):
    observations({**PLUME, "scene": SCENE})
    good = await Harness(scripted("The summit cam shows 12 skiers."), [MCPToolset(server)]).run(
        [{"role": "user", "content": "how busy?"}]
    )
    assert good.verified and good.tool_calls[0]["tool"] == "check_webcam"
    bad = await Harness(scripted("About 40 skiers.", "About 40 skiers."), [MCPToolset(server)]).run(
        [{"role": "user", "content": "how busy?"}]
    )
    assert not bad.verified and bad.answer == FALLBACK


def test_reading_links_the_frame_and_app_serves_it(observations, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from guide.app import create_app

    frames = tmp_path / "vision"
    (frames / "raw").mkdir(parents=True)
    (frames / "raw" / "a.jpg").write_bytes(b"jpeg")
    (frames / "secret.jpg").write_bytes(b"no")
    monkeypatch.setenv("CLOSEDSNOW_VISION_DATA", str(frames))
    observations(PLUME)
    assert tools.check_webcam("massanutten", now=NOW).image_url == "/api/v1/webcam/raw/a.jpg"
    client = TestClient(create_app(allow_anonymous=False, verify_token=lambda token: None))
    assert client.get("/api/v1/webcam/raw/a.jpg").status_code == 401
    ok = client.get("/api/v1/webcam/raw/a.jpg", headers={"Authorization": "Bearer t"})
    assert (ok.status_code, ok.content) == (200, b"jpeg")
    for bad in ("secret.jpg", "raw/../secret.jpg", "raw/missing.jpg"):
        assert client.get(f"/api/v1/webcam/{bad}", headers={"Authorization": "Bearer t"}).status_code == 404
