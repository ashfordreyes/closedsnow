"""Model card: what a trained model is, and the version check that guards it (ADR-0038).

``models/<model-id>/model.keras`` always travels with ``model_card.json``.
Training (Colab) and inference (host) must use the same TensorFlow and Keras
major.minor, because ``.keras`` files are not guaranteed to load across them.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any, Mapping

from .labels import SEMANTIC_LABELS

CARD_SCHEMA_VERSION = 1
MODEL_KIND = "snowmaking_roi_classifier"
LABEL_SCHEMA_VERSION = "semantic-labels-v1"


class ModelCardError(ValueError):
    """The card is missing, malformed, or does not match the installed runtime."""


def major_minor(version: str) -> tuple[int, int]:
    parts = version.split(".")
    try:
        return int(parts[0]), int(parts[1])
    except (IndexError, ValueError) as exc:
        raise ModelCardError(f"cannot read a major.minor version from {version!r}") from exc


@dataclass(frozen=True, slots=True)
class ModelCard:
    model_id: str
    created_at: str
    dataset_manifest_sha256: str
    label_schema_version: str
    tensorflow_version: str
    keras_version: str
    input_size: tuple[int, int]
    classes: tuple[str, ...]
    metrics: Mapping[str, Any] = field(default_factory=dict)
    preprocessing_version: str = "roi-crop-v1"
    roi_names: tuple[str, ...] = ()
    camera_view_ids: tuple[str, ...] = ()
    image_dimensions: tuple[int, int] | None = None
    dataset_id: str = ""
    split_manifest_id: str = ""
    seed: int = 0
    environment_id: str = ""
    schema_version: int = CARD_SCHEMA_VERSION

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "model_id": self.model_id,
            "created_at": self.created_at,
            "dataset_manifest_sha256": self.dataset_manifest_sha256,
            "label_schema_version": self.label_schema_version,
            "tensorflow_version": self.tensorflow_version,
            "keras_version": self.keras_version,
            "input_size": list(self.input_size),
            "classes": list(self.classes),
            "metrics": dict(self.metrics),
            "preprocessing_version": self.preprocessing_version,
            "roi_names": list(self.roi_names),
            "camera_view_ids": list(self.camera_view_ids),
            "image_dimensions": list(self.image_dimensions) if self.image_dimensions else None,
            "dataset_id": self.dataset_id,
            "split_manifest_id": self.split_manifest_id,
            "seed": self.seed,
            "environment_id": self.environment_id,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "ModelCard":
        required = ("model_id", "created_at", "dataset_manifest_sha256", "label_schema_version",
                    "tensorflow_version", "keras_version", "input_size", "classes", "metrics")
        missing = [name for name in required if name not in data]
        if missing:
            raise ModelCardError(f"model card is missing: {', '.join(missing)}")
        if data.get("schema_version", CARD_SCHEMA_VERSION) != CARD_SCHEMA_VERSION:
            raise ModelCardError(f"unsupported model card schema_version {data.get('schema_version')!r}")
        classes = tuple(data["classes"])
        if classes != tuple(SEMANTIC_LABELS):
            raise ModelCardError(f"model classes {classes} differ from the label schema {tuple(SEMANTIC_LABELS)}")
        size = tuple(data["input_size"])
        if len(size) != 2:
            raise ModelCardError("input_size must be [width, height]")
        dims = data.get("image_dimensions")
        return cls(
            model_id=str(data["model_id"]), created_at=str(data["created_at"]),
            dataset_manifest_sha256=str(data["dataset_manifest_sha256"]),
            label_schema_version=str(data["label_schema_version"]),
            tensorflow_version=str(data["tensorflow_version"]), keras_version=str(data["keras_version"]),
            input_size=(int(size[0]), int(size[1])), classes=classes, metrics=dict(data["metrics"]),
            preprocessing_version=str(data.get("preprocessing_version", "roi-crop-v1")),
            roi_names=tuple(data.get("roi_names", ())), camera_view_ids=tuple(data.get("camera_view_ids", ())),
            image_dimensions=(int(dims[0]), int(dims[1])) if dims else None,
            dataset_id=str(data.get("dataset_id", "")), split_manifest_id=str(data.get("split_manifest_id", "")),
            seed=int(data.get("seed", 0)), environment_id=str(data.get("environment_id", "")),
        )

    def lineage(self) -> dict[str, Any]:
        """The ``lineage`` mapping ``publish_candidate`` requires."""

        return {
            "dataset_id": self.dataset_id or "unknown",
            "split_manifest_id": self.split_manifest_id or "unknown",
            "seed": self.seed,
            "environment_id": self.environment_id or f"tensorflow-{self.tensorflow_version}-keras-{self.keras_version}",
            "dataset_manifest_sha256": self.dataset_manifest_sha256,
            "source_hashes": {"dataset_manifest_sha256": self.dataset_manifest_sha256},
            "target": MODEL_KIND,
            "training": {
                "framework": "tensorflow",
                "tensorflow_version": self.tensorflow_version,
                "keras_version": self.keras_version,
                "metrics": dict(self.metrics),
            },
            "compatibility": {
                "camera_view_ids": list(self.camera_view_ids),
                "image_dimensions": list(self.image_dimensions or (0, 0)),
                "roi_ids": list(self.roi_names),
                "preprocessing_version": self.preprocessing_version,
            },
        }


def read_card(model_dir: Path) -> ModelCard:
    path = model_dir / "model_card.json"
    try:
        return ModelCard.from_dict(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError) as exc:
        raise ModelCardError(f"cannot read {path}: {exc}") from exc


def write_card(model_dir: Path, card: ModelCard) -> Path:
    model_dir.mkdir(parents=True, exist_ok=True)
    path = model_dir / "model_card.json"
    path.write_text(json.dumps(card.to_dict(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def check_runtime(card: ModelCard, tensorflow_version: str, keras_version: str) -> None:
    """Refuse a model trained under a different TensorFlow or Keras major.minor."""

    if major_minor(card.tensorflow_version) != major_minor(tensorflow_version):
        raise ModelCardError(
            f"model {card.model_id} was trained with TensorFlow {card.tensorflow_version} but TensorFlow "
            f"{tensorflow_version} is installed; install the same major.minor or retrain"
        )
    if major_minor(card.keras_version) != major_minor(keras_version):
        raise ModelCardError(
            f"model {card.model_id} was trained with Keras {card.keras_version} but Keras "
            f"{keras_version} is installed; install the same major.minor or retrain"
        )


__all__ = ["CARD_SCHEMA_VERSION", "LABEL_SCHEMA_VERSION", "MODEL_KIND", "ModelCard", "ModelCardError",
           "check_runtime", "major_minor", "read_card", "write_card"]
