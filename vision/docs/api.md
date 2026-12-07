# API reference

> **Note (ADR-0038):** the Google Cloud runtime (Eventarc, Cloud Run, GCS/Firestore adapters, Terraform) was deleted and `older-files/` no longer exists. Passages about them are historical. The local adapters, domain records and governance commands described here are current. See `../README.md` for the staged pipeline.


`AGENTS.md` is the canonical maintenance agreement. Public functions/classes
changed materially in a task must be reflected here.

## `snowmaking.domain`

All records are frozen, slotted, dependency-free, strict about timezone-aware
datetimes/enums, and expose `to_dict()`.

- `ROI` — raw rectangle plus normalized `.coords`.
- `ImageEvent` — one immutable source-object generation.
- `ImageAsset` — verified image hash, dimensions, URI, camera/view, and lineage.
- `TimestampCandidate` — source/confidence/timezone/fold/parser evidence.
- `TimestampResolution` — resolved, unresolved, or conflicting capture time
  retaining every candidate.
- `ROIEstimate`, `CVPrediction` — per-ROI and image-level model evidence.
- `SnowStateEstimate` — calibrated numeric or ordinal/abstained zone state.
- `ForecastInterval`, `ForecastRun` — immutable as-issued forecast evidence.
- `BehaviorPrediction` — calibrated/uncalibrated future behavior interval.
- `Recommendation` — conditional quality-safe make/hold window.
- `Outcome` — append-only pending/observed/unresolved target result.
- `ReviewItem` — human review queue state and correction lineage.

Public enums include `EventSource`, `TimestampSource`,
`TimestampResolutionStatus`, `SnowStateStatus`, `PredictionScope`,
`RecommendationAction`, `OutcomeState`, `EvidenceSource`, and `ReviewStatus`.

## `snowmaking.ids` and `snowmaking.labels`

- `canonical_json(value) -> str` — deterministic JSON used for hashing.
- `deterministic_id(entity, *components, version=1) -> str` — namespaced,
  versioned SHA-256 identity.
- `make_*_id(...)` — typed helpers for resort, camera/view, zone, ROI, station,
  event, image, forecast, prediction, outcome, dataset, and model IDs.
- `SemanticLabel` / `SEMANTIC_LABELS` — exact five-choice vocabulary.
- `legacy_clear_non_clear(label)` — unchanged Phase 0 mapping.
- `phase1_visibility_target(label)` — visible or unusable.
- `phase1_activity_target(label)` — active, inactive, or abstain.

## `snowmaking.registry`

- `ConfigurationRegistry.load(path)` / `.from_dict(payload)` — strict immutable
  registry validation and canonical bundle hash.
- `ConfigurationRegistry.resolve_object(object_name, metadata=None)` — resolves
  canonical `incoming/<resort>/<camera>/...` or a reviewed legacy prefix to
  resort/camera/view/model/ROI lineage.
- `ROIConfig.coords` — normalized geometry while `to_dict()` preserves raw draw
  direction.
- `RegistryError.reason` — stable resolution/configuration failure.

## `snowmaking.storage_events` and `snowmaking.timestamps`

- `parse_finalized_event(event, received_at=None) -> FinalizedObjectEvent` —
  validates an Eventarc finalized-object CloudEvent.
- `local_finalized_event(path, root, bucket="local")` — content-generation
  equivalent for an offline file.
- `snapshot_local_finalized_event(...) -> (event, bytes)` — one-read local
  snapshot whose returned bytes exactly match the generation hash.
- `candidates_from_text(...)`, `candidates_from_datetime(...)`,
  `candidates_from_object_event(...)` — provenance-preserving extraction with
  real DST-fold handling.
- `resolve_timestamp(image_id, candidates, created_at, policy=None)` —
  deterministic precedence/conflict resolution.
- `TimestampResolverPolicy` — versioned tolerance and confidence policy.

## `snowmaking.ports` and adapters

Runtime-checkable protocols:

- `StoragePort`
- `MetadataPort`
- `WeatherProviderPort`
- `ModelRegistryPort`
- `EventSourcePort`

Local implementations:

- `LocalFileStorage` — immutable SHA-256-addressed bytes.
- `SQLiteMetadataStore` — migrations, WAL, event claims, terminal results,
  append-only record versions/corrections, query helpers, and active-pointer
  compare-and-set/history/rollback.
- `LegacyClearNonClearAdapter` — lazy bridge to the original CNN; its non-clear
  result is a visibility abstention, never an activity claim.

Optional cloud implementations live in `snowmaking.adapters.cloud` and import
Google SDKs only when instantiated.

## `snowmaking.processing`

- `ImageProcessor(metadata, evidence_storage, registry, services, ...)` — shared
  idempotent per-image orchestrator.
- `ImageProcessor.process(event, image_loader) -> ProcessingResult` — claims the
  event before calling the loader, then validates, timestamps, infers, archives,
  closes outcomes, and persists terminal evidence.
- `ProcessingServices` — injected timestamp, visibility, activity, snow-state,
  forecast, behavior, recommendation, and outcome stages.
