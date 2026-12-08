"""Unified ``snowmaking`` command-line interface.

Imports stay lazy so preflight/help do not load TensorFlow, OCR libraries, or
Tkinter.  The commands follow the pipeline stages: capture, preprocess
(process-image / run-local / observe), label, build-dataset, train-candidate
(Colab), evaluate-candidate, publish-candidate, promote-model, predict.  Commands that mutate local runtime state do so only after
their explicit invocation; preflight is strictly read-only.
"""

from __future__ import annotations

import argparse
from dataclasses import replace
import json
from pathlib import Path
import sys
import time
from typing import Any, Sequence


EXIT_OK = 0
EXIT_ERROR = 1
EXIT_BLOCKED = 2


def _json_file(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read JSON object {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"JSON root must be an object: {path}")
    return value


def _print_json(value: Any) -> None:
    print(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False))


def _paths(root: str | None):
    from .paths import ProjectPaths

    return ProjectPaths.resolve(root)


def _pipeline_status(paths) -> list[str]:
    """Plain-language state of the pipeline: data root, labels, model."""

    from .bundle import load_reviewed_labels
    from .predict import promoted_candidate
    from .registry import ConfigurationRegistry

    lines = [f"Data root: {paths.data_root}"]
    frames = sum(1 for _ in paths.raw.rglob("*.jpg")) if paths.raw.is_dir() else 0
    lines.append(f"Frames captured: {frames}")
    reviewed, _skipped = load_reviewed_labels(paths.labels_json)
    lines.append(
        f"Human-reviewed labelled frames: {len(reviewed)}"
        + ("  (none yet: run `snowmaking label`)" if not reviewed else "")
    )
    view_ids: list[str] = []
    if paths.registry.is_file():
        registry = ConfigurationRegistry.load(paths.registry)
        for camera in registry.cameras.values():
            view_ids.append(camera.active_view_id)
            url = "set" if camera.capture.snapshot_url else "NOT SET (needs your confirmation)"
            lines.append(f"Camera {camera.camera_id}: capture URL {url}")
    promoted = [found for view in view_ids if (found := promoted_candidate(paths, view)) is not None]
    lines.append(
        "Promoted model: " + (", ".join(candidate for candidate, _ in promoted) if promoted
                              else "none (observations will say 'no promoted model')")
    )
    return lines


def _preflight_command(args: argparse.Namespace) -> int:
    from .preflight import run_preflight

    paths = _paths(args.root)
    report = run_preflight(
        paths,
        image_roots=[Path(value) for value in args.image_root] or None,
        model_grid=(args.model_grid_height, args.model_grid_width),
    )
    if args.json:
        print(report.to_json())
    else:
        print(f"Repository: {report.repository_root}")
        for line in _pipeline_status(paths):
            print(line)
        print(f"Retraining ready: {'YES' if report.ready else 'NO'}")
        print(f"Checks: {len(report.checks)}")
        print(f"Quarantine findings: {len(report.quarantine_findings)}")
        if report.blocking_reasons:
            print("Blocking reasons:")
            for reason in report.blocking_reasons:
                print(f"  - {reason}")
        failed = [check for check in report.checks if check.status in {"fail", "warning"}]
        if failed:
            print("Notable checks:")
            for check in failed:
                print(f"  - [{check.status}] {check.code}: {check.summary}")
    return EXIT_OK if report.ready else EXIT_BLOCKED


def _local_event_for_image(args: argparse.Namespace):
    from .storage_events import snapshot_local_finalized_event

    image_path = Path(args.image).expanduser().resolve()
    event_root = Path(args.event_root).expanduser().resolve() if args.event_root else image_path.parent
    event, image_bytes = snapshot_local_finalized_event(
        image_path, root=event_root, bucket=args.bucket
    )
    object_name = args.object_name
    if object_name is None and (args.resort_id or args.camera_id):
        if not args.resort_id or not args.camera_id:
            raise ValueError("--resort-id and --camera-id must be supplied together")
        object_name = f"incoming/{args.resort_id}/{args.camera_id}/{image_path.name}"
    if object_name is not None:
        event = replace(event, object_name=object_name)
    return image_path, event, image_bytes


