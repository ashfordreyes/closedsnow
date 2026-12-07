# Event-driven architecture

> **Note (ADR-0038):** the Google Cloud runtime (Eventarc, Cloud Run, GCS/Firestore adapters, Terraform) was deleted and `older-files/` no longer exists. Passages about them are historical. The local adapters, domain records and governance commands described here are current. See `../README.md` for the staged pipeline.


## Scope and safety boundary

The system is decision support. It produces three distinct evidence products:

1. physical snowmaking suitability;
2. predicted resort snowmaking behavior; and
3. observed visible artificial-snowmaking activity.

They must not be collapsed into one score. Recommendations are quality-first,
conditional when operating constraints are missing, and never equipment
commands. A production prediction is evidence, never a training label.

## Shared core and runtimes

`src/snowmaking/processing.py` owns per-image sequencing. Infrastructure is
injected through protocols in `src/snowmaking/ports.py`.

```text
GCS finalized object                    local file event
        │                                     │
        └──────── normalized ImageEvent ──────┘
                              │
               atomic (bucket, name, generation) claim
                              │
        registry → image/hash → timestamp candidates → visibility gate
                              │
          visible: activity + snow state      unusable: abstain
                              │
             immutable weather/forecast run cache
                              │
          new run only: behavior predictions + ranked windows
                              │
             close eligible prior target intervals
                              │
         append evidence, review flags, lineage, constraints
```

The local runtime uses `LocalFileStorage` and `SQLiteMetadataStore`. It polls
without doing work for duplicate content generations and can export/import
offline review packages. The cloud runtime uses Eventarc and optional GCS /
Firestore adapters. Both call the same `ImageProcessor`.

## Idempotency and failure behavior

Cloud Storage generation, not object update time, is the event idempotency
boundary. The deterministic event ID includes bucket, object name, and
generation. Only that immutable identity is claimed transactionally; changing
Eventarc delivery IDs/receipt times are retained as separate event versions.
The claim happens before object download, OCR, weather, or model calls.
Duplicate delivery returns the existing event state without invoking the
source loader. Exact bytes arriving under a new generation link to the same
asset and skip repeat inference for the same camera-view/configuration.

Images and bundles are SHA-256 content-addressed and immutable. SQLite records
are append-only versions; active pointers move only through compare-and-set.
Unknown cameras/prefixes, unsafe objects, unreadable images, dimension changes,
timestamp conflicts/DST ambiguity, and incompatible models are quarantined with
stable reason codes. Unexpected failures are terminal evidence, not silent
skips.

Forecast behavior work has a separate atomic forecast-run claim. Retries that
cross an external call still require a leased attempt and persisted stage/cache
checkpoint before automatic recovery. The current foundation deduplicates
redeliveries and persists terminal failures, but a durable stage-resume ledger
is required before deploying partially completed production retries.

## Configuration

`ConfigurationRegistry` validates a versioned immutable bundle containing:

- resort IDs and IANA timezones;
- camera ownership and active camera-view IDs;
- fixed reference dimensions;
- raw ROI coordinates and terrain-zone coverage;
- immutable target-to-model bindings; and
- legacy uploader-prefix mappings.

Canonical production objects use `incoming/{resort_id}/{camera_id}/...`.
Reverse-drawn ROIs are preserved in serialization but normalized through
`.coords` for bounds, drawing, cropping, or masking. Camera motion or reframing
creates a new camera-view version.

No active bundle is committed. `config/registry.v1.example.json` is a reviewed
template only. The current Cloud Run skeleton verifies a content-addressed GCS
registry object supplied at deployment. Moving registry activation to an
explicit Firestore pointer remains a launch gate.

## Model boundaries

Phase 0 preserves the current clear/non-clear CNN solely for compatibility.
`LegacyClearNonClearAdapter` treats a non-clear result as a visibility
abstention and never calls it active snowmaking. The production Phase 1 path
needs independent visibility and crop-first active-snowmaking models, validated
ROI alignment, frozen preprocessing, calibration, and locked event-group tests.

Snow-state estimators may emit numeric depth only for calibrated camera views.
Otherwise they abstain or return ordinal coverage/depth. Behavior predictions
are generated from immutable as-issued forecast runs, only when a new issue run
appears. Outcome evidence for artificial-snowmaking behavior comes from usable
camera activity evidence, human review, or later operations logs—not from
whether the weather forecast was correct.

## Human review and candidate lifecycle

Uncertainty, conflicts, abstentions, and missing constraints can create a
`ReviewItem`. Local export packages contain the immutable image hash, exact IDs,
required ROI set, and prediction evidence. Import requires a reviewer ID,
offset-aware review time, and exactly one of the five labels for every required
ROI. It appends a human annotation; it never mutates prediction evidence.

Candidate stages are deliberately separate:

```text
human annotations → frozen dataset/split → train candidate → locked evaluation
        → publish immutable bundle → explicit approval → active pointer
```

Publication cannot activate. Promotion requires a passing recorded evaluation,
the expected current pointer, a reason, and an approval value exactly equal to
the candidate ID. The only valid pointer is
`active:{model_kind}:{camera_view_id}` for a view declared in the candidate's
immutable compatibility lineage. At inference, a present malformed, missing,
or incompatible candidate fails closed; registry fallback is allowed only when
that pointer is absent. Promoting an older passing bundle provides rollback
while retaining pointer history.

`OutcomeLedger` closes eligible target intervals using capture time rather than
processing time. It filters evidence to the current camera and covered terrain
ROIs, records visible active/inactive conclusions only from usable activity
evidence, and leaves missing, obscured, conflicting, or uncovered cases
unresolved with append-only correction lineage.

## Deployment state

The Docker/Terraform files under `infra/` are a reviewable skeleton, not a live
deployment. They describe private Eventarc-to-Cloud-Run delivery,
scale-to-zero CPU limits, immutable evidence storage, IAM, lifecycle tiering,
and billing alerts. Before shadow launch, operators must supply and test a
processing-services factory, project/bucket/billing configuration, managed
secrets, provider metadata, active config/model resolution, retry/dead-letter
and quota enforcement, and observed latency/coverage/calibration gates. No
cloud resources are created by tests or preflight.
