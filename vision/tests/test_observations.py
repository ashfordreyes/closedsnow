from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path

from jsonschema import Draft202012Validator
import pytest

from conftest import CAMERA, RESORT, noise_jpeg, write_frames
from snowmaking.cli import main
from snowmaking.observations import camera_entry, summary_line, write_latest
from snowmaking.pipeline import observe_frame

SCHEMA_PATH = Path(__file__).resolve().parents[2] / "contracts" / "webcam-observation.v1.schema.json"
SCHEMA = json.loads(SCHEMA_PATH.read_text())
MOMENT = datetime(2026, 12, 7, 14, 40, tzinfo=timezone.utc)


def errors(document):
    return [e.message for e in Draft202012Validator(SCHEMA).iter_errors(document)]


def test_schema_itself_is_valid():
    Draft202012Validator.check_schema(SCHEMA)


def entry(**overrides):
    values = dict(resort=RESORT, camera=CAMERA, camera_name="Summit cam", timezone_name="America/New_York",
                  captured_at=MOMENT, image_path="raw/x.jpg", model_id=None, labels=[], reason=None)
    values.update(overrides)
    return camera_entry(**values)


def test_no_model_entry_validates_with_available_false():
    row = entry()
    assert row["available"] is False and row["reason"] == "no promoted model" and row["labels"] == []
    assert errors({"schema_version": 1, "generated_at": "2026-12-07T15:00:00Z", "cameras": [row]}) == []


def test_available_entry_has_quotable_summary():
    row = entry(model_id="model_v1_x", labels=[{"roi": "a", "label": "snowmaking", "confidence": 0.93},
                                               {"roi": "b", "label": "no_snowmaking", "confidence": 0.8}])
    assert row["available"] is True
    assert row["summary"] == (
        "Summit cam, 9:40 AM: snowmaking on (confidence 0.93). "
        "By area: a snowmaking on (0.93), b no snowmaking (0.80). "
        "Not checked: mud or bare ground, crowds, grooming."
    )
    assert errors({"schema_version": 1, "generated_at": "2026-12-07T15:00:00Z", "cameras": [row]}) == []


def test_schema_rejects_unsafe_or_inconsistent_documents():
    good = entry()
    bad_path = {**good, "image_path": "../../etc/passwd"}
    absolute = {**good, "image_path": "/var/data/x.jpg"}
    claims_available = {**good, "available": True}
    extra = {**good, "surprise": 1}
    for row in (bad_path, absolute, claims_available, extra):
        assert errors({"schema_version": 1, "generated_at": "2026-12-07T15:00:00Z", "cameras": [row]}), row


def test_summary_line_without_labels_says_so():
    assert "no camera reading" in summary_line("Summit cam", MOMENT, "America/New_York", [])


def test_latest_keeps_the_newest_frame_per_camera(paths):
    old, new = entry(), entry(captured_at=datetime(2026, 12, 7, 15, 0, tzinfo=timezone.utc))
    write_latest(paths, [new])
    write_latest(paths, [old])  # an older frame must not replace a newer one
    stored = json.loads((paths.observations / "latest.json").read_text())
    assert [c["captured_at"] for c in stored["cameras"]] == ["2026-12-07T15:00:00Z"]


def test_observe_with_no_model_writes_valid_unavailable_observation(paths, registry, tmp_path, monkeypatch, capsys):
    registry_file = tmp_path / "registry.json"
    from conftest import registry_payload

    registry_file.write_text(json.dumps(registry_payload()))
    frames = write_frames(paths, days=2)
    assert main(["observe", "--registry", str(registry_file), "--root", str(Path(__file__).resolve().parents[1])]) == 0
    stored = json.loads((paths.observations / "latest.json").read_text())
    assert errors(stored) == []
    camera = stored["cameras"][0]
    assert camera["available"] is False and camera["reason"] == "no promoted model"
    assert (paths.data_root / camera["image_path"]).is_file()
    assert camera["image_path"].endswith(frames[-1].name)


def test_wrong_size_frame_is_quarantined_not_predicted(paths, registry):
    frames = write_frames(paths, days=1, per_day=1)
    frames[0].write_bytes(noise_jpeg(9, size=(64, 64)))
    row = observe_frame(paths, registry, frames[0])
    assert row["available"] is False and "frame failed checks" in row["reason"]
    assert list((paths.quarantine / "frames").glob("*.reason.json"))