def _processing_services(args: argparse.Namespace, paths):
    from .processing import ProcessingServices

    providers = ()
    if getattr(args, "ocr", False):
        from .ocr import TesseractTimestampProvider

        providers = (TesseractTimestampProvider(),)
    return ProcessingServices(timestamp_candidate_providers=providers)


def _process_image_command(args: argparse.Namespace) -> int:
    from .adapters.local import LocalFileStorage, SQLiteMetadataStore
    from .processing import ImageProcessor, ProcessingStatus
    from .registry import ConfigurationRegistry

    paths = _paths(args.root)
    registry_path = Path(args.registry).expanduser().resolve() if args.registry else paths.registry
    registry = ConfigurationRegistry.load(registry_path)
    _image_path, event, image_bytes = _local_event_for_image(args)
    database = Path(args.database).expanduser().resolve() if args.database else paths.metadata_db
    artifacts = Path(args.artifact_root).expanduser().resolve() if args.artifact_root else paths.runtime_data / "artifacts"
    services = _processing_services(args, paths)
    with SQLiteMetadataStore(database) as metadata:
        processor = ImageProcessor(
            metadata=metadata,
            evidence_storage=LocalFileStorage(artifacts),
            registry=registry,
            services=services,
        )
        result = processor.process(event, lambda: image_bytes)
    _print_json(result.to_dict())
    if result.status is ProcessingStatus.FAILED:
        return EXIT_ERROR
    if result.status is ProcessingStatus.QUARANTINED:
        return EXIT_BLOCKED
    return EXIT_OK


def _record_observation(paths, registry, image_path, watch_root, result, model_state) -> None:
    """Write observations/latest.json for a frame the processor just handled (best effort)."""

    from .observations import write_latest
    from .pipeline import observe_frame

    try:
        entry = observe_frame(paths, registry, image_path, loaded=model_state.get("loaded"), root=watch_root)
    except ValueError:
        return  # not a capture-named frame under <resort>/<camera>/: nothing to observe
    write_latest(paths, [entry])


def _run_local_command(args: argparse.Namespace) -> int:
    from .adapters.local import LocalFileStorage, SQLiteMetadataStore
    from .processing import ImageProcessor, ProcessingStatus
    from .registry import ConfigurationRegistry
    from .storage_events import snapshot_local_finalized_event

    paths = _paths(args.root)
    watch_root = Path(args.watch_root).expanduser().resolve()
    if not watch_root.is_dir():
        raise ValueError(f"watch root does not exist: {watch_root}")
    registry_path = Path(args.registry).expanduser().resolve() if args.registry else paths.registry
    registry = ConfigurationRegistry.load(registry_path)
    database = Path(args.database).expanduser().resolve() if args.database else paths.metadata_db
    artifacts = Path(args.artifact_root).expanduser().resolve() if args.artifact_root else paths.runtime_data / "artifacts"
    services = _processing_services(args, paths)
    allowed = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp"}
    overall_exit = EXIT_OK
    observations: list[dict[str, Any]] = []
    model_state: dict[str, Any] = {}
    seen_files: dict[str, tuple[int, int]] = {}
    with SQLiteMetadataStore(database) as metadata:
        processor = ImageProcessor(
            metadata=metadata,
            evidence_storage=LocalFileStorage(artifacts),
            registry=registry,
            services=services,
        )
        try:
            while True:
                images = sorted(
                    path for path in watch_root.rglob("*")
                    if path.is_file() and path.suffix.lower() in allowed
                )
                for image_path in images:
                    stat = image_path.stat()
                    fingerprint = (stat.st_size, stat.st_mtime_ns)
                    cache_key = str(image_path)
                    if seen_files.get(cache_key) == fingerprint:
                        continue
                    event, image_bytes = snapshot_local_finalized_event(
                        image_path, root=watch_root, bucket=args.bucket
                    )
                    if args.object_prefix:
                        event = replace(event, object_name=args.object_prefix + event.object_name)
                    result = processor.process(event, lambda data=image_bytes: data)
                    seen_files[cache_key] = fingerprint
                    print(json.dumps(result.to_dict(), sort_keys=True), flush=True)
                    _record_observation(paths, registry, image_path, watch_root, result, model_state)
                    if result.status is ProcessingStatus.FAILED:
                        overall_exit = EXIT_ERROR
                    elif result.status is ProcessingStatus.QUARANTINED and overall_exit == EXIT_OK:
                        overall_exit = EXIT_BLOCKED
                if args.once:
                    break
                time.sleep(args.interval_seconds)
        except KeyboardInterrupt:
            print("Local runner stopped.", file=sys.stderr)
    return overall_exit


