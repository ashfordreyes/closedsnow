# Snowmaking Analysis

**© 2026 Ashford Reyes. All Rights Reserved.** No permission is granted to use,
copy, modify, or distribute this code without explicit written permission from
the copyright holder.

This repository is becoming an event-driven, advisory snowmaking-intelligence
system. One installable Python core is shared by two runtimes:

- Google Cloud: finalized Firebase/Cloud Storage objects are delivered by
  Eventarc to a scale-to-zero CPU Cloud Run service.
- Local/offline: an idle folder runner uses immutable local files and SQLite.

For a registered image, the core claims the exact object generation, validates
the camera/view configuration and image, retains capture-time candidates,
gates visibility before activity or snow-state inference, archives evidence,
and exposes boundaries for immutable forecasts, future behavior predictions,
quality-first make/hold windows, and outcome closure.

The system is advisory. It never controls equipment. Production predictions
never become training labels automatically, and publishing a candidate never
activates it. Human review, training, locked evaluation, publication, and
promotion are separate actions.

## Current status

The Phase 0 foundation is implemented: typed records, deterministic IDs,
versioned configuration, local immutable storage, SQLite metadata, Eventarc
normalization, idempotent processing, timestamp conflict handling, quarantine,
read-only preflight, review synchronization, candidate governance, and the
unified CLI. Optional GCS/Firestore adapters, a CloudEvents entrypoint,
review-only Docker/Terraform definitions, historical-weather QC/joins, and the
append-only camera outcome ledger are also present.

Retraining is currently blocked, correctly, because this checkout has no image
dataset, canonical label export, frozen split manifest, compatible model
bundle, or confirmed weather-provider metadata. The included historical CSV is
inventoried but its station, units, location/elevation, timezone semantics, and
QC policy still require confirmation. Run preflight for the exact evidence.

## Setup

Python 3.13.9 or newer is required.

```bash
python -m venv venv
source venv/bin/activate
pip install -e .
```

Cloud adapters are optional:

```bash
pip install -e '.[cloud]'
```

Legacy scientific/ML dependencies are isolated from the core:

```bash
pip install -e '.[legacy]'
```

The legacy ML/OCR scripts remain under `older-files/`; the unified dependency
list is at the repository root in `requirements.txt`. Current operator guidance
remains in `quickstart.yaml`.
Do not run training, a GUI, a webcam request, or a live weather request as a
validation shortcut.

## Dataset cleanup

Before labeling, preview timestamped nighttime images (22:00–04:59) in a
downloaded dataset, then rerun with `--delete` only after checking the list:

```bash
python remove_night_images.py /path/to/training-images
python remove_night_images.py /path/to/training-images --delete
```

The script recognizes the Firebase-backup filename convention
`YYYY-MM-DD_HH_MM.jpg`; use `--night-start` and `--day-start` to change the
time window.

## Unified commands

```bash
snowmaking preflight --json
snowmaking process-image IMAGE --registry config/registry.v1.json
snowmaking run-local incoming/ --registry config/registry.v1.json
snowmaking sync-review --export-dir review-packages/
snowmaking sync-review --import-dir review-packages/
snowmaking train-candidate --images /path/to/canonical/images
snowmaking evaluate-candidate CANDIDATE_ID --report evaluation.json
snowmaking publish-candidate BUNDLE --model-kind visibility --lineage lineage.json
snowmaking promote-model CANDIDATE_ID --pointer active:visibility:VIEW_ID \
  --approve CANDIDATE_ID --reason "locked gates passed"
```

`preflight` is read-only and returns exit code `0` only when retraining gates
pass, `2` when the inventory is valid but blocked, and `1` for an execution or
configuration error. `train-candidate` intentionally stays blocked until the
crop-first, frozen-manifest trainer replaces the unsafe legacy random-split
path. Evaluation registration requires a locked event-grouped report.

The archived ROI trainer saves both `*_training_history.png` and
`*_training_history.json`. Its evaluator recreates the training chart alongside
its evaluation plots; use `--training-history PATH` when it is not next to the
model file.

No active registry is checked in. Copy and complete
`config/registry.v1.example.json` and review it in Git. Local commands take its
path explicitly; the current cloud skeleton pins a content-addressed GCS
object. View-specific model pointers use
`active:{model_kind}:{camera_view_id}` and fail closed when their immutable
candidate lineage disagrees with the view, dimensions, ordered ROIs, model
kind, or preprocessing contract. Firestore-based *configuration-registry*
pointer activation remains a shadow-launch gate. Framing changes require a new
camera-view ID.

## Label and model semantics

The reviewer always exposes exactly five semantic choices:

- `snowmaking`
- `no_snowmaking`
- `snow_in_frame`
- `obscured`
- `lens_covered`

During Phase 0, the legacy CNN target remains unchanged: only
`no_snowmaking` is clear; all four other labels are non-clear. Phase 1 uses
separate contracts: `snowmaking` is active, `no_snowmaking` and visible
`snow_in_frame` are inactive, and `obscured`/`lens_covered` abstain. The legacy
adapter never represents a non-clear prediction as active snowmaking.

## Legacy compatibility

The original prototype is isolated under `older-files/`; see
`older-files/README.md`. Its scripts remain available under
`older-files/snowmaking analysis/`, and the optional shared-core adapter can
still load an explicitly configured Phase-0 model. Legacy ROI, label, model,
evaluation, and review outputs stay inside the archive. Training rejects
unknown labels, extra ROI keys, unsafe or missing images, and filename
mismatches. It accepts partial per-image ROI annotations and masks unannotated
ROIs from training and evaluation rather than treating them as clear. The
event-driven runtime does not package or import the archive unless that
compatibility adapter is explicitly requested.

## Documentation

| Need | Read |
| --- | --- |
| Set up, run locally, or review evidence | [Operator guide](docs/howtouseit.md) |
| Find exact command arguments and exit behavior | [Quickstart runbook](quickstart.yaml) |
| Move work from the archived prototype | [Migration guide](docs/migration.md) |
| Understand runtime and safety boundaries | [Architecture](docs/architecture.md) and [contracts](docs/contracts.md) |
| Integrate with the Python package | [API reference](docs/api.md) |
| Check scope, readiness, and launch gates | [Roadmap](docs/ROADMAP.yaml) |
| Work with the legacy scripts | [Archive README](older-files/README.md) |

[ideas.md](ideas.md) records deferred research; [CHANGELOG.md](CHANGELOG.md)
records material repository changes.

The generated audit under `docs/audits/2026-08-08-snowmaking-repository-audit/`
is preserved as historical evidence; the roadmap above is the current plan.
