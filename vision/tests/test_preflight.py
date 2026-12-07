from __future__ import annotations

import copy
import csv
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
from unittest import mock
import unittest

from snowmaking.paths import ProjectPaths
from snowmaking.preflight import WEATHER_HEADERS, run_preflight
from snowmaking.registry import ConfigurationRegistry


def _write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2), encoding="utf-8")


def _write_image(path: Path, *, color: tuple[int, int, int]) -> None:
    from PIL import Image

    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (100, 100), color).save(path)


def _write_weather(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=WEATHER_HEADERS)
        writer.writeheader()
        for index, timestamp in enumerate(
            ("2024-01-01 00:00:00", "2024-01-01 00:01:00", "2024-01-01 00:02:00"),
            start=1,
        ):
            row = {header: str(index) for header in WEATHER_HEADERS}
            row["Record ID"] = str(index)
            row["Timestamp"] = timestamp
            row["Barometer Tendency"] = "Steady"
            writer.writerow(row)


def _snapshot(root: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    for path in sorted(root.rglob("*"), key=str):
        relative = path.relative_to(root).as_posix()
        if path.is_dir():
            result[f"{relative}/"] = "directory"
        elif path.is_file():
            result[relative] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def _build_complete_fixture(root: Path) -> ProjectPaths:
    paths = ProjectPaths(root.resolve())
    legacy_root = paths.legacy_root
    rois = [
        {"name": "left", "x1": 40, "y1": 40, "x2": 10, "y2": 10},
        {"name": "right", "x1": 60, "y1": 60, "x2": 90, "y2": 90},
    ]
    _write_json(
        paths.roi_config,
        {"schema_version": 1, "image_width": 100, "image_height": 100, "rois": rois},
    )
    _write_json(
        paths.timestamp_roi_config,
        {
            "schema_version": 1,
            "roi": {"name": "timestamp", "x1": 5, "y1": 95, "x2": 40, "y2": 80},
        },
    )
    images = paths.raw
    _write_image(images / "a.png", color=(20, 30, 40))
    shutil.copyfile(images / "a.png", images / "b.png")
    _write_image(images / "c.png", color=(50, 60, 70))
    labels = {
        "a.png": {
            "filename": "a.png",
            "roi_labels": {"left": "snowmaking", "right": "no_snowmaking"},
            "global_label": "snowmaking",
            "season": "winter",
        },
        "b.png": {
            "filename": "b.png",
            "roi_labels": {"left": "snow_in_frame", "right": "obscured"},
            "global_label": "obscured",
            "season": "winter",
        },
        "c.png": {
            "filename": "c.png",
            "roi_labels": {"left": "lens_covered", "right": "no_snowmaking"},
            "global_label": "lens_covered",
            "season": "transition",
        },
    }
    _write_json(paths.labels_json, labels)
    _write_json(
        paths.timestamp_labels_json,
        {
            "a.png": {
                "filename": "a.png",
                "timestamp_text": "01/01/2024 00:00:00",
            }
        },
    )
    _write_weather(paths.weather_csv)
    _write_json(
        root / "config" / "registry.v1.json",
        {
            "schema_version": 1,
            "version": "fixture-registry-v1",
            "resorts": [
                {
                    "resort_id": "fixture-resort",
                    "name": "Fixture Resort",
                    "timezone": "America/New_York",
                    "station_ids": ["fixture-station"],
                }
            ],
            "cameras": [
                {
                    "camera_id": "fixture-camera",
                    "resort_id": "fixture-resort",
                    "active_view_id": "fixture-view-v1",
                    "views": [
                        {
                            "camera_view_id": "fixture-view-v1",
                            "image_width": 100,
                            "image_height": 100,
                            "rois": [
                                {
                                    "roi_id": "fixture-left",
                                    "name": "left",
                                    "x1": 40,
                                    "y1": 40,
                                    "x2": 10,
                                    "y2": 10,
                                    "terrain_zone_ids": ["fixture-zone-left"],
                                },
                                {
                                    "roi_id": "fixture-right",
                                    "name": "right",
                                    "x1": 60,
                                    "y1": 60,
                                    "x2": 90,
                                    "y2": 90,
                                    "terrain_zone_ids": ["fixture-zone-right"],
                                },
                            ],
                            "active_models": {
                                "legacy_clear_non_clear": "fixture-legacy-model"
                            },
                        }
                    ],
                }
            ],
            "prefix_mappings": [
                {
                    "prefix": "legacy/fixture-camera/",
                    "resort_id": "fixture-resort",
                    "camera_id": "fixture-camera",
                }
            ],
            "weather_stations": [
                {
                    "provider": "fixture-provider",
                    "station_id": "fixture-station",
                    "timezone": "America/New_York",
                    "latitude": 38.5,
                    "longitude": -78.8,
                    "elevation_m": 900,
                    "units": {"temperature": "degF", "wind": "mph"},
                }
            ]
        },
    )
    _write_json(
        root / "data" / "manifests" / "split_manifest.json",
        {
            "schema_version": 1,
            "partitions": {
                "train": ["event-a"],
                "validation": ["event-b"],
                "calibration": ["event-c"],
                "test": ["event-d"],
            },
        },
    )
    model = paths.models / "snowmaking.keras"
    model.parent.mkdir(parents=True, exist_ok=True)
    model.write_bytes(b"fixture-model-not-loaded")
    _write_json(
        paths.models / "snowmaking_config.json",
        {
            "schema_version": 1,
            "target_mapping_version": "legacy-clear-non-clear-v1",
            "target_mapping": {
                "snowmaking": "non_clear",
                "no_snowmaking": "clear",
                "snow_in_frame": "non_clear",
                "obscured": "non_clear",
                "lens_covered": "non_clear",
            },
            "rois": rois,
            "orig_img_width": 100,
            "orig_img_height": 100,
            "num_rois": 2,
            "feature_map_size": [7, 7],
        },
    )
    return paths


class PreflightFixtureTests(unittest.TestCase):
    def test_report_is_read_only_cwd_independent_and_deterministic(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            paths = _build_complete_fixture(root)
            runtime_registry = ConfigurationRegistry.load(paths.registry)
            self.assertEqual(runtime_registry.version, "fixture-registry-v1")
            before = _snapshot(root)
            elsewhere = root / "unrelated-cwd"
            elsewhere.mkdir()
            before = _snapshot(root)
            original_cwd = Path.cwd()
            try:
                os.chdir(elsewhere)
                first = run_preflight(
                    paths, generated_at=datetime(2025, 1, 1, tzinfo=timezone.utc)
                )
                second = run_preflight(
                    paths, generated_at=datetime(2026, 1, 1, tzinfo=timezone.utc)
                )
            finally:
                os.chdir(original_cwd)

            self.assertEqual(before, _snapshot(root))
            self.assertEqual(
                first.to_dict(include_generated_at=False),
                second.to_dict(include_generated_at=False),
            )
            self.assertTrue(first.ready, first.blocking_reasons)
            self.assertTrue(Path(first.repository_root).is_absolute())
            roi = first.inventory["roi_config"]["rois"][0]
            self.assertEqual(roi["raw_coords"], [40, 40, 10, 10])
            self.assertEqual(roi["normalized_coords"], [10, 10, 40, 40])
            self.assertTrue(roi["reverse_drawn"])
            registry_check = next(
                check for check in first.checks if check.code == "runtime_registry"
            )
            self.assertEqual(registry_check.status, "pass")
            self.assertTrue(first.inventory["runtime_registry"]["valid"])

    def test_exact_duplicate_cluster_is_stable_and_non_blocking(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            report = run_preflight(
                _build_complete_fixture(Path(temporary)),
                generated_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
            )
            clusters = report.inventory["images"]["exact_duplicate_clusters"]
            self.assertEqual(len(clusters), 1)
            self.assertEqual(
                [Path(path).name for path in clusters[0]["paths"]], ["a.png", "b.png"]
            )
            self.assertEqual(clusters[0]["size"], 2)
            self.assertNotIn("IMAGE_DUPLICATE", report.blocking_reasons)

    def test_content_addressed_review_key_and_lineage_resolve_once(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            paths = _build_complete_fixture(root)
            legacy_root = paths.legacy_root
            original = paths.raw / "c.png"
            payload = original.read_bytes()
            digest = hashlib.sha256(payload).hexdigest()
            key = f"data/reviewed/images/sha256/{digest[:2]}/{digest}.jpg"
            target = legacy_root / key
            target.parent.mkdir(parents=True)
            target.write_bytes(payload)
            original.unlink()
            archived = legacy_root / "data" / "flagged" / "reviewed" / "review-c"
            archived.mkdir(parents=True)
            (archived / "image.jpg").write_bytes(payload)
            (archived / "sidecar.json").write_text('{"evidence": true}', encoding="utf-8")

            labels = json.loads((paths.labels_json).read_text())
            record = labels.pop("c.png")
            record.update(
                {
                    "filename": key,
                    "image_sha256": digest,
                    "source_review_item": "review-c",
                    "reviewed_at": "2025-01-01T00:00:00Z",
                    "review_version": 1,
                }
            )
            labels[key] = record
            _write_json(paths.labels_json, labels)

            report = run_preflight(paths)
            reasons = {finding.reason_code for finding in report.quarantine_findings}
            self.assertTrue(report.ready, report.blocking_reasons)
            self.assertNotIn("LABELS_FILE_INVALID", reasons)
            self.assertNotIn("REVIEWED_IMAGE_ORPHAN", reasons)
            self.assertNotIn("REVIEWED_IMAGE_HASH_MISMATCH", reasons)
            links = report.inventory["reviewed_item_linkage"]
            self.assertEqual(links["linked_source_review_items"], ["review-c"])
            canonical = next(
                item for item in links["label_links"] if item["filename_key"] == key
            )
            self.assertEqual(canonical["candidate_paths"], [str(target.resolve())])

    def test_parent_traversal_label_key_is_quarantined(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            paths = _build_complete_fixture(root)
            labels = json.loads(paths.labels_json.read_text())
            record = labels.pop("a.png")
            record["filename"] = "../escape.png"
            labels["../escape.png"] = record
            _write_json(paths.labels_json, labels)

            report = run_preflight(paths)
            reasons = {finding.reason_code for finding in report.quarantine_findings}
            self.assertIn("LABELS_FILE_INVALID", reasons)
            self.assertFalse(report.ready)

    def test_strict_roi_and_five_label_failures_have_stable_reason_codes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            paths = _build_complete_fixture(root)
            _write_json(
                paths.roi_config,
                {
                    "schema_version": 1,
                    "image_width": 100,
                    "image_height": 100,
                    "rois": [
                        {"name": "left", "x1": 0, "y1": 0, "x2": 8, "y2": 8},
                        {"name": "right", "x1": 9, "y1": 9, "x2": 12, "y2": 12},
                    ],
                },
            )
            labels = json.loads(paths.labels_json.read_text())
            labels["a.png"]["roi_labels"] = {"left": "unknown-value"}
            labels["a.png"]["filename"] = "different.png"
            _write_json(paths.labels_json, labels)

            report = run_preflight(paths)
            reasons = {finding.reason_code for finding in report.quarantine_findings}
            self.assertIn("ROI_GRID_COLLISION", reasons)
            self.assertIn("LABEL_UNKNOWN", reasons)
            self.assertIn("LABEL_ROI_KEYS_MISMATCH", reasons)
            self.assertIn("LABEL_KEY_FILENAME_MISMATCH", reasons)
            self.assertFalse(report.ready)
            # Grid collisions are advisory for the crop-first pipeline (ADR-0038).
            self.assertNotIn("ROI_GRID_COLLISION", report.blocking_reasons)
            self.assertIn("LABEL_UNKNOWN", report.blocking_reasons)

    def test_missing_and_invalid_runtime_registry_have_stable_blockers(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            paths = _build_complete_fixture(root)
            registry_path = paths.registry
            registry = json.loads(registry_path.read_text(encoding="utf-8"))
            del registry["schema_version"]
            _write_json(registry_path, registry)

            invalid = run_preflight(paths)
            self.assertIn("RUNTIME_REGISTRY_INVALID", invalid.blocking_reasons)
            invalid_check = next(
                check for check in invalid.checks if check.code == "runtime_registry"
            )
            self.assertEqual(invalid_check.status, "fail")
            self.assertFalse(invalid.inventory["runtime_registry"]["valid"])

            registry_path.unlink()
            missing = run_preflight(paths)
            self.assertIn("RUNTIME_REGISTRY_MISSING", missing.blocking_reasons)
            missing_check = next(
                check for check in missing.checks if check.code == "runtime_registry"
            )
            self.assertEqual(missing_check.status, "fail")
            self.assertFalse(missing.inventory["runtime_registry"]["exists"])

    def test_model_requires_exact_five_label_phase0_mapping(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            paths = _build_complete_fixture(root)
            config_path = paths.models / "snowmaking_config.json"
            baseline = json.loads(config_path.read_text(encoding="utf-8"))
            variants = {}

            wrong_version = copy.deepcopy(baseline)
            wrong_version["target_mapping_version"] = "some-nonempty-future-target"
            variants["wrong_version"] = wrong_version

            wrong_value = copy.deepcopy(baseline)
            wrong_value["target_mapping"]["snowmaking"] = "clear"
            variants["wrong_value"] = wrong_value

            missing_label = copy.deepcopy(baseline)
            del missing_label["target_mapping"]["lens_covered"]
            variants["missing_label"] = missing_label

            extra_label = copy.deepcopy(baseline)
            extra_label["target_mapping"]["natural_snow"] = "non_clear"
            variants["extra_label"] = extra_label

            for name, config in variants.items():
                with self.subTest(name=name):
                    _write_json(config_path, config)
                    report = run_preflight(paths)
                    self.assertIn(
                        "MODEL_CONFIG_INCOMPATIBLE", report.blocking_reasons
                    )
                    model_check = next(
                        check for check in report.checks if check.code == "model_bundle"
                    )
                    self.assertEqual(model_check.status, "fail")
                    errors = report.inventory["models"]["bundles"][0]["errors"]
                    self.assertTrue(
                        any("target_mapping" in error for error in errors), errors
                    )


class CurrentRepositoryPreflightTests(unittest.TestCase):
    def test_current_repository_is_not_retraining_ready(self) -> None:
        with tempfile.TemporaryDirectory() as empty, mock.patch.dict(os.environ, {"SNOWMAKING_DATA_DIR": empty}):
            report = run_preflight(ProjectPaths.resolve())
        self.assertFalse(report.ready)
        self.assertIn("IMAGE_ASSETS_MISSING", report.blocking_reasons)
        self.assertIn("LABELS_FILE_MISSING", report.blocking_reasons)
        self.assertIn("SPLIT_MANIFEST_MISSING", report.blocking_reasons)
        self.assertIn("MODEL_BUNDLE_MISSING", report.blocking_reasons)
        self.assertNotIn("RUNTIME_REGISTRY_MISSING", report.blocking_reasons)
        self.assertNotIn("ROI_CONFIG_MISSING", report.blocking_reasons)
        self.assertIn("WEATHER_PROVIDER_METADATA_MISSING", report.blocking_reasons)


if __name__ == "__main__":
    unittest.main()