def _load_registry(args: argparse.Namespace, paths):
    from .registry import ConfigurationRegistry

    registry_path = Path(args.registry).expanduser().resolve() if getattr(args, "registry", None) else paths.registry
    return ConfigurationRegistry.load(registry_path)


def _capture_command(args: argparse.Namespace) -> int:
    from .capture import capture_once

    if args.state == "off":  # before any loading, so a broken registry never blocks stopping
        from .capture_timer import turn_off

        _print_json(turn_off())
        return EXIT_OK
    paths = _paths(args.root)
    registry = _load_registry(args, paths)  # also validates the registry before `on` installs a timer
    if args.state == "on":
        from .capture_timer import turn_on, watch

        capture_args = ["--root", str(paths.root)]
        if args.registry:
            capture_args += ["--registry", str(Path(args.registry).expanduser().resolve())]
        for camera_id in args.camera:
            capture_args += ["--camera", camera_id]
        _print_json(turn_on(capture_args, paths.data_root))
        if sys.stdout.isatty():  # a person at a terminal gets live updates; scripts get the JSON and return
            watch(
                [camera for camera in registry.cameras.values() if not args.camera or camera.camera_id in args.camera],
                paths.raw,
            )
        return EXIT_OK
    results = capture_once(registry, paths, camera_ids=tuple(args.camera))
    _print_json({"results": [result.to_dict() for result in results]})
    failed = any(result.status in {"error", "quarantined"} for result in results)
    blocked = bool(results) and all(result.status == "no_url" for result in results)
    return EXIT_ERROR if failed else EXIT_BLOCKED if blocked else EXIT_OK


def _preprocess_command(args: argparse.Namespace) -> int:
    from .crops import write_crops
    from .pipeline import locate_camera, newest_frames

    paths = _paths(args.root)
    registry = _load_registry(args, paths)
    frames = [Path(value).expanduser().resolve() for value in args.frame] or (
        sorted(p for p in paths.raw.rglob("*.jpg")) if args.all else newest_frames(paths, registry)
    )
    written = 0
    for frame in frames:
        _resort, _camera, view = locate_camera(paths, registry, frame)
        written += len(write_crops(frame, view, paths.crops, frame_key=frame.stem))
    _print_json({"frames": len(frames), "crops_written": written, "crops_root": str(paths.crops)})
    return EXIT_OK


def _observe_command(args: argparse.Namespace) -> int:
    """Timer step: newest frame per camera -> checks -> promoted model (or none) -> latest.json."""

    from .observations import write_latest
    from .pipeline import newest_frames, observe_frame

    paths = _paths(args.root)
    registry = _load_registry(args, paths)
    entries = [observe_frame(paths, registry, frame) for frame in newest_frames(paths, registry)]
    target = write_latest(paths, entries) if entries else None
    _print_json({"observations": entries, "written_to": str(target) if target else None})
    return EXIT_OK


