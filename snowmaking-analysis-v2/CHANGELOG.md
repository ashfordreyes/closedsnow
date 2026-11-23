# Changelog

- **2026-08-10** — Legacy ROI training now saves its epoch history as JSON, and evaluation recreates its accuracy/loss chart beside the confusion, ROC, precision-recall, score-distribution, and calibration plots.
- **2026-08-10** — Legacy ROI training now accepts partial per-image annotations and masks unannotated ROI targets from loss, metrics, and evaluation rather than treating them as clear labels.
- **2026-08-09 20:54 UTC** — Added `remove_night_images.py`, a preview-first recursive cleanup utility for timestamped training images; it recognizes the Firebase-backup `YYYY-MM-DD_HH_MM` naming convention and requires `--delete` to remove nighttime files.
- **2026-08-09 20:36 UTC** — Refreshed the README documentation map and added an archive-to-core migration guide. The new guide distinguishes runnable shared-core workflows from compatibility-only scripts, documents output ownership, and makes the current training and cloud-launch gates explicit.
- **2026-08-09 20:16 UTC** — Isolated the script-based prototype under `older-files/`, including its launcher, dependency list, ROI/timestamp configs, old trainer, and obsolete download sidecar. Redirected the optional legacy adapter, compatibility preflight, tests, CI, and current documentation while keeping the installable core, cloud boundary, runtime `data/`, and shared historical-weather dataset at the repository root.
- **2026-08-09 17:30 UTC** — Established the event-driven Phase 0 foundation: added the installable `snowmaking` package and eight-command CLI; immutable typed domain contracts and deterministic IDs; versioned resort/camera/view/ROI/prefix configuration; finalized-object generation idempotency plus delivery history, exact-content and forecast-run de-duplication; timezone/DST-aware timestamp resolution with upload-time fallback; fail-safe image/model/view/ROI validation and quarantine; local content-addressed storage and append-only SQLite metadata; lazy GCS/Firestore adapters, CloudEvents entrypoint, and review-only Docker/Terraform infrastructure; read-only data/weather/model/retraining preflight; immutable historical-weather QC/resampling/signed joins; append-only human review and behavior-outcome ledgers; immutable candidate publication, locked evaluation records, explicit promotion/rollback; root-anchored and strict legacy label/review paths; offline tests and CI. Retraining, automatic partial-run retries, and production activation remain blocked until their declared gates pass.
- **2026-08-07 20:34 UTC** — Added `AGENTS.md` as the canonical repository guidance for Codex and other coding agents, reduced `CLAUDE.md` to a compatibility pointer, made the live prompt/session documentation intentionally versioned, and designated the root `prompts.txt` as the active journal.
- **2026-07-04 09:19 UTC** — Added `quickstart.yaml` at the repo root: a self-contained runbook covering environment setup (venv, requirements, Tesseract, optional GPU), both labeling GUIs, `cv_train_model.py`/`train.sh` training flags (`--fast`, `--epochs`, `--batch-size`, etc.), `cv_evaluate.py` evaluation flags, `main.py`/`cv_predict.py` prediction usage, the full semi self-improving loop (auto-flag → `flagged_review.py` → retrain → re-evaluate, with `flagging_config.json`'s `confidence_threshold`), flag references for the OCR/utility scripts, and known troubleshooting gotchas pulled from this changelog's history. Verified as valid YAML via `yaml.safe_load`.
- **2026-07-04 09:08 UTC** — Drafted a formal summer progress report (`.docx`) covering objectives, methodology, timeline, key accomplishments, challenges/resolutions, and evaluation results, synthesized from `docs/prompts.txt`, this changelog, `docs/SESSION_HANDOFF.md`, and `docs/ROADMAP.yaml`.
- **2026-07-03 12:14 UTC** — Resumed after crash: verified session-handoff doc against actual code state (all in-flight files compile clean, flagged_review.py complete), confirmed steps 1-6 of the finish-the-project plan are done. Completed step 7: added `snowmaking analysis/main.py`, a unified single-run pipeline (webcam -> OCR -> CV -> weather/forecast -> flag/log) tying together `timestamp_reader.py`, `cv_predict.py`, and `weather_api.py`; verified end-to-end against the live webcam and a local test image. Along the way, fixed two more real pre-existing bugs surfaced by wiring things together: (1) `timestamp_reader.py`/`timestamp_labeler.py`/`timestamp_finetune.py`/`file_renamer.py` all resolved `timestamp_roi_config.json`, `timestamp_labels.json`/`.csv`, and `snowmaking_roi_labels.json` relative to their own script directory, but those data files live at the repo root -- a leftover from the "Organize directory" commit that moved the scripts but not the data; OCR would have raised `FileNotFoundError` on every run. (2) `weather_api.py`'s `get_current_conditions()` returned a raw `datetime` object in `timestamp`, which silently broke JSON serialization in `cv_predict.py`'s `save_flagged_item()` and would have crashed the new pipeline log -- now returns `.isoformat()`.
- **2026-07-03 11:36 UTC** — Added `snowmaking analysis/flagged_review.py`: Tkinter GUI for reviewing auto-flagged low-confidence/discrepant predictions from `data/flagged/`, drawing ROI boxes via `roi_config.json` and merging human corrections into `snowmaking_roi_labels.json`/`.csv` (same format as `cv_label_images.py`); reviewed items move to `data/flagged/reviewed/`. Added `docs/api.md` with its public function/class reference.
- **2026-07-03 10:58 UTC** — Kicked off multi-step build: verify retrained model, restore train launcher, consolidate roadmap docs, add flagging pipeline, forecast-aware verification, unified app
- **2026-07-03 10:50 UTC** — Reviewed project state (TODO.md, docs/TODO.md, model/config files) and drafted a finish-the-project plan covering Phase 2 integration work
- **2026-06-26 11:00 UTC** — Added `help.py`: CLI help system that reads module docstrings from all scripts and prints usage summaries; added missing module docstrings to `dataset_reset.py` and `image_deleter.py`
- **2026-06-20 23:35 UTC** — Added `file_renamer.py` (OCR-based filename verification and correction) and `weather_crossref.py` (historical weather cross-reference and label enrichment); added `TODO.md` project tracker
- **2026-06-20 21:06 UTC** — Tightened .gitignore: label datasets (JSON/CSV) and verification logs now ignored; only small ROI config files remain tracked
- **2026-06-20 21:03 UTC** — Updated roadmap to reflect next integration phase; README refresh
- **2026-06-20 11:08 UTC** — Documented predict test commands for December photo and live webcam
- **2026-06-20 10:47 UTC** — Fixed 50.1% confidence root cause: `roi_config.json` now carries `image_width`/`image_height` (1920×1080); `ROIDataLoader._ensure_original_image_size()` reads them and falls back to probing a sample training image; `ROISnowmakingModel` now accepts `orig_img_height`/`orig_img_width` and passes them to `ROIMaskLayer` instead of the 224×224 model input dims; added minimum 1×1 feature-map cell clamp in `ROIMaskLayer._create_roi_masks()` to prevent zero masks on tiny ROIs; original dims now persisted in model config JSON; model must be retrained
- **2026-06-19 00:49 UTC** — Provided test run command using live WeatherSTEM webcam URL
- **2026-06-19 00:39 UTC** — Diagnosed root cause of constant 50.1% confidence scores: ROIMaskLayer was receiving model input size (224×224) instead of original image dimensions, making all ROI attention masks zero; fixed by auto-detecting original image size from training data and propagating it through ROIDataLoader → ROISnowmakingModel → ROIMaskLayer

- **2026-05-20** — Added CLAUDE.md with prompt logging instructions
- **2026-05-21** — Debugged PIL and numpy ModuleNotFoundError on Windows (wrong Python env)
- **2026-05-22** — Rewrote CV model as custom CNN (VGG-style) for natural snowfall vs fog/cloud/rain detection; added docs/ maintenance requirement to CLAUDE.md
- **2026-05-30** — Added ROADMAP.yaml to track project milestones and phases; reviewed codebase for labeling readiness; refactored CV pipeline to background-subtraction approach
- **2026-05-31** — Major session (see full detail below); added MEMORY.md and bookkeeping infrastructure
- **2026-06-01 20:18 UTC** — Provided instructions for running timestamp_finetune.py
- **2026-06-01 20:19 UTC** — Ran timestamp_finetune.py (prepare → train → evaluate) on mountain_photos
- **2026-06-01 20:26 UTC** — Updated .gitignore to exclude large generated files (videos, extracted frames, model saves, YOLO runs, numpy arrays, datasets)
- **2026-06-04 12:50 UTC** — Fixed rapid-navigation flickering in cv_label_images.py by debouncing display_image() with a 150ms after() delay
- **2026-06-04 13:48 UTC** — Added snow_in_frame label (key 5) to cv_label_images.py to indicate visible ground snow
- **2026-06-04 13:50 UTC** — Auto-resume: script now opens at the last labeled image on launch
- **2026-06-04 14:03 UTC** — Reviewed training pipeline for 1k-image test run; audited cv_train_model.py and label distribution
- **2026-06-04 14:06 UTC** — Enabled GPU training: installed tensorflow[and-cuda] CUDA wheels, baked LD_LIBRARY_PATH into venv activate, added train.sh launcher
- **2026-06-18 14:29 UTC** — Provided full training run instructions for 1,200-image dataset with 4 ROIs
- **2026-06-18 14:45 UTC** — Provided instructions for testing live webcam URL against trained model via cv_predict.py
- **2026-06-18 14:47 UTC** — Identified green summer foliage as likely cause of wrong predictions; provided winter image test command
- **2026-06-18 14:48 UTC** — Generated diagnostic prompt for stronger model to investigate persistent "obscured" mispredictions

## 2026-05-31 — Full Session Summary

**Label schema consolidation**
- Collapsed 7-class label schema to 4 clean classes: `snowmaking`, `no_snowmaking`, `obscured`, `lens_covered`
- Key design decision: the CNN only learns "can I see the bare mountain?" — weather data at inference time determines *what* is causing any obscuration (natural snow, fog, rain, cloud, etc.)
- Added `LEGACY_TO_OBSCURED` remapping in `cv_train_model.py` so old datasets using `natural_snow`, `rain`, `fog_cloud` labels are automatically converted — no manual relabeling needed
- Updated module docstrings across `cv_label_images.py`, `cv_predict.py`, `cv_train_model.py`

**ROI coordinate safety**
- Fixed inverted `DEFAULT_ROIS` y-coordinates in `cv_label_images.py`
- Added `ROI.coords` property (returns `min`/`max` normalized tuple) to all three ROI dataclasses (`cv_label_images.py`, `cv_predict.py`, `cv_train_model.py`)
- Fixed `draw_roi`, `on_right_click`, `display_full_image`, `visualize_predictions`, and `_create_roi_masks` to use `roi.coords` instead of raw attributes — inverted saved coordinates can no longer crash Pillow or silently place text/masks in the wrong position

**Output path anchoring + auto-save**
- All label/config output paths now anchored to `Path(__file__).parent` (`BASE_DIR`) so files always write to the project root regardless of the working directory Python was launched from
- Auto-save in `cv_label_images.py` now writes both JSON and CSV on every label keystroke (previously only JSON)

**Timestamp OCR Pipeline** (new subsystem — 3 new files)
- `timestamp_labeler.py`: Tkinter GUI to define a timestamp ROI on any image, then type the visible timestamp string for each frame; auto-saves `timestamp_labels.json` + `timestamp_labels.csv` on every entry
- `timestamp_reader.py`: OCR reader with dual backends — Tesseract (no model download, whitelist-constrained) and PaddleOCR PP-OCRv4 (deep-learning, finetuneable); supports single-image, batch, and validate-against-labels modes; CLI and importable API
- `timestamp_finetune.py`: End-to-end PaddleOCR finetuning pipeline — crops ROIs from labeled images, upscales 3×, writes PaddleOCR `SimpleDataSet` label files and character dict, generates a SVTR-LCNet training YAML, and launches training via `paddleocr train`; also has an `evaluate()` function to compare default vs. finetuned accuracy

**Dependencies added** (requirements.txt)
- `pytesseract>=0.3.10` (Tesseract backend)
- `paddlepaddle>=3.0.0` (PaddlePaddle 3.0+ required for Python 3.13)
- `paddleocr>=2.9.0` (PaddleOCR PP-OCRv4)
- `scipy>=1.13.0` (used by background subtraction in CV pipeline)

**2026-05-31 12:15 UTC** — End-of-session README and documentation update; added opencv-python to requirements.txt (was missing; used by extract_timelapse_frames.py)
**2026-08-10** — Moved the unified `requirements.txt` to the repository root
and aligned it with the core, legacy, and cloud dependencies in `pyproject.toml`.
