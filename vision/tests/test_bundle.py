from __future__ import annotations

from datetime import timedelta
import json
import zipfile

import pytest

from conftest import write_frames, write_labels
from snowmaking.bundle import BundleError, build_bundle, manifest_sha256, verify_bundle
from snowmaking.capture import parse_frame_time


def _build(registry, paths, **kwargs):
    frames = write_frames(paths)
    write_labels(paths, frames, **kwargs)
    return frames, build_bundle(registry, paths)


def test_bundle_manifest_hashes_verify_and_tampering_is_caught(registry, paths, tmp_path):
    _frames, result = _build(registry, paths)
    manifest = verify_bundle(result.bundle_path)
    assert manifest["samples"] and set(manifest["classes"]) >= {"snowmaking", "obscured"}
    assert manifest["label_schema_version"] and manifest["preprocessing_version"]
    assert manifest_sha256(result.bundle_path) == result.manifest_sha256
    assert (result.bundle_path.parent / "manifest.sha256").read_text().startswith(result.manifest_sha256)

    tampered = tmp_path / "tampered.zip"
    with zipfile.ZipFile(result.bundle_path) as source, zipfile.ZipFile(tampered, "w") as target:
        for index, name in enumerate(source.namelist()):
            data = source.read(name)
            if index == 1:
                data = data + b"x"
            target.writestr(name, data)
    with pytest.raises(BundleError, match="hash mismatch"):
        verify_bundle(tampered)


def test_no_event_group_and_no_adjacent_frames_cross_splits(registry, paths):
    frames, result = _build(registry, paths)
    manifest = verify_bundle(result.bundle_path)
    split_of_group: dict[str, set[str]] = {}
    split_of_frame: dict[str, str] = {}
    for sample in manifest["samples"]:
        split_of_group.setdefault(sample["event_group_id"], set()).add(sample["split"])
        split_of_frame[sample["frame"]] = sample["split"]
    assert all(len(splits) == 1 for splits in split_of_group.values()), "an event group crossed splits"
    assert len(set(split_of_frame.values())) >= 3, "the fixture should exercise several splits"
    # Frames within 30 minutes of each other (the neighbour window) must share a split.
    by_time = sorted(frames, key=parse_frame_time)
    for earlier, later in zip(by_time, by_time[1:]):
        if parse_frame_time(later) - parse_frame_time(earlier) <= timedelta(minutes=30):
            keys = {p.relative_to(paths.raw).as_posix() for p in (earlier, later)}
            assert len({split_of_frame[k] for k in keys}) == 1
    # Chronological: every train frame is older than every test frame.
    times = {split: [parse_frame_time(name) for name, s in split_of_frame.items() if s == split] for split in set(split_of_frame.values())}
    assert max(times["train"]) < min(times["test"])


def test_there_is_no_random_split_in_the_code():
    import inspect

    from snowmaking import bundle, train

    for module in (bundle, train):
        assert "train_test_split" not in inspect.getsource(module)


def test_only_human_reviewed_labels_are_used(registry, paths):
    frames = write_frames(paths, days=4)
    write_labels(paths, frames, reviewed=False)
    with pytest.raises(BundleError, match="no human-reviewed"):
        build_bundle(registry, paths)


def test_bundle_is_reproducible(registry, paths):
    frames = write_frames(paths)
    write_labels(paths, frames)
    first = build_bundle(registry, paths)
    second = build_bundle(registry, paths)
    assert first.dataset_id == second.dataset_id
    assert json.loads(first.manifest_path.read_text())["split_manifest"]["assignments"] == \
        json.loads(second.manifest_path.read_text())["split_manifest"]["assignments"]