def _predict_command(args: argparse.Namespace) -> int:
    """Predict-only for named frames (no processor), then write observations/latest.json."""

    from .observations import write_latest
    from .pipeline import observe_frame

    paths = _paths(args.root)
    registry = _load_registry(args, paths)
    entries = [
        observe_frame(paths, registry, Path(value).expanduser().resolve()) for value in args.frame
    ]
    target = write_latest(paths, entries)
    _print_json({"observations": entries, "written_to": str(target)})
    return EXIT_OK


def _label_command(args: argparse.Namespace) -> int:
    try:
        from . import label_gui
    except ImportError as exc:  # tkinter is a desktop dependency
        raise RuntimeError(f"the labeler needs tkinter and a display: {exc}") from exc
    return label_gui.run(
        reviewer=args.reviewer, camera_id=args.camera, folder=args.folder, root=args.root, registry_path=args.registry
    )


def _label_scene_command(args: argparse.Namespace) -> int:
    try:
        from . import scene_gui
    except ImportError as exc:  # tkinter is a desktop dependency
        raise RuntimeError(f"the scene labeler needs tkinter and a display: {exc}") from exc
    return scene_gui.run(
        reviewer=args.reviewer, camera_id=args.camera, folder=args.folder, root=args.root, registry_path=args.registry
    )


def _build_dataset_command(args: argparse.Namespace) -> int:
    from .bundle import BundleError, build_bundle, verify_bundle

    if args.verify:
        manifest = verify_bundle(Path(args.verify))
        _print_json({"status": "ok", "dataset_id": manifest["dataset_id"], "files_verified": len(manifest["files"])})
        return EXIT_OK
    paths = _paths(args.root)
    registry = _load_registry(args, paths)
    try:
        result = build_bundle(registry, paths)
    except BundleError as exc:
        _print_json({"status": "blocked", "reason": str(exc)})
        return EXIT_BLOCKED
    _print_json({"status": "ok", **result.to_dict(), "next": "upload the bundle zip to Google Drive and run vision/notebooks/train_colab.ipynb"})
    return EXIT_OK


def _sync_review_command(args: argparse.Namespace) -> int:
    from .adapters.local import LocalFileStorage, SQLiteMetadataStore
    from .review_sync import export_review_items, import_review_items

    paths = _paths(args.root)
    database = Path(args.database).expanduser().resolve() if args.database else paths.metadata_db
    artifacts = Path(args.artifact_root).expanduser().resolve() if args.artifact_root else paths.runtime_data / "artifacts"
    with SQLiteMetadataStore(database) as metadata:
        if args.export_dir:
            exported = export_review_items(
                Path(args.export_dir),
                metadata=metadata,
                storage=LocalFileStorage(artifacts),
                limit=args.limit,
            )
            _print_json({"exported": [str(path) for path in exported], "count": len(exported)})
        else:
            imported = import_review_items(Path(args.import_dir), metadata=metadata)
            _print_json({"annotation_ids": list(imported), "count": len(imported)})
    return EXIT_OK


COLAB_STEPS = (
    "Training runs on Google Colab, not on this host (ADR-0038).",
    "1. snowmaking build-dataset   (human-reviewed labels only; makes the bundle zip).",
    "2. Upload the bundle zip to Google Drive.",
    "3. Open vision/notebooks/train_colab.ipynb in Colab, set the bundle path, run all cells.",
    "4. Copy models/<model-id>/ from Drive into <data root>/models/.",
    "5. snowmaking evaluate-candidate --model-dir <data root>/models/<model-id> --bundle <bundle zip>",
    "6. snowmaking publish-candidate <model dir>, then snowmaking promote-model.",
)


def _train_candidate_command(args: argparse.Namespace) -> int:
    """Training does not run on the host; print the Colab steps and what is ready."""

    paths = _paths(args.root)
    bundles = sorted(paths.datasets.glob("*/*.bundle.zip")) if paths.datasets.is_dir() else []
    _print_json(
        {
            "status": "train_on_colab",
            "steps": list(COLAB_STEPS),
            "latest_bundle": str(bundles[-1]) if bundles else None,
            "labels_file": str(paths.labels_json),
            "labels_present": paths.labels_json.is_file(),
        }
    )
    return EXIT_OK


