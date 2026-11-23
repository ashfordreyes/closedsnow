"""Unified ``snowmaking`` command-line interface.

Imports stay lazy so preflight/help do not load TensorFlow, PaddleOCR, cloud
SDKs, or Tkinter.  Commands that mutate local runtime state do so only after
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

    if not args.legacy_model and not args.legacy_config:
        return ProcessingServices()
    if not args.legacy_model or not args.legacy_config:
        raise ValueError("--legacy-model and --legacy-config must be supplied together")
    from .adapters.legacy import LegacyClearNonClearAdapter

    adapter = LegacyClearNonClearAdapter(
        repository_root=paths.root,
        model_path=Path(args.legacy_model),
        config_path=Path(args.legacy_config),
    )
    # The legacy target is deliberately visibility-only.  It never becomes an
    # active-snowmaking predictor.
    return ProcessingServices(visibility_predictor=adapter)


def _process_image_command(args: argparse.Namespace) -> int:
    from .adapters.local import LocalFileStorage, SQLiteMetadataStore
    from .processing import ImageProcessor, ProcessingStatus
    from .registry import ConfigurationRegistry

    paths = _paths(args.root)
    registry_path = Path(args.registry).expanduser().resolve() if args.registry else paths.registry
    registry = ConfigurationRegistry.load(registry_path)
    _image_path, event, image_bytes = _local_event_for_image(args)
    database = Path(args.database).expanduser().resolve() if args.database else paths.runtime_data / "snowmaking.sqlite3"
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
    database = Path(args.database).expanduser().resolve() if args.database else paths.runtime_data / "snowmaking.sqlite3"
    artifacts = Path(args.artifact_root).expanduser().resolve() if args.artifact_root else paths.runtime_data / "artifacts"
    services = _processing_services(args, paths)
    allowed = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp"}
    overall_exit = EXIT_OK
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
                    result = processor.process(event, lambda data=image_bytes: data)
                    seen_files[cache_key] = fingerprint
                    print(json.dumps(result.to_dict(), sort_keys=True), flush=True)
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


def _sync_review_command(args: argparse.Namespace) -> int:
    from .adapters.local import LocalFileStorage, SQLiteMetadataStore
    from .review_sync import export_review_items, import_review_items

    paths = _paths(args.root)
    database = Path(args.database).expanduser().resolve() if args.database else paths.runtime_data / "snowmaking.sqlite3"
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


def _train_candidate_command(args: argparse.Namespace) -> int:
    """Enforce Phase-0 gates; the unsafe legacy trainer is intentionally blocked."""

    from .preflight import run_preflight

    report = run_preflight(
        _paths(args.root), image_roots=[Path(args.images)] if args.images else None
    )
    reason = (
        "phase_0_preflight_failed"
        if not report.ready
        else "manifest_aware_crop_first_candidate_trainer_not_yet_implemented"
    )
    _print_json(
        {
            "status": "blocked",
            "reason": reason,
            "preflight_ready": report.ready,
            "blocking_reasons": list(report.blocking_reasons),
            "safety": (
                "The current trainer uses the legacy clear/non-clear target and random split. "
                "This command will not overwrite or activate a production model."
            ),
        }
    )
    return EXIT_BLOCKED


def _evaluate_candidate_command(args: argparse.Namespace) -> int:
    from .adapters.local import SQLiteMetadataStore
    from .candidates import record_candidate_evaluation

    paths = _paths(args.root)
    if not args.report:
        _print_json(
            {
                "status": "blocked",
                "reason": "locked_manifest_evaluator_not_yet_implemented",
                "required": "Pass --report from an independently locked, event-grouped evaluation.",
            }
        )
        return EXIT_BLOCKED
    report = _json_file(Path(args.report))
    database = Path(args.database).expanduser().resolve() if args.database else paths.runtime_data / "snowmaking.sqlite3"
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
    database = Path(args.database).expanduser().resolve() if args.database else paths.runtime_data / "snowmaking.sqlite3"
    artifacts = Path(args.artifact_root).expanduser().resolve() if args.artifact_root else paths.runtime_data / "artifacts"
    lineage = _json_file(Path(args.lineage))
    with SQLiteMetadataStore(database) as metadata:
        result = publish_candidate(
            Path(args.bundle),
            model_kind=args.model_kind,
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
    database = Path(args.database).expanduser().resolve() if args.database else paths.runtime_data / "snowmaking.sqlite3"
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
    parser.add_argument("--root", help="Repository root (otherwise marker-discovered)")
    parser.add_argument("--database", help="SQLite metadata database")
    parser.add_argument("--artifact-root", help="Immutable local artifact root")


def _add_legacy_model(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--legacy-model",
        help="Optional Phase-0 clear/non-clear .keras model (loaded lazily)",
    )
    parser.add_argument(
        "--legacy-config", help="Config JSON paired with --legacy-model"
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
    preflight.add_argument("--root", help="Repository root")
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
    _add_legacy_model(process_image)
    process_image.set_defaults(handler=_process_image_command)

    run_local = commands.add_parser("run-local", help="Idle folder event source using the shared core")
    run_local.add_argument("watch_root", help="Folder containing incoming/<resort>/<camera>/...")
    run_local.add_argument("--registry", help="Reviewed registry bundle")
    run_local.add_argument("--bucket", default="local")
    run_local.add_argument("--once", action="store_true", help="Scan once and exit")
    run_local.add_argument("--interval-seconds", type=float, default=15.0)
    _add_runtime_paths(run_local)
    _add_legacy_model(run_local)
    run_local.set_defaults(handler=_run_local_command)

    sync_review = commands.add_parser("sync-review", help="Export or import immutable local review packages")
    mode = sync_review.add_mutually_exclusive_group(required=True)
    mode.add_argument("--export-dir")
    mode.add_argument("--import-dir")
    sync_review.add_argument("--limit", type=int)
    _add_runtime_paths(sync_review)
    sync_review.set_defaults(handler=_sync_review_command)

    train = commands.add_parser("train-candidate", help="Train an immutable candidate after all gates")
    train.add_argument("--root", help="Repository root")
    train.add_argument("--images", help="Canonical image root")
    train.set_defaults(handler=_train_candidate_command)

    evaluate = commands.add_parser("evaluate-candidate", help="Register a locked-test candidate evaluation")
    evaluate.add_argument("candidate_id")
    evaluate.add_argument("--report", help="Evaluation JSON with metrics and regression gates")
    evaluate.add_argument("--root", help="Repository root")
    evaluate.add_argument("--database", help="SQLite metadata database")
    evaluate.set_defaults(handler=_evaluate_candidate_command)

    publish = commands.add_parser("publish-candidate", help="Publish an immutable candidate without activation")
    publish.add_argument("bundle")
    publish.add_argument("--lineage", required=True, help="Frozen candidate lineage JSON")
    publish.add_argument("--model-kind", required=True)
    _add_runtime_paths(publish)
    publish.set_defaults(handler=_publish_candidate_command)

    promote = commands.add_parser("promote-model", help="Explicitly move or roll back an active model pointer")
    promote.add_argument("candidate_id")
    promote.add_argument("--pointer", required=True)
    promote.add_argument("--approve", required=True, help="Must exactly equal candidate_id")
    promote.add_argument("--expected-active")
    promote.add_argument("--reason", required=True)
    promote.add_argument("--root", help="Repository root")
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
