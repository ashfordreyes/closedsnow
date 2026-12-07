# Legacy triage (ADR-0038)

The old script-based prototype (`older-files/`, deleted upstream in commit `977e68d`) was meant to be restored into the staged pipeline. **The upstream clone and that commit were not reachable from the session that did this work**, so none of the 29 legacy files could be read. Where the plan said "port", the stage was therefore **rewritten from the plan's description** (MobileNetV2 transfer learning, burned-in clock OCR, and so on) and is marked *rewritten* below. Nothing here claims to be a faithful port except the labeler, whose newer copy was in this repo.

To finish a real port later: extract the files with `git -C <upstream clone> show '977e68d^:older-files/snowmaking analysis/<file>'` and compare them to the rows below.

| Legacy file | Stage | Outcome | Notes |
| --- | --- | --- | --- |
| `main.py` (fetch, OCR, CV, weather, flag, log) | capture, predict | **rewritten** as `capture.py`, `pipeline.py` | `WEBCAM_URL` could not be recovered; `capture.snapshot_url` is `null` in `config/registry.v1.json` until you confirm it. |
| `cv_train_model.py` | train | **rewritten** as `train.py` | MobileNetV2 + dense head, then top-layer fine-tune. The random `train_test_split` is gone: splits come from `datasets.py` (chronological, event-grouped). |
| `cv_predict.py`, `snowmaking_predictor.py` | predict | **rewritten** as `predict.py`; no canonical choice was made | Could not compare the two. `predict.py` loads only a promoted model and checks TF/Keras versions. It is not wired into `ImageProcessor`'s visibility/activity ports (see README). |
| `cv_evaluate.py` | evaluate | **rewritten** as `evaluate.py` | Confusion matrix, per-class precision/recall, gates; reports go through `candidates.py`. |
| `timestamp_reader.py` | preprocess | **rewritten** as `ocr.py` (Tesseract, optional `ocr` extra) | Plugs into the existing OCR port. The capture filename time stays authoritative. |
| `timestamp_labeler.py`, `timestamp_finetune.py` | preprocess | dropped | OCR fine-tuning is not needed while the filename carries the time. |
| `cv_label_images.py` (two copies) | label | **ported** as `label_gui.py` from the copy in this repo (the newer one) | ROIs from the registry, labels in the data root, `reviewed_by`/`reviewed_at` on every label. The older `older-files` copy was unavailable, so no diff was made. Not runnable in the build session (no display/tkinter). |
| `snowmaking_labeler.py`, `cv_reset_labels.py` | label | dropped | Not readable; `label_gui.py` covers labeling. |
| `flagged_review.py` | label | not ported | `review_sync.py` (existing) stays the import/export path. |
| `extract_timelapse_frames.py` | capture | not ported | Not needed to start from empty data; revisit if you have timelapse video. |
| `weather_api.py`, `weather_crossref.py` | (none) | not ported | Weather overlaps `forecast/` and the guide's `get_conditions`. No shared weather library was built. |
| `file_renamer.py`, `image_deleter.py`, `dataset_reset.py`, `help.py`, `quick_start.py`, `setup_project.py`, `test.py`, `example_integration.py` | (none) | dropped | One-off helpers; no stage needs them. |
| `snowmaking_trainer.py`, `train.sh` | train | replaced by `notebooks/train_colab.ipynb` | Training runs on Colab, not the RTX 2060 under WSL2. |
| `roi_config.json`, `timestamp_roi_config.json` | preprocess | moved into `config/registry.v1.json` | The 4 ROIs there came from the old example registry; **confirm them against a real frame**. `timestamp_roi` is unset until measured. |
| `remove_night_images.py` (top level) | capture | kept as `night_filter.py` (cleanup of old `YYYY-MM-DD_HH_MM` names) | New captures skip night frames by sun elevation instead. |