def _evaluate_candidate_command(args: argparse.Namespace) -> int:
    from .adapters.local import SQLiteMetadataStore
    from .candidates import record_candidate_evaluation

    paths = _paths(args.root)
    if args.model_dir:
        from .evaluate import evaluate_model

        if not args.bundle:
            raise ValueError("--bundle is required with --model-dir")
        report = evaluate_model(Path(args.model_dir), Path(args.bundle))
        out = Path(args.model_dir) / "evaluation_report.json"
        out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        if not args.candidate_id:
            _print_json({"status": "evaluated", "passed": report["passed"], "report": str(out), "gates": report["gates"],
                         "next": "publish-candidate, then evaluate-candidate <candidate_id> --report <report> to record it"})
            return EXIT_OK if report["passed"] else EXIT_BLOCKED
    elif not args.report:
        _print_json(
            {
                "status": "blocked",
                "reason": "no_report",
                "required": "Pass --model-dir and --bundle to evaluate, or --report with an existing evaluation JSON.",
            }
        )
        return EXIT_BLOCKED
    else:
        report = _json_file(Path(args.report))
    if not args.candidate_id:
        raise ValueError("candidate_id is required to record an evaluation")
    database = Path(args.database).expanduser().resolve() if args.database else paths.metadata_db
    with SQLiteMetadataStore(database) as metadata:
        result = record_candidate_evaluation(
            args.candidate_id, report, metadata=metadata
        )
    _print_json(result)
    return EXIT_OK if result.get("passed") is True else EXIT_BLOCKED


def _publish_candidate_command(args: argparse.Namespace) -> int:
    from .adapters.local import LocalFileStorage, SQLiteMetadataStore
    from .candidates import publish_candidate

    paths = _paths(args.root)
    database = Path(args.database).expanduser().resolve() if args.database else paths.metadata_db
    artifacts = Path(args.artifact_root).expanduser().resolve() if args.artifact_root else paths.runtime_data / "artifacts"
    from .modelcard import MODEL_KIND, read_card

    if args.lineage:
        lineage = _json_file(Path(args.lineage))
    else:
        lineage = read_card(Path(args.bundle)).lineage()  # derived from model_card.json
    with SQLiteMetadataStore(database) as metadata:
        result = publish_candidate(
            Path(args.bundle),
            model_kind=args.model_kind or MODEL_KIND,
            lineage=lineage,
            storage=LocalFileStorage(artifacts),
            metadata=metadata,
        )
    _print_json(result)
    return EXIT_OK


def _promote_model_command(args: argparse.Namespace) -> int:
    from .adapters.local import SQLiteMetadataStore
    from .candidates import promote_candidate

    paths = _paths(args.root)
    database = Path(args.database).expanduser().resolve() if args.database else paths.metadata_db
    with SQLiteMetadataStore(database) as metadata:
        result = promote_candidate(
            args.candidate_id,
            pointer_name=args.pointer,
            approval=args.approve,
            expected_active_id=args.expected_active,
            metadata=metadata,
            reason=args.reason,
        )
    _print_json(result)
    return EXIT_OK


