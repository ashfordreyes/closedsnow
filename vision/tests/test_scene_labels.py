"""Box-label rules for the scene labeler: counts, confirmation, storage, schema fit."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from snowmaking.scene_labels import (
    MIN_BOX_SIDE,
    SCENE_CLASSES,
    Box,
    FrameLabels,
    SceneLabelError,
    SceneLabelStore,
    image_to_view,
    make_box,
    view_to_image,
)

W, H = 1280, 720


def frame() -> FrameLabels:
    return FrameLabels("a.jpg", W, H)


def skier(x: int = 100, y: int = 100, size: int = 20) -> Box:
    return make_box("skier", (x, y), (x + size, y + size), W, H)


def test_classes_match_the_v2_schema():
    schema = json.loads((Path(__file__).resolve().parents[2] / "contracts" / "webcam-observation.v2.schema.json").read_text())
    detection_classes = schema["$defs"]["scene"]["properties"]["detections"]["items"]["properties"]["class"]["enum"]
    assert list(SCENE_CLASSES) == detection_classes


def test_each_skier_box_is_one_skier():
    labels = frame()
    for offset in (0, 50, 100):
        labels.add(skier(100 + offset))
    labels.add(make_box("snowcat", (500, 500), (600, 560), W, H))
    assert labels.skier_count == 3
    assert labels.counts() == {"skier": 3, "snowcat": 1, "debris": 0}


def test_zero_skiers_is_a_reading_only_after_confirmation():
    labels = frame()
    assert labels.skier_count == 0 and not labels.confirmed
    labels.confirm("sam", "2026-12-07T12:00:00Z")
    assert labels.confirmed and labels.counts()["skier"] == 0


def test_editing_withdraws_confirmation():
    labels = frame()
    labels.confirm("sam")
    labels.add(skier())
    assert not labels.confirmed
    labels.confirm("sam")
    labels.undo()
    assert not labels.confirmed
    labels.confirm("sam")
    labels.clear()
    assert not labels.confirmed


def test_confirm_needs_a_reviewer():
    with pytest.raises(SceneLabelError):
        frame().confirm("  ")


def test_box_is_normalised_and_clamped_to_the_frame():
    box = make_box("skier", (300.4, 200.6), (250.0, -40.0), W, H)
    assert box.coords == (250, 0, 300, 201)
    assert make_box("skier", (W - 10, H - 10), (W + 500, H + 500), W, H).coords == (W - 10, H - 10, W, H)


def test_a_click_or_sliver_is_not_a_box():
    with pytest.raises(SceneLabelError):
        make_box("skier", (10, 10), (10, 10), W, H)
    with pytest.raises(SceneLabelError):
        make_box("skier", (10, 10), (10 + MIN_BOX_SIDE - 1, 90), W, H)
    make_box("skier", (10, 10), (10 + MIN_BOX_SIDE, 10 + MIN_BOX_SIDE), W, H)


def test_unknown_class_is_refused():
    with pytest.raises(SceneLabelError):
        make_box("snowboarder", (0, 0), (50, 50), W, H)


def test_box_outside_frame_cannot_be_added():
    with pytest.raises(SceneLabelError):
        frame().add(Box("skier", 0, 0, W + 1, 20))


def test_right_click_removes_the_smallest_box_under_the_point():
    labels = frame()
    big = make_box("snowcat", (100, 100), (400, 300), W, H)
    small = make_box("skier", (150, 150), (170, 190), W, H)
    labels.add(big)
    labels.add(small)
    assert labels.remove_at(160, 160) is small
    assert labels.boxes == [big]
    assert labels.remove_at(900, 600) is None


def test_duplicate_boxes_are_removed_one_at_a_time():
    labels = frame()
    labels.add(skier())
    labels.add(skier())
    labels.remove_at(105, 105)
    assert labels.skier_count == 1


def test_view_and_image_coordinates_round_trip():
    for scale in (0.25, 0.5, 1.0, 2.5):
        view = image_to_view(333, 222, scale)
        assert view_to_image(*view, scale) == pytest.approx((333, 222))
    with pytest.raises(SceneLabelError):
        view_to_image(1, 1, 0)


def test_record_round_trips_and_carries_scope_and_counts():
    labels = frame()
    labels.add(skier())
    labels.confirm("sam", "2026-12-07T12:00:00Z")
    record = labels.to_dict()
    assert record["scope"] == "frame" and record["counts"] == {"skier": 1, "snowcat": 0, "debris": 0}
    assert record["boxes"] == [{"class": "skier", "box": [100, 100, 120, 120]}]
    assert FrameLabels.from_dict(record) == labels


@pytest.mark.parametrize(
    "mutate",
    [
        lambda r: r["boxes"].append({"class": "dog", "box": [1, 1, 20, 20]}),
        lambda r: r["boxes"].append({"class": "skier", "box": [10, 10, 5, 20]}),
        lambda r: r["boxes"].append({"class": "skier", "box": [0, 0, W + 1, 20]}),
        lambda r: r.update(scope="roi"),
        lambda r: r.pop("image_width"),
    ],
)
def test_bad_records_are_rejected(mutate):
    record = frame().to_dict()
    mutate(record)
    with pytest.raises(SceneLabelError):
        FrameLabels.from_dict(record)


def test_store_saves_and_reloads(tmp_path):
    path = tmp_path / "labels" / "scene_labels.json"
    store = SceneLabelStore(path)
    labels = store.frame("a.jpg", W, H)
    labels.add(skier())
    labels.confirm("sam", "2026-12-07T12:00:00Z")
    store.frame("b.jpg", W, H).add(skier(300))
    store.save()
    again = SceneLabelStore(path)
    assert set(again.frames) == {"a.jpg", "b.jpg"}
    assert set(again.confirmed()) == {"a.jpg"}
    assert again.summary() == {"frames_confirmed": 1, "skier_boxes": 1, "snowcat_boxes": 0, "debris_boxes": 0}
    assert list(path.parent.glob("*.tmp")) == []


def test_unreadable_store_is_never_overwritten(tmp_path):
    path = tmp_path / "scene_labels.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(SceneLabelError):
        SceneLabelStore(path)
    assert path.read_text(encoding="utf-8") == "{not json"


def test_store_rejects_a_key_that_disagrees_with_the_record(tmp_path):
    path = tmp_path / "scene_labels.json"
    path.write_text(json.dumps({"other.jpg": frame().to_dict()}), encoding="utf-8")
    with pytest.raises(SceneLabelError):
        SceneLabelStore(path)


def test_frame_size_change_is_refused_not_silently_rescaled(tmp_path):
    store = SceneLabelStore(tmp_path / "s.json")
    store.frame("a.jpg", W, H)
    with pytest.raises(SceneLabelError):
        store.frame("a.jpg", W // 2, H // 2)


def test_resume_points_at_first_unconfirmed_frame(tmp_path):
    store = SceneLabelStore(tmp_path / "s.json")
    names = ["a.jpg", "b.jpg", "c.jpg"]
    store.frame("a.jpg", W, H).confirm("sam")
    store.frame("b.jpg", W, H)  # opened but never confirmed
    assert store.first_unconfirmed(names) == 1
    store.frame("b.jpg", W, H).confirm("sam")
    store.frame("c.jpg", W, H).confirm("sam")
    assert store.first_unconfirmed(names) == 2
    assert store.first_unconfirmed([]) == 0


def test_confirmed_zero_count_validates_against_the_v2_scene_schema():
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads((Path(__file__).resolve().parents[2] / "contracts" / "webcam-observation.v2.schema.json").read_text())
    labels = frame()
    labels.add(skier())
    labels.confirm("sam")
    scene = {
        "available": True,
        "reason": None,
        "model_id": "human-labels",
        "image_width": labels.image_width,
        "image_height": labels.image_height,
        "attributes": [],
        "detections": [{"class": b.cls, "box": list(b.coords), "confidence": 1.0} for b in labels.boxes],
        "counts": labels.counts(),
    }
    jsonschema.validate(scene, {"$defs": schema["$defs"], "$ref": "#/$defs/scene"})
