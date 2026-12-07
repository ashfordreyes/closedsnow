"""Stage 5 - train: MobileNetV2 transfer learning on ROI crops (ADR-0038).

Runs on Google Colab (``notebooks/train_colab.ipynb``), not on the host.  The
input is a verified dataset bundle; the output is ``models/<model-id>/`` with
``model.keras`` and ``model_card.json``.  Training uses the bundle's
chronological split only; the ``test`` split is never used to pick anything.

TensorFlow is imported lazily so the rest of the package works without it.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import platform
from pathlib import Path
import tempfile
from typing import Any
import zipfile

from .bundle import manifest_sha256, verify_bundle
from .crops import INPUT_SIZE, PREPROCESSING_VERSION
from .ids import make_model_id
from .labels import SEMANTIC_LABELS
from .modelcard import LABEL_SCHEMA_VERSION, MODEL_KIND, ModelCard, write_card

MIN_TRAIN_SAMPLES = 20


class TrainingError(RuntimeError):
    pass


def class_weights(counts: dict[str, int]) -> dict[int, float]:
    """Balanced weights keyed by class index; classes with no samples get 1.0."""

    total = sum(counts.values())
    present = [label for label in SEMANTIC_LABELS if counts.get(label, 0) > 0]
    weights = {}
    for index, label in enumerate(SEMANTIC_LABELS):
        count = counts.get(label, 0)
        weights[index] = total / (len(present) * count) if count else 1.0
    return weights


def confusion_matrix(truth: list[int], predicted: list[int], size: int) -> list[list[int]]:
    matrix = [[0] * size for _ in range(size)]
    for actual, guess in zip(truth, predicted, strict=True):
        matrix[actual][guess] += 1
    return matrix


def metrics_from_confusion(matrix: list[list[int]]) -> dict[str, Any]:
    total = sum(sum(row) for row in matrix)
    correct = sum(matrix[i][i] for i in range(len(matrix)))
    per_class = {}
    for index, label in enumerate(SEMANTIC_LABELS):
        true_positive = matrix[index][index]
        support = sum(matrix[index])
        predicted = sum(row[index] for row in matrix)
        per_class[label] = {
            "support": support,
            "precision": true_positive / predicted if predicted else None,
            "recall": true_positive / support if support else None,
        }
    return {
        "samples": total,
        "accuracy": correct / total if total else None,
        "per_class": per_class,
        "confusion_matrix": matrix,
        "classes": list(SEMANTIC_LABELS),
    }


def _load_split(manifest: dict[str, Any], root: Path, split: str) -> tuple[list[str], list[int]]:
    index = {label: i for i, label in enumerate(SEMANTIC_LABELS)}
    paths, labels = [], []
    for sample in manifest["samples"]:
        if sample["split"] == split:
            paths.append(str(root / sample["path"]))
            labels.append(index[sample["label"]])
    return paths, labels


def _dataset(tf: Any, paths: list[str], labels: list[int], *, batch: int, shuffle: bool, augment: bool):
    from tensorflow.keras.applications.mobilenet_v2 import preprocess_input

    def load(path, label):
        image = tf.io.decode_png(tf.io.read_file(path), channels=3)
        image = tf.image.resize(image, INPUT_SIZE)
        return image, label

    data = tf.data.Dataset.from_tensor_slices((paths, labels))
    if shuffle:
        data = data.shuffle(len(paths), seed=0, reshuffle_each_iteration=True)
    data = data.map(load, num_parallel_calls=tf.data.AUTOTUNE)
    if augment:
        def jitter(image, label):
            image = tf.image.random_brightness(image, 20.0)
            image = tf.image.random_contrast(image, 0.85, 1.15)
            return tf.clip_by_value(image, 0.0, 255.0), label
        data = data.map(jitter, num_parallel_calls=tf.data.AUTOTUNE)
    data = data.map(lambda image, label: (preprocess_input(image), label), num_parallel_calls=tf.data.AUTOTUNE)
    return data.batch(batch).prefetch(tf.data.AUTOTUNE)


def build_model(tf: Any, *, pretrained: bool = True) -> Any:
    keras = tf.keras
    base = keras.applications.MobileNetV2(
        input_shape=(*INPUT_SIZE, 3), include_top=False, weights="imagenet" if pretrained else None
    )
    base.trainable = False
    inputs = keras.Input(shape=(*INPUT_SIZE, 3))
    x = base(inputs, training=False)
    x = keras.layers.GlobalAveragePooling2D()(x)
    x = keras.layers.Dropout(0.2)(x)
    outputs = keras.layers.Dense(len(SEMANTIC_LABELS), activation="softmax")(x)
    return keras.Model(inputs, outputs)


def predict_indices(model: Any, dataset: Any) -> tuple[list[int], list[int]]:
    truth: list[int] = []
    guess: list[int] = []
    for images, labels in dataset:
        probabilities = model.predict(images, verbose=0)
        guess.extend(int(row.argmax()) for row in probabilities)
        truth.extend(int(value) for value in labels.numpy())
    return truth, guess


def train(
    bundle_zip: Path,
    models_root: Path,
    *,
    epochs: int = 12,
    fine_tune_epochs: int = 6,
    batch_size: int = 32,
    pretrained: bool = True,
    seed: int = 0,
) -> Path:
    """Train on the bundle's train split and write ``models_root/<model-id>/``."""

    try:
        import tensorflow as tf
    except ImportError as exc:
        raise TrainingError("TensorFlow is not installed; use the 'ml' extra (see notebooks/train_colab.ipynb)") from exc
    manifest = verify_bundle(bundle_zip)
    dataset_sha = manifest_sha256(bundle_zip)
    tf.keras.utils.set_random_seed(seed)
    with tempfile.TemporaryDirectory() as scratch:
        with zipfile.ZipFile(bundle_zip) as archive:
            archive.extractall(scratch)
        root = Path(scratch)
        train_paths, train_labels = _load_split(manifest, root, "train")
        val_paths, val_labels = _load_split(manifest, root, "validation")
        test_paths, test_labels = _load_split(manifest, root, "test")
        if len(train_paths) < MIN_TRAIN_SAMPLES or not val_paths:
            raise TrainingError(
                f"need at least {MIN_TRAIN_SAMPLES} train samples and some validation samples; "
                f"got {len(train_paths)} train and {len(val_paths)} validation. Label more frames over more days."
            )
        counts = {label: 0 for label in SEMANTIC_LABELS}
        for sample in manifest["samples"]:
            if sample["split"] == "train":
                counts[sample["label"]] += 1
        train_ds = _dataset(tf, train_paths, train_labels, batch=batch_size, shuffle=True, augment=True)
        val_ds = _dataset(tf, val_paths, val_labels, batch=batch_size, shuffle=False, augment=False)
        model = build_model(tf, pretrained=pretrained)
        stop = tf.keras.callbacks.EarlyStopping(monitor="val_loss", patience=3, restore_best_weights=True)
        model.compile(optimizer=tf.keras.optimizers.Adam(1e-3), loss="sparse_categorical_crossentropy", metrics=["accuracy"])
        weights = class_weights(counts)
        model.fit(train_ds, validation_data=val_ds, epochs=epochs, class_weight=weights, callbacks=[stop], verbose=2)
        if pretrained and fine_tune_epochs > 0:
            base = model.layers[1]
            base.trainable = True
            for layer in base.layers[:-30]:
                layer.trainable = False
            model.compile(optimizer=tf.keras.optimizers.Adam(1e-5), loss="sparse_categorical_crossentropy", metrics=["accuracy"])
            model.fit(train_ds, validation_data=val_ds, epochs=fine_tune_epochs, class_weight=weights, callbacks=[stop], verbose=2)

        val_truth, val_guess = predict_indices(model, val_ds)
        metrics: dict[str, Any] = {"validation": metrics_from_confusion(confusion_matrix(val_truth, val_guess, len(SEMANTIC_LABELS)))}
        if test_paths:
            test_ds = _dataset(tf, test_paths, test_labels, batch=batch_size, shuffle=False, augment=False)
            truth, guess = predict_indices(model, test_ds)
            metrics["test"] = metrics_from_confusion(confusion_matrix(truth, guess, len(SEMANTIC_LABELS)))
        metrics["train_samples"] = len(train_paths)
        metrics["class_counts_train"] = counts

        with tempfile.TemporaryDirectory() as staging:
            staged = Path(staging) / "model.keras"
            model.save(staged)
            digest = hashlib.sha256(staged.read_bytes()).hexdigest()
            model_id = make_model_id(MODEL_KIND, digest)
            target = models_root / model_id
            target.mkdir(parents=True, exist_ok=True)
            (target / "model.keras").write_bytes(staged.read_bytes())

    views = sorted({sample["camera_view_id"] for sample in manifest["samples"]})
    rois = sorted({sample["roi"] for sample in manifest["samples"]})
    sizes = {(s["image_width"], s["image_height"]) for s in manifest["samples"]}
    card = ModelCard(
        model_id=model_id,
        created_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        dataset_manifest_sha256=dataset_sha,
        label_schema_version=manifest.get("label_schema_version", LABEL_SCHEMA_VERSION),
        tensorflow_version=tf.__version__,
        keras_version=tf.keras.__version__,
        input_size=INPUT_SIZE,
        classes=tuple(SEMANTIC_LABELS),
        metrics=metrics,
        preprocessing_version=manifest.get("preprocessing_version", PREPROCESSING_VERSION),
        roi_names=tuple(rois),
        camera_view_ids=tuple(views),
        image_dimensions=next(iter(sizes)) if len(sizes) == 1 else None,
        dataset_id=manifest["dataset_id"],
        split_manifest_id=manifest["split_manifest"]["manifest_id"],
        seed=seed,
        environment_id=f"python-{platform.python_version()}-tensorflow-{tf.__version__}-keras-{tf.keras.__version__}",
    )
    write_card(target, card)
    (target / "split_manifest.json").write_text(json.dumps(manifest["split_manifest"], indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return target


__all__ = ["MIN_TRAIN_SAMPLES", "TrainingError", "build_model", "class_weights", "confusion_matrix",
           "metrics_from_confusion", "train"]
