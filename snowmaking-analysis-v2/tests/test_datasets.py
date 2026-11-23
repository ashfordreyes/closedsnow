"""Duplicate/event grouping and frozen chronological split tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import random
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

from snowmaking.datasets import (
    build_chronological_split,
    build_event_groups,
    cluster_duplicates,
    inspect_manifest_image,
)


class DatasetManifestTests(unittest.TestCase):
    @staticmethod
    def _noise_image(path: Path, seed: int) -> None:
        generator = random.Random(seed)
        image = Image.new("RGB", (8, 8))
        image.putdata(
            [
                (generator.randrange(256), generator.randrange(256), generator.randrange(256))
                for _ in range(64)
            ]
        )
        image.save(path)

    def test_renamed_exact_and_reencoded_perceptual_images_cluster(self) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            first = root / "first.png"
            renamed = root / "renamed.png"
            reencoded = root / "reencoded.png"
            image = Image.linear_gradient("L").resize((32, 32)).convert("RGB")
            image.save(first, format="PNG", compress_level=1)
            renamed.write_bytes(first.read_bytes())
            image.save(reencoded, format="PNG", compress_level=9)
            captured = datetime(2026, 1, 1, tzinfo=timezone.utc)
            records = (
                inspect_manifest_image(
                    first,
                    captured_at=captured,
                    camera_id="camera-a",
                    camera_view_id="view-a",
                    source_event_id="event-1",
                ),
                inspect_manifest_image(
                    renamed,
                    captured_at=captured + timedelta(hours=1),
                    camera_id="camera-a",
                    camera_view_id="view-a",
                    source_event_id="event-2",
                ),
                inspect_manifest_image(
                    reencoded,
                    captured_at=captured + timedelta(hours=2),
                    camera_id="camera-a",
                    camera_view_id="view-a",
                    source_event_id="event-3",
                ),
            )
        self.assertEqual(records[0].image_id, records[1].image_id)
        self.assertNotEqual(records[0].record_id, records[1].record_id)
        self.assertNotEqual(records[0].sha256, records[2].sha256)
        clusters = cluster_duplicates(records, perceptual_hamming_threshold=0)
        self.assertEqual(len(clusters), 1)
        self.assertEqual(set(clusters[0].record_ids), {record.record_id for record in records})
        self.assertTrue(clusters[0].exact)
        self.assertTrue(clusters[0].perceptual)

    def test_event_relationships_never_cross_split_and_build_is_deterministic(self) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            records = []
            start = datetime(2026, 1, 1, tzinfo=timezone.utc)
            for index in range(10):
                path = root / f"{index}.png"
                self._noise_image(path, index)
                records.append(
                    inspect_manifest_image(
                        path,
                        captured_at=start + timedelta(days=index),
                        camera_id="camera-a",
                        camera_view_id="view-a",
                        source_event_id=f"event-{index}",
                    )
                )
            duplicate_clusters = cluster_duplicates(records, perceptual_hamming_threshold=0)
            groups = build_event_groups(
                records,
                duplicate_clusters,
                neighbor_window=timedelta(minutes=30),
            )
            created = start + timedelta(days=11)
            first = build_chronological_split(records, groups, created_at=created)
            second = build_chronological_split(records, groups, created_at=created)

        self.assertEqual(first.to_dict(), second.to_dict())
        self.assertEqual(first.manifest_id, second.manifest_id)
        for group in first.groups:
            self.assertIn(group.event_group_id, first.assignments)
        assigned_records = {
            record_id: first.assignments[group.event_group_id]
            for group in first.groups
            for record_id in group.record_ids
        }
        for group in first.groups:
            self.assertEqual(
                {assigned_records[record_id] for record_id in group.record_ids},
                {first.assignments[group.event_group_id]},
            )

    def test_future_append_preserves_frozen_group_assignments(self) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            start = datetime(2026, 1, 1, tzinfo=timezone.utc)

            def make(index: int):
                path = root / f"future-{index}.png"
                self._noise_image(path, index)
                return inspect_manifest_image(
                    path,
                    captured_at=start + timedelta(days=index * 2),
                    camera_id="camera-a",
                    camera_view_id="view-a",
                    source_event_id=f"event-{index}",
                )

            original = tuple(make(index) for index in range(5))
            original_groups = build_event_groups(
                original,
                cluster_duplicates(original, perceptual_hamming_threshold=0),
                neighbor_window=timedelta(minutes=30),
            )
            prior = build_chronological_split(
                original,
                original_groups,
                created_at=start + timedelta(days=10),
            )
            appended = (*original, make(6), make(7))
            appended_groups = build_event_groups(
                appended,
                cluster_duplicates(appended, perceptual_hamming_threshold=0),
                neighbor_window=timedelta(minutes=30),
            )
            updated = build_chronological_split(
                appended,
                appended_groups,
                created_at=start + timedelta(days=20),
                prior_manifest=prior,
            )

        for group_id, split_name in prior.assignments.items():
            self.assertEqual(updated.assignments[group_id], split_name)

    def test_manifest_identity_does_not_include_machine_absolute_path(self) -> None:
        """Equivalent snapshots in two roots serialize byte-identically."""

        captured = datetime(2026, 1, 1, tzinfo=timezone.utc)
        with TemporaryDirectory() as first_dir, TemporaryDirectory() as second_dir:
            first = Path(first_dir) / "frame.png"
            second = Path(second_dir) / "frame.png"
            self._noise_image(first, 42)
            second.write_bytes(first.read_bytes())
            first_record = inspect_manifest_image(
                first,
                captured_at=captured,
                camera_id="camera-a",
                camera_view_id="view-a",
                source_event_id="event-a",
                logical_path="incoming/camera-a/frame.png",
            )
            second_record = inspect_manifest_image(
                second,
                captured_at=captured,
                camera_id="camera-a",
                camera_view_id="view-a",
                source_event_id="event-a",
                logical_path="incoming/camera-a/frame.png",
            )

        self.assertEqual(first_record, second_record)
        self.assertEqual(first_record.path, "incoming/camera-a/frame.png")


if __name__ == "__main__":
    unittest.main()
