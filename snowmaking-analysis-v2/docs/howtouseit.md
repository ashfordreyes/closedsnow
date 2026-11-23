# How to use the snowmaking project

This project is an advisory image-processing system. It can record evidence,
flag uncertainty, and eventually rank quality-safe snowmaking windows. It
cannot control equipment, and its current checkout is not ready to retrain or
publish operational recommendations.

For exact flags and copyable commands, use
[quickstart.yaml](../quickstart.yaml). For current implementation status, use
[ROADMAP.yaml](ROADMAP.yaml).

## 1. Set up Python

Run commands from the repository root:

    python -m venv .venv
    source .venv/bin/activate
    python -m pip install --upgrade pip
    python -m pip install -e .
    snowmaking --help

On Windows, activate with:

    .venv\Scripts\activate

Tesseract and PaddleOCR are needed only for the legacy OCR workflows. Google
Cloud dependencies are optional and can be installed with:

    python -m pip install -e ".[cloud]"

Installing those libraries does not deploy the service.

## 2. Learn the five labels

The labeling and review tools must expose exactly these choices:

- **snowmaking**: visible artificial snowmaking is active in the ROI.
- **no_snowmaking**: the ROI is usable and no active artificial snowmaking is
  visible.
- **snow_in_frame**: snow is visibly present, but active artificial snowmaking
  is not visible.
- **obscured**: fog, precipitation, darkness, or another scene condition makes
  the ROI unusable for an activity conclusion.
- **lens_covered**: the camera lens itself is covered or contaminated, so the
  view is unusable.

During Phase 0, the old CNN target remains unchanged: only
**no_snowmaking** maps to clear; all four other labels map to non-clear. That
legacy output is a visibility signal, not an active-snowmaking detector.

Phase 1 will use separate targets:

- Visibility: the first three labels are visible; **obscured** and
  **lens_covered** abstain.
- Activity: **snowmaking** is active; **no_snowmaking** and
  **snow_in_frame** are inactive; visibility failures abstain.

## 3. Run preflight before training

Point preflight at each image root:

    snowmaking preflight --image-root data/training/images
    snowmaking preflight --image-root data/training/images --json

Preflight is read-only. It checks paths, hashes, image dimensions, exact
duplicates, ROI geometry, label/image resolution, timestamp assets,
historical weather structure, split manifests, and model/config
compatibility. Exit code 0 means every required retraining gate passed.
Exit code 2 means training is blocked and the printed reason codes explain
why.

The current repository is expected to fail preflight because canonical images
and labels, timestamp benchmarks, station/unit metadata, leakage-safe split
manifests, and a compatible immutable model bundle are not all present.
Existing ROI and timestamp configuration also need repair. Do not bypass those
findings with the legacy trainer.

## 4. Configure a local camera

Copy the example registry, then replace every placeholder with reviewed facts:

    cp config/registry.v1.example.json config/registry.v1.json

The registry needs the resort, camera, fixed view, original image dimensions,
ROI and terrain-zone identities, timezone, station identity, active model
identity, and any legacy uploader-prefix mapping. A changed camera framing
must receive a new camera-view version.

Put local images under the same object-name contract used in cloud:

    local-inbox/
    └── incoming/
        └── resort-a/
            └── camera-a/
                └── frame.jpg

Process one image:

    snowmaking process-image \
      local-inbox/incoming/resort-a/camera-a/frame.jpg \
      --event-root local-inbox \
      --registry config/registry.v1.json

Scan once:

    snowmaking run-local local-inbox \
      --once \
      --registry config/registry.v1.json

Keep polling while the terminal is open:

    snowmaking run-local local-inbox \
      --interval-seconds 15 \
      --registry config/registry.v1.json

The local runner writes append-only metadata to data/snowmaking.sqlite3 and
content-addressed evidence below data/artifacts/ by default. Repeated events
reuse their generation identity. The current runner watches folders; webcam
API polling and Firebase synchronization are still pending.

## 5. Label and review evidence

The legacy Tkinter labeler is still the compatibility UI for drawing ROIs and
creating the five human labels:

    python "older-files/snowmaking analysis/cv_label_images.py"

Timestamp benchmark labels can be entered with:

    python "older-files/snowmaking analysis/timestamp_labeler.py"

Outputs from either UI are inputs to preflight, not automatic permission to
train.

For review items created by the shared processing core, export packages:

    snowmaking sync-review --export-dir review-exchange --limit 25

Each package contains immutable evidence and a manifest.json. After a person
inspects the evidence, they create review.json with:

- the same review_item_id;
- a non-empty reviewer_id;
- an offset-aware reviewed_at;
- exactly one of the five labels for every required ROI.

Import completed reviews:

    snowmaking sync-review --import-dir review-exchange

Only this explicit submission creates a canonical human annotation.
Predictions included in the package are evidence and never become labels by
default. Later corrections append versions rather than replacing history.

The older flagged-item GUI remains available only for its legacy queue:

    python "older-files/snowmaking analysis/flagged_review.py"

It preserves accepted images under content-addressed reviewed paths. Its queue
is separate from the unified sync-review package flow.

## 6. Understand the eight unified commands

The installed CLI exposes:

1. **snowmaking preflight** — read-only inventory and readiness.
2. **snowmaking process-image** — one local finalized-image event.
3. **snowmaking run-local** — idle folder polling through the same core.
4. **snowmaking sync-review** — local review-package export or import.
5. **snowmaking train-candidate** — safety gate for candidate training.
6. **snowmaking evaluate-candidate** — register an independent locked-test
   report.
7. **snowmaking publish-candidate** — store an immutable candidate without
   activation.
8. **snowmaking promote-model** — explicitly move or roll back an active pointer.

Use **snowmaking COMMAND --help** for exact arguments.

**train-candidate** is intentionally blocked today. It will not call the
random-split legacy trainer; the manifest-aware crop-first trainer has not
been implemented. **evaluate-candidate** records a supplied report but does
not yet run the locked evaluator.

Candidate publication and promotion guardrails do exist. Publishing never
activates a model. Promotion requires an existing candidate, a passing latest
evaluation, an approval string exactly equal to the candidate ID, and an
active-pointer compare-and-set. See [quickstart.yaml](../quickstart.yaml) for
the full publication, evaluation, promotion, and rollback examples.

## 7. Keep the three outputs separate

Future decision support must show three different facts:

1. Physical suitability: whether the weather is physically suitable for
   quality-safe snowmaking.
2. Predicted resort behavior: whether the resort is likely to visibly make
   snow in a future interval.
3. Observed visible activity: what usable camera evidence actually shows.

Suitable weather does not prove the resort will operate, and an obscured
camera does not prove inactivity. Missing staffing, equipment, water,
grooming, maintenance, cost, or terrain-priority data must remain visible as
missing constraints.

## 8. Validate safely

Safe offline checks are:

    PYTHONPATH=src python -m unittest discover -s tests -v
    python -m compileall -q src/snowmaking cloud_handler.py "older-files/snowmaking analysis" older-files/snowmaking_trainer.py
    snowmaking --help
    snowmaking preflight --json

Compilation does not validate a GUI, trained model, cloud deployment, provider
API, or field calibration. Do not launch GUIs, call live services, or run
training merely as a smoke test. Never copy a candidate over an active model,
auto-label predictions, auto-promote a candidate, or issue equipment
commands.
