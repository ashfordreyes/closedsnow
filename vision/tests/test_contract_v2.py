"""webcam-observation.v2: plume labels plus an optional whole-frame scene result (ADR-0041)."""

from __future__ import annotations

import copy
import json
from pathlib import Path

from jsonschema import Draft202012Validator
import pytest

CONTRACTS = Path(__file__).resolve().parents[2] / "contracts"
V1 = json.loads((CONTRACTS / "webcam-observation.v1.schema.json").read_text())
V2 = json.loads((CONTRACTS / "webcam-observation.v2.schema.json").read_text())

PLUME_ONLY = {
    "resort": "massanutten",
    "camera": "summit",
    "captured_at": "2026-12-07T14:40:00Z",
    "image_path": "raw/x.jpg",
    "available": True,
    "reason": None,
    "model_id": "plume-1",
    "labels": [{"roi": "area1", "label": "snowmaking", "confidence": 0.93}],
    "summary": "Summit cam, 9:40 AM: snowmaking on (confidence 0.93).",
}
SCENE = {
    "available": True,
    "reason": None,
    "model_id": "scene-1",
    "image_width": 1920,
    "image_height": 1080,
    "attributes": [
        {"name": "bare_ground", "value": "some", "confidence": 0.81},
        {"name": "natural_snow_cover", "value": "patchy", "confidence": 0.7},
        {"name": "snowcat_present", "value": "absent", "confidence": 0.9},
    ],
    "detections": [
        {"class": "skier", "box": [100, 200, 130, 260], "confidence": 0.88},
        {"class": "skier", "box": [900, 640, 925, 700], "confidence": 0.61},
    ],
    "counts": {"skier": 2},
}
NO_SCENE_MODEL = {
    "available": False,
    "reason": "no promoted scene model",
    "model_id": None,
    "image_width": 1920,
    "image_height": 1080,
    "attributes": [],
    "detections": [],
    "counts": {},
}


def document(version: int, camera: dict) -> dict:
    return {"schema_version": version, "generated_at": "2026-12-07T15:00:00Z", "cameras": [camera]}


def errors(doc: dict) -> list[str]:
    return [e.message for e in Draft202012Validator(V2).iter_errors(doc)]


def with_scene(scene: dict) -> dict:
    return document(2, {**PLUME_ONLY, "scene": scene})


def test_v2_schema_is_valid():
    Draft202012Validator.check_schema(V2)


def test_v2_accepts_plume_only_camera():
    assert errors(document(2, PLUME_ONLY)) == []


def test_v2_accepts_scene_with_attributes_and_boxes():
    assert errors(with_scene(SCENE)) == []


def test_v2_accepts_scene_with_no_model_and_zero_counts_as_a_reading():
    assert errors(with_scene(NO_SCENE_MODEL)) == []
    quiet = {**SCENE, "detections": [], "counts": {"skier": 0}}
    assert errors(with_scene(quiet)) == []


def test_v2_rejects_v1_version_number_and_v1_rejects_scene():
    assert errors(document(1, PLUME_ONLY))
    assert [e.message for e in Draft202012Validator(V1).iter_errors(document(1, {**PLUME_ONLY, "scene": SCENE}))]


@pytest.mark.parametrize(
    "mutate",
    [
        lambda s: s.update(model_id=None),  # available needs a model
        lambda s: s.update(reason="why"),  # available must not carry a reason
        lambda s: s["attributes"][0].update(name="mud"),  # unknown attribute
        lambda s: s["attributes"][0].update(value="plenty"),  # unknown value
        lambda s: s["attributes"][0].update(confidence=1.5),
        lambda s: s["detections"][0].update(**{"class": "dog"}),
        lambda s: s["detections"][0].update(box=[1, 2, 3]),  # box needs 4 numbers
        lambda s: s["detections"][0].update(box=[-1, 0, 5, 5]),
        lambda s: s["counts"].update(skier=-1),
        lambda s: s["counts"].update(dog=1),
        lambda s: s.update(extra=1),
        lambda s: s.pop("counts"),
    ],
)
def test_v2_rejects_bad_scene(mutate):
    scene = copy.deepcopy(SCENE)
    mutate(scene)
    assert errors(with_scene(scene))


@pytest.mark.parametrize(
    "mutate",
    [
        lambda s: s.update(reason=None),  # unavailable needs a reason
        lambda s: s.update(counts={"skier": 0}),  # unavailable carries no readings
        lambda s: s.update(attributes=[SCENE["attributes"][0]]),
        lambda s: s.update(detections=[SCENE["detections"][0]]),
    ],
)
def test_v2_unavailable_scene_carries_no_readings(mutate):
    scene = copy.deepcopy(NO_SCENE_MODEL)
    mutate(scene)
    assert errors(with_scene(scene))