- `inspect_image(bytes)` — verified dimensions and media type.
- `ProcessingStatus`, `QuarantineReason`, `QuarantineRecord`,
  `ForecastStageResult`, `ProcessingResult` — orchestration contracts.
- `validate_cv_prediction(...)` — fail-safe image/model/view/ROI/terrain
  compatibility validation before evidence persistence.

## `snowmaking.preflight`

- `run_preflight(paths=None, image_roots=None, model_grid=(7,7),
  generated_at=None) -> PreflightReport` — read-only inventory and retraining
  decision.
- `build_preflight_report(...)` — compatibility alias.
- `PreflightReport.to_dict(include_generated_at=True)` / `.to_json(...)` —
  deterministic machine report.
- `PreflightCheck`, `QuarantineFinding` — stable evidence entries.

## `snowmaking.weather_history`

- `WeatherSourceMetadata`, `WeatherSourceManifest` — required station/unit/
  timezone/location contract and reproducible raw-file identity.
- `build_weather_manifest(path, metadata)` — checksum, row count, headers, and
  newline serialization without silent loss.
- `iter_weather_observations(path, manifest)` — row-preserving parser with raw
  strings/hash, missingness/QC, and source-order DST-fold inference.
- `WeatherQCPolicy` — versioned row usability and exclusion reasons.
- `resample_observations(...)` — reproducible UTC-bin aggregation retaining
  included/excluded observation IDs, QC reasons, and per-field missing counts.
- `WeatherJoinPolicy`, `ImageWeatherJoin`, `join_image_to_weather(...)` —
  versioned nearest join with signed delta, prior/later tie policy, tolerance,
  station geometry, QC, and explicit no-match status.
- `stull_wet_bulb_f(...)` — psychrometric approximation explicitly separate
  from the dataset's WBGT field.

## `snowmaking.outcomes`

- `OutcomeLedger(...)` — camera-tolerance and terrain-coverage-aware closure of
  eligible behavior targets using visible activity evidence.
- `OutcomeMatchingError` — persisted lineage or evidence-contract violation.

## `snowmaking.datasets`

- `inspect_manifest_image(...) -> ImageManifestRecord` — verified content and
  perceptual hashes plus event/camera/view/time lineage.
- `cluster_duplicates(...) -> tuple[DuplicateCluster, ...]` — connected exact
  and same-view perceptual clusters.
- `build_event_groups(...) -> tuple[EventGroup, ...]` — unions duplicate,
  source-video, and configured camera-neighbor leakage relationships.
- `build_chronological_split(...) -> SplitManifest` — assigns whole groups to
  train/validation/calibration/test, records the derivation/frozen cutoff, and
  rejects a future append that rewrites a frozen period.

## Review and candidate governance

- `export_review_items(destination, metadata, storage, limit=None)` — creates
  immutable-ID offline review packages without changing queue state.
- `import_review_items(source, metadata)` — appends resolved reviews and human
  annotations after exact ROI/label validation.
- `publish_candidate(...)` — content-addresses a lineage-complete candidate and
  never activates it. Lineage includes declared camera views, dimensions,
  ordered ROI IDs, and preprocessing version.
- `record_candidate_evaluation(...)` — appends locked-test results.
- `promote_candidate(...)` — requires passing evaluation, expected pointer, and
  exact candidate-ID approval; only canonical
  `active:{model_kind}:{camera_view_id}` pointers declared by the candidate are
  accepted.
- `active_model_pointer_name(...)` — constructs the canonical view-specific
  pointer name.
- `validate_candidate_compatibility(...)` — validates immutable candidate kind,
  view, dimensions, ordered ROIs, and preprocessing lineage.

## `snowmaking.processing`

- `resolve_active_model_binding(...)` — resolves the canonical promoted model
  pointer before inference. A present invalid pointer fails closed; immutable
  registry fallback occurs only when the pointer is absent.
- `validate_cv_prediction(...)` — rejects prediction evidence whose model,
  preprocessing, image, camera view, ROI, or terrain lineage differs from the
  resolved serving contract.

## CLI

`snowmaking.cli.main(argv=None) -> int` exposes:

- `preflight`
- `process-image`
- `run-local`
- `sync-review`
- `train-candidate`
- `evaluate-candidate`
- `publish-candidate`
- `promote-model`

Run `snowmaking COMMAND --help` for flags. The CLI keeps optional ML/cloud/GUI
imports lazy.

## Legacy compatibility scripts

The legacy script-based prototype was removed; its stages were rebuilt in `snowmaking` (see `../README.md` and `legacy-triage.md`).

`flagged_review.py` additionally exposes:

- `ReviewedImageAsset`
- `persist_reviewed_image(...)`
- `record_review_correction(...)` — appends correction history and refreshes
  the derived current label indexes.
- `flagged_filename_key(...)` — now returns the actual content-addressed,
  archive-root-relative reviewed image key rather than a synthetic filename.
- `save_labels(...)` — atomic JSON/CSV derived-index writes.
- `move_to_reviewed(...)` — preserves the evidence bundle after review.
