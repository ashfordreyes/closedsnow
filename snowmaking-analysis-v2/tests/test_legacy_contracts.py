"""Focused Phase-0 compatibility tests for the legacy CV scripts.

The ML scripts have intentionally large optional dependencies. These tests
extract only their stdlib data-contract definitions so validation can run in a
minimal environment without importing TensorFlow, starting a GUI, or training.
"""

from __future__ import annotations

import ast
import contextlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple


REPO_ROOT = Path(__file__).resolve().parent.parent
LEGACY_ROOT = REPO_ROOT / "older-files"
LEGACY_DIR = LEGACY_ROOT / "snowmaking analysis"


def _load_stdlib_module(filename: str, name: str) -> types.ModuleType:
    path = LEGACY_DIR / filename
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _load_training_contract() -> dict:
    """Execute only cv_train_model's pure contract definitions."""
    path = LEGACY_DIR / "cv_train_model.py"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    wanted_assignments = {
        "_REPO_ROOT",
        "ROI_CONFIG_FILE",
        "LABELS_FILE",
        "DEFAULT_MODEL_OUTPUT",
        "SEMANTIC_LABELS",
        "CLEAR_LABEL",
    }
    wanted_definitions = {
        "phase0_binary_target",
        "ROI",
        "DatasetValidationIssue",
        "DatasetValidationError",
        "ROIDataLoader",
    }
    selected = []
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module == "__future__":
            selected.append(node)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names = {target.id for target in targets if isinstance(target, ast.Name)}
            if names & wanted_assignments:
                selected.append(node)
        elif isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name in wanted_definitions:
            selected.append(node)

    contract = ast.Module(body=selected, type_ignores=[])
    ast.fix_missing_locations(contract)
    module = types.ModuleType("legacy_training_contract")
    sys.modules[module.__name__] = module
    namespace = module.__dict__
    namespace.update({
        "__file__": str(path),
        "Path": Path,
        "Mapping": Mapping,
        "dataclass": dataclass,
        "json": json,
        "os": os,
        "Dict": Dict,
        "List": List,
        "Optional": Optional,
        "Tuple": Tuple,
    })
    exec(compile(contract, str(path), "exec"), namespace)
    return namespace


def _evaluate_path_constants(filename: str, names: set[str]) -> dict:
    """Evaluate root-relative constant assignments without optional imports."""
    path = LEGACY_DIR / filename
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    root_names = {"REPO_ROOT", "_REPO_ROOT"}
    selected = []
    for node in tree.body:
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        assigned = {target.id for target in targets if isinstance(target, ast.Name)}
        if assigned & (root_names | names):
            selected.append(node)
    module = ast.Module(body=selected, type_ignores=[])
    ast.fix_missing_locations(module)
    namespace = {"Path": Path, "__file__": str(path)}
    exec(compile(module, str(path), "exec"), namespace)
    return namespace


class LegacyPathAndLabelTests(unittest.TestCase):
    def test_defaults_are_legacy_archive_root_anchored(self) -> None:
        cases = {
            "cv_train_model.py": {
                "ROI_CONFIG_FILE",
                "LABELS_FILE",
                "DEFAULT_MODEL_OUTPUT",
            },
            "cv_evaluate.py": {
                "DEFAULT_MODEL_PATH",
                "DEFAULT_CONFIG_PATH",
                "DEFAULT_LABELS_FILE",
                "DEFAULT_ROI_CONFIG",
                "DEFAULT_OUTPUT_DIR",
            },
            "cv_predict.py": {"DEFAULT_MODEL_PATH", "DEFAULT_CONFIG_PATH"},
            "cv_label_images.py": {"ROI_CONFIG_FILE"},
        }
        for filename, names in cases.items():
            with self.subTest(filename=filename):
                values = _evaluate_path_constants(filename, names)
                root_name = "_REPO_ROOT" if "_REPO_ROOT" in values else "REPO_ROOT"
                self.assertEqual(values[root_name], LEGACY_ROOT)
                for name in names:
                    value = Path(values[name]).resolve()
                    self.assertTrue(value.is_relative_to(LEGACY_ROOT), (name, value))

        labeler_source = (LEGACY_DIR / "cv_label_images.py").read_text(encoding="utf-8")
        self.assertIn('str(REPO_ROOT / "snowmaking_roi_labels.json")', labeler_source)
        self.assertIn('str(REPO_ROOT / "snowmaking_roi_labels.csv")', labeler_source)

    def test_five_labels_and_phase0_target_are_unchanged(self) -> None:
        contract = _load_training_contract()
        labels = {
            "snowmaking",
            "no_snowmaking",
            "snow_in_frame",
            "obscured",
            "lens_covered",
        }
        self.assertEqual(contract["SEMANTIC_LABELS"], labels)
        mapper = contract["phase0_binary_target"]
        self.assertEqual(mapper("no_snowmaking"), 0.0)
        for label in labels - {"no_snowmaking"}:
            self.assertEqual(mapper(label), 1.0)
        with self.assertRaises(ValueError):
            mapper("natural_snow")


class ROIDataLoaderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.contract = _load_training_contract()
        self.loader_type = self.contract["ROIDataLoader"]

    @staticmethod
    def _write_roi_config(path: Path) -> None:
        path.write_text(
            json.dumps({
                "image_width": 100,
                "image_height": 50,
                "rois": [
                    {"name": "left", "x1": 0, "y1": 0, "x2": 40, "y2": 40},
                    {"name": "right", "x1": 50, "y1": 0, "x2": 90, "y2": 40},
                ],
            }),
            encoding="utf-8",
        )

    @staticmethod
    def _record(filename: str, labels: dict) -> dict:
        return {"filename": filename, "roi_labels": labels, "global_label": None}

    def test_all_invalid_records_are_reported_and_training_is_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            images = root / "images"
            images.mkdir()
            roi_config = root / "roi_config.json"
            labels_file = root / "labels.json"
            self._write_roi_config(roi_config)

            for name in ("unknown.jpg", "missing-roi.jpg", "extra-roi.jpg", "outer.jpg"):
                (images / name).write_bytes(b"fixture")
            labels = {
                "unknown.jpg": self._record(
                    "unknown.jpg", {"left": "natural_snow", "right": "obscured"}
                ),
                "missing-roi.jpg": self._record(
                    "missing-roi.jpg", {"left": "no_snowmaking"}
                ),
                "extra-roi.jpg": self._record(
                    "extra-roi.jpg",
                    {"left": "snowmaking", "right": "obscured", "other": "obscured"},
                ),
                "outer.jpg": self._record(
                    "different.jpg", {"left": "snowmaking", "right": "obscured"}
                ),
                "gone.jpg": self._record(
                    "gone.jpg", {"left": "snowmaking", "right": "obscured"}
                ),
                "../escape.jpg": self._record(
                    "../escape.jpg", {"left": "snowmaking", "right": "obscured"}
                ),
            }
            labels_file.write_text(json.dumps(labels), encoding="utf-8")

            with self.assertRaises(self.contract["DatasetValidationError"]) as caught:
                self.loader_type(str(images), str(labels_file), str(roi_config))

            reasons = {issue.reason for issue in caught.exception.issues}
            self.assertTrue({
                "unknown_label",
                "extra_roi_keys",
                "filename_key_mismatch",
                "missing_image",
                "unsafe_image_path",
            }.issubset(reasons))
            self.assertNotIn("natural_snow", self.contract["SEMANTIC_LABELS"])

    def test_partial_roi_labels_are_masked_from_training(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            images = root / "images"
            images.mkdir()
            roi_config = root / "roi_config.json"
            labels_file = root / "labels.json"
            self._write_roi_config(roi_config)
            labels = {}
            for index in range(10):
                filename = f"image-{index}.jpg"
                (images / filename).write_bytes(b"fixture")
                labels[filename] = self._record(
                    filename, {"left": "snowmaking"}
                )
            labels_file.write_text(json.dumps(labels), encoding="utf-8")

            loader = self.loader_type(str(images), str(labels_file), str(roi_config))
            self.assertEqual(len(loader._validated_records), 10)

    def test_canonical_reviewed_image_key_resolves_to_actual_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.contract["_REPO_ROOT"] = root
            images = root / "ordinary-images"
            images.mkdir()
            roi_config = root / "roi_config.json"
            labels_file = root / "labels.json"
            self._write_roi_config(roi_config)

            key = "data/reviewed/images/sha256/ab/abcdef.jpg"
            reviewed = root / key
            reviewed.parent.mkdir(parents=True)
            reviewed.write_bytes(b"exact-reviewed-image")
            labels_file.write_text(
                json.dumps({key: self._record(
                    key, {"left": "snowmaking", "right": "snow_in_frame"}
                )}),
                encoding="utf-8",
            )

            loader = self.loader_type(str(images), str(labels_file), str(roi_config))
            self.assertEqual(loader.resolve_image_path(key), reviewed.resolve())
            self.assertEqual(loader._validated_records[0][0].read_bytes(), b"exact-reviewed-image")


class ReviewedEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.review = _load_stdlib_module("flagged_review.py", "legacy_flagged_review")

    def test_content_address_is_immutable_and_never_overwritten(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            item = root / "data" / "flagged" / "review-1"
            item.mkdir(parents=True)
            source_bytes = b"\xff\xd8exact reviewed bytes\xff\xd9"
            (item / "image.jpg").write_bytes(source_bytes)
            images_root = root / "data" / "reviewed" / "images"

            first = self.review.persist_reviewed_image(item, images_root, root)
            second = self.review.persist_reviewed_image(item, images_root, root)
            self.assertTrue(first.created)
            self.assertFalse(second.created)
            self.assertEqual(first.target_path.read_bytes(), source_bytes)
            self.assertEqual((item / "image.jpg").read_bytes(), source_bytes)
            self.assertEqual(first.label_key, first.target_path.relative_to(root).as_posix())
            self.assertIn(first.sha256, first.label_key)

            first.target_path.write_bytes(b"corrupt")
            with self.assertRaises(RuntimeError):
                self.review.persist_reviewed_image(item, images_root, root)
            self.assertEqual(first.target_path.read_bytes(), b"corrupt")

    def test_corrections_append_versions_and_preserve_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            images_root = root / "data" / "reviewed" / "images"
            labels_json = root / "snowmaking_roi_labels.json"
            labels_csv = root / "snowmaking_roi_labels.csv"
            history = root / "data" / "reviewed" / "label_history.jsonl"
            reviewed_bundles = root / "data" / "flagged" / "reviewed"
            rois = [
                self.review.ROI("left", 0, 0, 10, 10),
                self.review.ROI("right", 10, 0, 20, 10),
            ]

            item1 = root / "data" / "flagged" / "review-1"
            item1.mkdir(parents=True)
            (item1 / "image.jpg").write_bytes(b"same-image")
            (item1 / "sidecar.json").write_text('{"evidence": 1}', encoding="utf-8")
            asset1 = self.review.persist_reviewed_image(item1, images_root, root)
            labels1 = {"left": "snowmaking", "right": "snow_in_frame"}
            first = self.review.record_review_correction(
                asset1, labels1, rois, item1, labels_json, labels_csv, history
            )
            retry = self.review.record_review_correction(
                asset1, labels1, rois, item1, labels_json, labels_csv, history
            )
            self.assertEqual(first, retry)
            self.assertEqual(len(history.read_text(encoding="utf-8").splitlines()), 1)

            item2 = root / "data" / "flagged" / "review-2"
            item2.mkdir(parents=True)
            (item2 / "image.jpg").write_bytes(b"same-image")
            (item2 / "sidecar.json").write_text('{"evidence": 2}', encoding="utf-8")
            asset2 = self.review.persist_reviewed_image(item2, images_root, root)
            corrected = self.review.record_review_correction(
                asset2,
                {"left": "no_snowmaking", "right": "snow_in_frame"},
                rois,
                item2,
                labels_json,
                labels_csv,
                history,
            )
            self.assertEqual(corrected["review_version"], 2)

            history_rows = [
                json.loads(line) for line in history.read_text(encoding="utf-8").splitlines()
            ]
            self.assertEqual(len(history_rows), 2)
            self.assertEqual(history_rows[1]["previous"]["review_version"], 1)
            current = json.loads(labels_json.read_text(encoding="utf-8"))
            self.assertEqual(current[asset2.label_key]["filename"], asset2.label_key)
            self.assertTrue((root / asset2.label_key).is_file())

            archived = self.review.move_to_reviewed(item2, reviewed_bundles)
            self.assertEqual((archived / "image.jpg").read_bytes(), b"same-image")
            self.assertEqual(
                (archived / "sidecar.json").read_text(encoding="utf-8"),
                '{"evidence": 2}',
            )


class LegacyWeatherTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.weather = _load_stdlib_module("weather_crossref.py", "legacy_weather_crossref")

    def test_default_points_to_real_root_csv(self) -> None:
        expected = REPO_ROOT / "dataset" / "massanutten-historical-weather-data.csv"
        self.assertEqual(self.weather.WEATHER_FILE, expected)

    def test_csv_is_rejected_before_legacy_json_parsing(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            csv_path = Path(temporary) / "weather.csv"
            csv_path.write_text("not,json", encoding="utf-8")
            with self.assertRaises(self.weather.LegacyWeatherFormatError) as caught:
                self.weather.load_weather_index(csv_path)
            message = str(caught.exception)
            self.assertIn("array-of-arrays JSON", message)
            self.assertIn("canonical Phase-0", message)

    def test_default_cli_fails_with_actionable_format_message(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            csv_path = Path(temporary) / "weather.csv"
            csv_path.write_text("fixture", encoding="utf-8")
            output = io.StringIO()
            with mock.patch.object(self.weather, "WEATHER_FILE", csv_path):
                with mock.patch.object(sys, "argv", ["weather_crossref.py"]):
                    with contextlib.redirect_stdout(output):
                        with self.assertRaises(SystemExit) as caught:
                            self.weather.main()
            self.assertEqual(caught.exception.code, 2)
            self.assertIn("canonical Phase-0", output.getvalue())


if __name__ == "__main__":
    unittest.main()
