"""Stage 6 - evaluate: held-out metrics for a trained model (ADR-0038).

Recomputes accuracy, per-class precision/recall and the confusion matrix on the
bundle's ``test`` split, using the installed TensorFlow (so a version mismatch
is caught here, not in production).  The report is shaped for
``candidates.record_candidate_evaluation`` and never promotes anything.
"""

from __future__ import annotations

from pathlib import Path
import tempfile
from typing import Any
import zipfile

from .bundle import manifest_sha256, verify_bundle
from .modelcard import ModelCardError, check_runtime, read_card
from .train import TrainingError, _dataset, _load_split, confusion_matrix, metrics_from_confusion, predict_indices
from .labels import SEMANTIC_LABELS

EVALUATOR_VERSION = "keras-roi-evaluator-v1"
DEFAULT_GATES = {"min_test_samples": 30, "min_accuracy": 0.80, "min_class_recall": 0.50}


def gate_report(metrics: dict[str, Any], gates: dict[str, float]) -> tuple[dict[str, Any], bool]:
    """Apply simple pass/fail gates; classes with no test samples are not judged."""

    results: dict[str, Any] = {}
    samples = metrics["samples"]
    results["min_test_samples"] = {"required": gates["min_test_samples"], "actual": samples, "passed": samples >= gates["min_test_samples"]}
    accuracy = metrics["accuracy"]
    results["min_accuracy"] = {
        "required": gates["min_accuracy"], "actual": accuracy,
        "passed": accuracy is not None and accuracy >= gates["min_accuracy"],
    }
    weak = [
        label for label, row in metrics["per_class"].items()
        if row["support"] and (row["recall"] or 0.0) < gates["min_class_recall"]
    ]
    results["min_class_recall"] = {"required": gates["min_class_recall"], "classes_below": weak, "passed": not weak}
    return results, all(row["passed"] for row in results.values())


def evaluate_model(model_dir: Path, bundle_zip: Path, *, gates: dict[str, float] | None = None) -> dict[str, Any]:
    try:
        import tensorflow as tf
    except ImportError as exc:
        raise TrainingError("TensorFlow is not installed; install the 'ml' extra to evaluate") from exc
    card = read_card(model_dir)
    check_runtime(card, tf.__version__, tf.keras.__version__)
    manifest = verify_bundle(bundle_zip)
    dataset_sha = manifest_sha256(bundle_zip)
    if dataset_sha != card.dataset_manifest_sha256:
        raise ModelCardError(
            "this bundle is not the dataset the model was trained on "
            f"(model card {card.dataset_manifest_sha256[:12]}, bundle {dataset_sha[:12]}); evaluate against the same bundle"
        )
    model = tf.keras.models.load_model(model_dir / "model.keras")
    with tempfile.TemporaryDirectory() as scratch:
        with zipfile.ZipFile(bundle_zip) as archive:
            archive.extractall(scratch)
        paths, labels = _load_split(manifest, Path(scratch), "test")
        if not paths:
            raise TrainingError("the bundle has no test samples; capture and label more days before evaluating")
        dataset = _dataset(tf, paths, labels, batch=32, shuffle=False, augment=False)
        truth, guess = predict_indices(model, dataset)
    metrics = metrics_from_confusion(confusion_matrix(truth, guess, len(SEMANTIC_LABELS)))
    applied = {**DEFAULT_GATES, **(gates or {})}
    gate_results, passed = gate_report(metrics, applied)
    return {
        "passed": passed,
        "test_manifest_id": manifest["split_manifest"]["manifest_id"],
        "metrics": metrics,
        "gates": gate_results,
        "evaluator_version": EVALUATOR_VERSION,
    }


__all__ = ["DEFAULT_GATES", "EVALUATOR_VERSION", "evaluate_model", "gate_report"]
