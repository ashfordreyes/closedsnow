# vision

The ClosedSnow webcam pipeline: it watches a ski-resort camera and says whether snowmaking is running. © 2026 Ashford Reyes. All rights reserved.

Stages, each a `snowmaking` command (ADR-0038):

```
capture -> preprocess -> label -> dataset -> train (Colab) -> evaluate -> predict
```

| Stage | Command | What it does |
| --- | --- | --- |
| 1 capture | `snowmaking capture --once` | Saves one frame per camera to `raw/<resort>/<camera>/YYYY/MM/DD/…jpg` (UTC names). Captures day and night; skips repeats (hash) and non-images (quarantine). |
| 2 preprocess | `snowmaking preprocess`, `process-image`, `run-local` | ROI crops from the registry, image checks, optional `--ocr` clock reading, quarantine. |
| 3 label | `snowmaking label --reviewer YOU` | Desktop tool. Writes `labels/snowmaking_roi_labels.json` with `reviewed_by` and `reviewed_at`. |
| 3b label scene | `snowmaking label-scene --reviewer YOU` | Desktop tool (ADR-0042). Draw one box around each individual skier (keys `1` skier, `2` snowcat, `3` debris; drag to draw, right-click deletes, `z` undoes, `+`/`-` zoom, Enter confirms the frame and goes next). The skier count is the number of skier boxes; a confirmed frame with none is a real zero. Writes `labels/scene_labels.json`. |
| 4 dataset | `snowmaking build-dataset` | Chronological, event-grouped split (no random split) and a bundle zip with SHA-256 of every file. Human-reviewed labels only. |
| 5 train | `notebooks/train_colab.ipynb` | MobileNetV2 transfer learning on Google Colab. `snowmaking train-candidate` prints the steps. |
| 6 evaluate | `snowmaking evaluate-candidate --model-dir … --bundle …` | Metrics and confusion matrix on the held-out test split; then `publish-candidate` and `evaluate-candidate <id> --report …`. |
| 7 predict | `snowmaking observe` (timer), `predict FRAME…` | Uses only a **promoted** model (`promote-model`); refuses a different TensorFlow/Keras major.minor. Writes `observations/latest.json` (`contracts/webcam-observation.v1.schema.json`). With no model it writes `available: false`. |

## Setup

```bash
cd vision
uv sync --extra dev            # base + tests
uv sync --extra dev --extra ml # add TensorFlow 2.20 (predict, evaluate, tests)
uv run pytest -q -m "not ml"
```

Python 3.12. Extras: `ocr` (Tesseract clock reading), `ml` (TensorFlow), `dev`. The labeler needs tkinter and a display.

Set `SNOWMAKING_DATA_DIR` to the data root (default `vision/data/`, gitignored). Layout: `raw/`, `quarantine/`, `crops/`, `labels/` (back this up), `datasets/<id>/`, `models/<model-id>/`, `metadata.sqlite3`, `observations/latest.json`. `SNOWMAKING_REPO_ROOT` can point at the vision folder; it is found from `pyproject.toml` otherwise.

## Start collecting data (in order)

1. Confirm the webcam snapshot URL and that the resort's terms allow polling it. Put it in `config/registry.v1.json` as `capture.snapshot_url`. Check the 4 ROIs against a real frame and set `view.timestamp_roi` if you want OCR.
2. `uv run snowmaking capture --once` (one frame). On the host, enable `closedsnow-vision.timer` (`deploy/README.md`).
3. After several days: `snowmaking label --reviewer YOUR_NAME`, on a copy or mount of the host data.
4. `snowmaking build-dataset`, upload the bundle zip to Drive, run the Colab notebook, copy `models/<id>/` back to the host.
5. `snowmaking evaluate-candidate --model-dir … --bundle …`, `snowmaking publish-candidate models/<id>`, record the evaluation, then `snowmaking promote-model <candidate> --pointer active:snowmaking_roi_classifier:massanutten_webcam_view_v1 --approve <candidate> --reason …`.

Needs enough labelled frames across several different days; the split is by whole days, so a few days gives a tiny test set.

## Notes

- Only human-reviewed labels may train a model. Production predictions never become labels, and publishing a candidate never activates it.
- The ROI classifier is not yet wired into `ImageProcessor`'s visibility/activity ports; `observe` and `run-local` write observations beside it.
- `docs/legacy-triage.md` says what was rewritten, ported or dropped. `docs/architecture.md`, `docs/api.md`, `docs/contracts.md` describe the governance core (some Cloud passages are historical).

## Not built yet

- Automatic candidate training: only from human-reviewed labels, never promoting or replacing the active model.
- Reservoir level/volume monitoring: needs ground truth and a stop rule first.
- Equipment control: out of scope. The system is advisory and never issues equipment commands.
- Timestamp OCR fine-tuning, weather joins (see `forecast/`), and a guide `check_webcam` tool.
