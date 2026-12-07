"""Stage 7 - predict: classify each ROI of a frame with the *promoted* model (ADR-0038).

Only a model that went through publish, evaluate and an explicit promote can
be loaded (the active pointer in the metadata store).  It refuses a model whose
TensorFlow or Keras major.minor differs from the installed one.  With no
promoted model the result is "no model", never a guess.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import tempfile
from typing import Any

from .adapters.local import LocalFileStorage, SQLiteMetadataStore
from .candidates import active_model_pointer_name
from .crops import iter_roi_crops, model_input
from .modelcard import MODEL_KIND, ModelCard, ModelCardError, check_runtime, read_card
from .observations import NO_MODEL_REASON
from .paths import ProjectPaths
from .registry import CameraViewConfig


class PredictError(RuntimeError):
    pass


@dataclass(slots=True)
class LoadedModel:
    candidate_id: str
    card: ModelCard
    keras_model: Any


@dataclass(frozen=True, slots=True)
class Prediction:
    model_id: str | None
    labels: list[dict[str, Any]]
    reason: str | None


def promoted_candidate(paths: ProjectPaths, view_id: str) -> tuple[str, dict[str, Any]] | None:
    """Return ``(candidate_id, candidate_record)`` for the active pointer, or None."""

    if not paths.metadata_db.is_file():
        return None
    with SQLiteMetadataStore(paths.metadata_db) as metadata:
        pointer = metadata.get_active_pointer(active_model_pointer_name(MODEL_KIND, view_id))
        if pointer is None:
            return None
        candidate_id = pointer["target_id"]
        record = metadata.get_record("model_candidate", candidate_id)
    if record is None:
        raise PredictError(f"active model {candidate_id} has no candidate record")
    return candidate_id, dict(record["payload"])


def load_promoted_model(paths: ProjectPaths, view_id: str) -> LoadedModel | None:
    """Load the promoted model for a camera view, or return None when there is none."""

    found = promoted_candidate(paths, view_id)
    if found is None:
        return None
    candidate_id, payload = found
    try:
        import tensorflow as tf
    except ImportError as exc:
        raise PredictError(
            f"model {candidate_id} is promoted but TensorFlow is not installed (install the 'ml' extra)"
        ) from exc
    storage = LocalFileStorage(paths.data_root / "artifacts")
    with tempfile.TemporaryDirectory() as scratch:
        folder = Path(scratch)
        for descriptor in payload["files"]:
            target = folder / descriptor["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(storage.get_bytes(descriptor["object_key"]))
        card = read_card(folder)
        check_runtime(card, tf.__version__, tf.keras.__version__)
        if card.camera_view_ids and view_id not in card.camera_view_ids:
            raise ModelCardError(f"model {card.model_id} was not trained for camera view {view_id}")
        keras_model = tf.keras.models.load_model(folder / "model.keras")
    return LoadedModel(candidate_id, card, keras_model)


def predict_frame(loaded: LoadedModel, image_bytes: bytes, view: CameraViewConfig) -> list[dict[str, Any]]:
    """Return ``[{roi, label, confidence}]`` for every ROI the model was trained on."""

    import numpy as np
    from tensorflow.keras.applications.mobilenet_v2 import preprocess_input

    wanted = set(loaded.card.roi_names) if loaded.card.roi_names else None
    names, batch = [], []
    for roi, crop in iter_roi_crops(image_bytes, view):
        if wanted is not None and roi.name not in wanted:
            continue
        names.append(roi.name)
        batch.append(np.asarray(model_input(crop), dtype="float32"))
    if not batch:
        return []
    probabilities = loaded.keras_model.predict(preprocess_input(np.stack(batch)), verbose=0)
    labels = []
    for name, row in zip(names, probabilities, strict=True):
        index = int(row.argmax())
        labels.append({"roi": name, "label": loaded.card.classes[index], "confidence": round(float(row[index]), 4)})
    return labels


def predict_for_view(
    paths: ProjectPaths, view: CameraViewConfig, image_bytes: bytes, *, loaded: LoadedModel | None = None,
) -> Prediction:
    """Predict with the promoted model, or report "no model"."""

    if loaded is None:
        loaded = load_promoted_model(paths, view.camera_view_id)
    if loaded is None:
        return Prediction(None, [], NO_MODEL_REASON)
    return Prediction(loaded.card.model_id, predict_frame(loaded, image_bytes, view), None)


__all__ = ["LoadedModel", "PredictError", "Prediction", "load_promoted_model", "predict_for_view", "predict_frame", "promoted_candidate"]
