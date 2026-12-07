"""TensorFlow tests (run in the one CI job that installs the ml extra). No real training data."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pytestmark = pytest.mark.ml
tf = pytest.importorskip("tensorflow", reason="needs the 'ml' extra: uv sync --extra ml")

from conftest import CAMERA, RESORT, noise_jpeg, write_frames, write_labels  # noqa: E402
from snowmaking.adapters.local import LocalFileStorage, SQLiteMetadataStore  # noqa: E402
from snowmaking.bundle import build_bundle  # noqa: E402
from snowmaking.candidates import active_model_pointer_name, promote_candidate, publish_candidate, record_candidate_evaluation  # noqa: E402
from snowmaking.labels import SEMANTIC_LABELS  # noqa: E402
from snowmaking.modelcard import MODEL_KIND, ModelCard, ModelCardError, write_card  # noqa: E402
from snowmaking.observations import write_latest  # noqa: E402
from snowmaking.pipeline import observe_frame  # noqa: E402


def tiny_model_dir(folder: Path, *, tensorflow_version: str | None = None) -> Path:
    """A real but untrained Keras model with the right input and output shapes."""

    folder.mkdir(parents=True)
    inputs = tf.keras.Input(shape=(224, 224, 3))
    x = tf.keras.layers.GlobalAveragePooling2D()(inputs)
    outputs = tf.keras.layers.Dense(len(SEMANTIC_LABELS), activation="softmax")(x)
    tf.keras.Model(inputs, outputs).save(folder / "model.keras")
    write_card(folder, ModelCard(
        model_id="tiny", created_at="2026-12-07T12:00:00Z", dataset_manifest_sha256="b" * 64,
        label_schema_version="semantic-labels-v1", tensorflow_version=tensorflow_version or tf.__version__,
        keras_version=tf.keras.__version__, input_size=(224, 224), classes=tuple(SEMANTIC_LABELS),
        metrics={"test": {"accuracy": 1.0}}, roi_names=("a", "b"), camera_view_ids=("view1",), image_dimensions=(200, 100),
    ))
    return folder


def promote(paths, model_dir: Path) -> str:
    from snowmaking.modelcard import read_card

    card = read_card(model_dir)
    with SQLiteMetadataStore(paths.metadata_db) as metadata:
        candidate = publish_candidate(
            model_dir, model_kind=MODEL_KIND, lineage=card.lineage(),
            storage=LocalFileStorage(paths.data_root / "artifacts"), metadata=metadata,
        )
        candidate_id = candidate["candidate_id"]
        record_candidate_evaluation(candidate_id, {
            "passed": True, "test_manifest_id": "m1", "metrics": {}, "gates": {}, "evaluator_version": "t",
        }, metadata=metadata)
        promote_candidate(
            candidate_id, pointer_name=active_model_pointer_name(MODEL_KIND, "view1"), approval=candidate_id,
            expected_active_id=None, metadata=metadata, reason="test",
        )
    return candidate_id


def test_promoted_model_produces_available_observation(paths, registry, tmp_path):
    frames = write_frames(paths, days=1, per_day=1)
    promote(paths, tiny_model_dir(tmp_path / "tiny"))
    row = observe_frame(paths, registry, frames[0])
    assert row["available"] is True and row["reason"] is None and row["model_id"] == "tiny"
    assert {label["roi"] for label in row["labels"]} == {"a", "b"}
    assert all(0 <= label["confidence"] <= 1 and label["label"] in SEMANTIC_LABELS for label in row["labels"])
    write_latest(paths, [row])


def test_model_trained_with_another_tensorflow_is_refused(paths, registry, tmp_path):
    frames = write_frames(paths, days=1, per_day=1)
    promote(paths, tiny_model_dir(tmp_path / "old", tensorflow_version="2.15.0"))
    row = observe_frame(paths, registry, frames[0])
    assert row["available"] is False and "TensorFlow 2.15.0" in row["reason"] and "retrain" in row["reason"]


def test_unpromoted_model_is_never_loaded(paths, registry, tmp_path):
    from snowmaking.predict import load_promoted_model

    tiny_model_dir(paths.models / "tiny")  # present on disk, but nobody promoted it
    assert load_promoted_model(paths, "view1") is None


def test_train_and_evaluate_end_to_end_on_a_tiny_dataset(paths, registry):
    from snowmaking.evaluate import evaluate_model
    from snowmaking.train import train

    frames = write_frames(paths, days=14, per_day=4)
    write_labels(paths, frames)
    bundle = build_bundle(registry, paths)
    model_dir = train(bundle.bundle_path, paths.models, epochs=1, fine_tune_epochs=0, batch_size=8, pretrained=False)
    assert (model_dir / "model.keras").is_file()
    card = json.loads((model_dir / "model_card.json").read_text())
    assert card["dataset_manifest_sha256"] == bundle.manifest_sha256
    assert card["tensorflow_version"] == tf.__version__ and card["metrics"]["validation"]["samples"] > 0
    report = evaluate_model(model_dir, bundle.bundle_path)
    assert set(report) == {"passed", "test_manifest_id", "metrics", "gates", "evaluator_version"}
    assert report["metrics"]["samples"] > 0
    other = build_bundle(registry, paths, created_at=None)  # same data -> same bundle manifest content
    assert other.dataset_id == bundle.dataset_id


def test_evaluating_against_a_different_bundle_is_refused(paths, registry, tmp_path):
    from snowmaking.evaluate import evaluate_model

    frames = write_frames(paths, days=14, per_day=4)
    write_labels(paths, frames)
    bundle = build_bundle(registry, paths)
    model_dir = tiny_model_dir(tmp_path / "tiny")
    with pytest.raises(ModelCardError, match="not the dataset"):
        evaluate_model(model_dir, bundle.bundle_path)
