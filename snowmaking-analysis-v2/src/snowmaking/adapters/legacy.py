"""Lazy compatibility adapters for the original script-based CV model.

The current CNN is exposed only as its true Phase-0 target: clear versus
non-clear.  A non-clear output is a visibility abstention and is never claimed
to be visible active snowmaking.  Importing this module does not import
TensorFlow; the legacy script is loaded only when an operator explicitly
configures this adapter.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import importlib.util
from io import BytesIO
from pathlib import Path
from typing import Any

from PIL import Image

from ..domain import (
    CVPrediction,
    ImageAsset,
    ROIEstimate,
    SemanticLabel,
    TimestampResolution,
)
from ..ids import deterministic_id, make_model_id
from ..paths import ProjectPaths
from ..registry import ResolvedObjectConfig


class LegacyAdapterError(RuntimeError):
    """Raised when a requested legacy model bundle cannot be loaded safely."""


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class LegacyClearNonClearAdapter:
    """Adapt ``cv_predict.py`` without changing or overstating its semantics."""

    def __init__(
        self,
        *,
        repository_root: Path,
        model_path: Path,
        config_path: Path,
    ) -> None:
        self.repository_root = repository_root.resolve()
        self.model_path = model_path.resolve()
        self.config_path = config_path.resolve()
        if not self.model_path.is_file():
            raise LegacyAdapterError(f"legacy model not found: {self.model_path}")
        if not self.config_path.is_file():
            raise LegacyAdapterError(f"legacy model config not found: {self.config_path}")
        bundle_digest = hashlib.sha256(
            (
                _file_sha256(self.model_path)
                + "\0"
                + _file_sha256(self.config_path)
            ).encode("ascii")
        ).hexdigest()
        self.model_id = make_model_id("legacy_clear_non_clear", bundle_digest)
        self._verifier: Any | None = None

    def _load(self) -> Any:
        if self._verifier is not None:
            return self._verifier
        script = ProjectPaths(self.repository_root).legacy_scripts / "cv_predict.py"
        if not script.is_file():
            raise LegacyAdapterError(f"legacy predictor script not found: {script}")
        module_name = f"snowmaking_legacy_cv_predict_{hashlib.sha256(str(script).encode()).hexdigest()[:12]}"
        specification = importlib.util.spec_from_file_location(module_name, script)
        if specification is None or specification.loader is None:
            raise LegacyAdapterError(f"cannot import legacy predictor: {script}")
        module = importlib.util.module_from_spec(specification)
        specification.loader.exec_module(module)
        verifier = module.ROISnowmakingVerifier(
            str(self.model_path), str(self.config_path)
        )
        if verifier.model is None:
            raise LegacyAdapterError(f"legacy model did not load: {self.model_path}")
        self._verifier = verifier
        return verifier

    def __call__(
        self,
        image_bytes: bytes,
        asset: ImageAsset,
        timestamp: TimestampResolution,
        config: ResolvedObjectConfig,
    ) -> CVPrediction:
        """Return a conservative visibility record from legacy binary outputs."""

        verifier = self._load()
        with Image.open(BytesIO(image_bytes)) as source_image:
            image = source_image.convert("RGB")
        predictions = verifier.predict_from_image(image)
        configured_by_name = {roi.name: roi for roi in config.camera_view.rois}
        predicted_names = {prediction.roi_name for prediction in predictions}
        if predicted_names != set(configured_by_name):
            raise LegacyAdapterError(
                "legacy model ROI names do not exactly match the active camera view: "
                f"model={sorted(predicted_names)} config={sorted(configured_by_name)}"
            )

        estimates = []
        abstained_rois = []
        for prediction in predictions:
            roi = configured_by_name[prediction.roi_name]
            probability = float(prediction.raw_probability)
            if prediction.obscured:
                label = SemanticLabel.OBSCURED
                abstained_rois.append(roi.roi_id)
            else:
                label = SemanticLabel.NO_SNOWMAKING
            estimates.append(
                ROIEstimate(
                    roi_id=roi.roi_id,
                    label=label,
                    confidence=float(prediction.confidence),
                    terrain_zone_ids=roi.terrain_zone_ids,
                    visible_probability=1.0 - probability,
                    raw_scores={
                        "legacy_non_clear_probability": probability,
                        "target": "legacy_clear_non_clear_v1",
                    },
                )
            )
        created_at = datetime.now(timezone.utc)
        prediction_id = deterministic_id(
            "cv_prediction",
            asset.image_id,
            self.model_id,
            timestamp.resolution_id,
            [estimate.to_dict() for estimate in estimates],
        )
        return CVPrediction(
            prediction_id=prediction_id,
            image_id=asset.image_id,
            model_id=self.model_id,
            camera_view_id=config.camera_view.camera_view_id,
            created_at=created_at,
            roi_estimates=tuple(estimates),
            preprocessing_version="legacy-cv-predict-v1",
            overall_confidence=min(estimate.confidence for estimate in estimates),
            abstained=bool(abstained_rois),
            abstain_reason=(
                "legacy_non_clear_is_not_an_active_snowmaking_target:"
                + ",".join(abstained_rois)
                if abstained_rois
                else None
            ),
            evidence={
                "target": "legacy_clear_non_clear_v1",
                "model_path_sha256": _file_sha256(self.model_path),
                "config_path_sha256": _file_sha256(self.config_path),
                "active_snowmaking_claim": False,
            },
        )


__all__ = ["LegacyAdapterError", "LegacyClearNonClearAdapter"]