def _add_runtime_paths(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--root", help="vision/ root (otherwise discovered from pyproject.toml)")
    parser.add_argument("--database", help="SQLite metadata database")
    parser.add_argument("--artifact-root", help="Immutable local artifact root")


def _add_ocr(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--ocr",
        action="store_true",
        help="Also read the burned-in clock with Tesseract (needs the 'ocr' extra)",
    )


def build_parser() -> argparse.ArgumentParser:
    """Build the public command tree without importing optional runtimes."""

    parser = argparse.ArgumentParser(
        prog="snowmaking",
        description="Event-driven, advisory snowmaking intelligence core.",
    )
    parser.add_argument("--version", action="version", version="%(prog)s 1.0.0")
    commands = parser.add_subparsers(dest="command", required=True)

    preflight = commands.add_parser(
        "preflight", help="Read-only Phase-0 inventory and retraining readiness"
    )
    preflight.add_argument("--root", help="vision/ root")
    preflight.add_argument("--image-root", action="append", default=[], help="Image root (repeatable)")
    preflight.add_argument("--model-grid-height", type=int, default=7)
    preflight.add_argument("--model-grid-width", type=int, default=7)
    preflight.add_argument("--json", action="store_true", help="Emit the complete machine report")
    preflight.set_defaults(handler=_preflight_command)

    process_image = commands.add_parser("process-image", help="Process one registered local image")
    process_image.add_argument("image")
    process_image.add_argument("--registry", help="Reviewed registry bundle")
    process_image.add_argument("--event-root", help="Root used to derive the object path")
    process_image.add_argument("--object-name", help="Explicit registered object path")
    process_image.add_argument("--resort-id")
    process_image.add_argument("--camera-id")
    process_image.add_argument("--bucket", default="local")
    _add_runtime_paths(process_image)
    _add_ocr(process_image)
    process_image.set_defaults(handler=_process_image_command)

    run_local = commands.add_parser("run-local", help="Idle folder event source using the shared core")
    run_local.add_argument("watch_root", help="Folder containing incoming/<resort>/<camera>/...")
    run_local.add_argument("--registry", help="Reviewed registry bundle")
    run_local.add_argument("--bucket", default="local")
    run_local.add_argument("--once", action="store_true", help="Scan once and exit")
    run_local.add_argument(
        "--object-prefix", default="",
        help="Prepended to each path to form the registered object name (use 'incoming/' for raw/<resort>/<camera>/...)",
    )
    run_local.add_argument("--interval-seconds", type=float, default=15.0)
    _add_runtime_paths(run_local)
    _add_ocr(run_local)
    run_local.set_defaults(handler=_run_local_command)

    sync_review = commands.add_parser("sync-review", help="Export or import immutable local review packages")
    mode = sync_review.add_mutually_exclusive_group(required=True)
    mode.add_argument("--export-dir")
    mode.add_argument("--import-dir")
    sync_review.add_argument("--limit", type=int)
    _add_runtime_paths(sync_review)
    sync_review.set_defaults(handler=_sync_review_command)

    train = commands.add_parser("train-candidate", help="Print the Colab training steps (training does not run on the host)")
    train.add_argument("--root", help="vision/ root")
    train.set_defaults(handler=_train_candidate_command)

    capture = commands.add_parser(
        "capture",
        help="Stage 1: fetch one live snapshot per camera into raw/; `capture on`/`off` runs it on a timer",
    )
    capture.add_argument(
        "state",
        nargs="?",
        choices=("on", "off"),
        help="on: run capture every minute as a systemd user timer (each camera fetched at a random "
        "10-20 min gap) and, in a terminal, print a status line each minute until Ctrl+C; "
        "off: stop that timer. Omit to capture once now.",
    )
    capture.add_argument("--once", action="store_true", help="Accepted for clarity; capture always runs once (use a timer)")
    capture.add_argument("--camera", action="append", default=[], help="Limit to a camera id (repeatable)")
    capture.add_argument("--registry", help="Reviewed registry bundle")
    capture.add_argument("--root", help="vision/ root")
    capture.set_defaults(handler=_capture_command)

    preprocess = commands.add_parser("preprocess", help="Stage 2: write ROI crops for frames (default: newest per camera)")
    preprocess.add_argument("frame", nargs="*")
    preprocess.add_argument("--all", action="store_true", help="Crop every frame under raw/")
    preprocess.add_argument("--registry", help="Reviewed registry bundle")
    preprocess.add_argument("--root", help="vision/ root")
    preprocess.set_defaults(handler=_preprocess_command)

    observe = commands.add_parser("observe", help="Timer step: newest frame per camera -> checks -> predict -> observations/latest.json")
    observe.add_argument("--registry", help="Reviewed registry bundle")
    observe.add_argument("--root", help="vision/ root")
    observe.set_defaults(handler=_observe_command)

    predict = commands.add_parser("predict", help="Stage 7: predict named frames with the promoted model")
    predict.add_argument("frame", nargs="+")
    predict.add_argument("--registry", help="Reviewed registry bundle")
    predict.add_argument("--root", help="vision/ root")
    predict.set_defaults(handler=_predict_command)

    label = commands.add_parser("label", help="Stage 3: desktop labeling tool (needs tkinter and a display)")
    label.add_argument("--reviewer", required=True, help="Your name; recorded as reviewed_by on every label")
    label.add_argument("--camera", help="Camera id (default: first in the registry)")
    label.add_argument("--folder", help="Frame folder (default: raw/<resort>/<camera>)")
    label.add_argument("--registry", help="Reviewed registry bundle")
    label.add_argument("--root", help="vision/ root")
    label.set_defaults(handler=_label_command)

    label_scene = commands.add_parser(
        "label-scene", help="Desktop tool: draw a box around each skier (and snowcat, debris) on whole frames"
    )
    label_scene.add_argument("--reviewer", required=True, help="Your name; recorded as reviewed_by on every confirmed frame")
    label_scene.add_argument("--camera", help="Camera id (default: first in the registry)")
    label_scene.add_argument("--folder", help="Frame folder (default: raw/<resort>/<camera>)")
    label_scene.add_argument("--registry", help="Reviewed registry bundle")
    label_scene.add_argument("--root", help="vision/ root")
    label_scene.set_defaults(handler=_label_scene_command)

    dataset = commands.add_parser("build-dataset", help="Stage 4: chronological, event-grouped bundle zip for Colab")
    dataset.add_argument("--verify", help="Verify an existing bundle zip instead of building")
    dataset.add_argument("--registry", help="Reviewed registry bundle")
    dataset.add_argument("--root", help="vision/ root")
    dataset.set_defaults(handler=_build_dataset_command)

    evaluate = commands.add_parser("evaluate-candidate", help="Register a locked-test candidate evaluation")
    evaluate.add_argument("candidate_id", nargs="?", help="Published candidate to record the evaluation for")
    evaluate.add_argument("--report", help="Evaluation JSON with metrics and regression gates")
    evaluate.add_argument("--model-dir", help="models/<model-id> folder to evaluate on the bundle's test split")
    evaluate.add_argument("--bundle", help="Dataset bundle zip the model was trained on")
    evaluate.add_argument("--root", help="vision/ root")
    evaluate.add_argument("--database", help="SQLite metadata database")
    evaluate.set_defaults(handler=_evaluate_candidate_command)

    publish = commands.add_parser("publish-candidate", help="Publish an immutable candidate without activation")
    publish.add_argument("bundle")
    publish.add_argument("--lineage", help="Frozen candidate lineage JSON (default: derived from model_card.json)")
    publish.add_argument("--model-kind", help="Default: snowmaking_roi_classifier")
    _add_runtime_paths(publish)
    publish.set_defaults(handler=_publish_candidate_command)

    promote = commands.add_parser("promote-model", help="Explicitly move or roll back an active model pointer")
    promote.add_argument("candidate_id")
    promote.add_argument("--pointer", required=True)
    promote.add_argument("--approve", required=True, help="Must exactly equal candidate_id")
    promote.add_argument("--expected-active")
    promote.add_argument("--reason", required=True)
    promote.add_argument("--root", help="vision/ root")
    promote.add_argument("--database", help="SQLite metadata database")
    promote.set_defaults(handler=_promote_model_command)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI and return a stable process exit code."""

    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "interval_seconds", 1.0) <= 0:
        parser.error("--interval-seconds must be positive")
    try:
        return int(args.handler(args))
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 130
    except Exception as exc:
        if getattr(args, "debug", False):
            raise
        _print_json(
            {
                "status": "error",
                "error_type": type(exc).__name__,
                "message": str(exc),
            }
        )
        return EXIT_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
