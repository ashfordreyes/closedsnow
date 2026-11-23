# Repository Instructions

These instructions are the canonical working agreements for coding agents in
this repository. `CLAUDE.md` points here so Codex and Claude use the same rules.

## Prompt journal

At the start of each user task:

1. Run `date -u +"%Y-%m-%d %H:%M UTC"` and use the device's result.
2. Append the user's prompt to the root `prompts.txt` in this format:
   `[YYYY-MM-DD HH:MM UTC] <exact prompt text>`.
3. Preserve multiline prompts. Do not log generated environment metadata or
   tool output as though it were part of the user's prompt.
4. If a prompt contains an actual credential or secret value, replace only
   that value with `[REDACTED]` before writing it.

The root `prompts.txt` is the active journal. Files under `docs/` with similar
names are historical context; do not append new prompts to them.

Update `README.md` and `CHANGELOG.md` only for material repository changes, not
for every question or analysis-only response.

## Project intent

This is a Python 3.13 snowmaking-analysis project combining webcam computer
vision, timestamp OCR, and weather data. The intended feedback loop is:

`predict -> flag uncertain results -> human review -> retrain -> evaluate`

Keep these design boundaries intact:

- The labeling UI exposes five semantic labels: `snowmaking`,
  `no_snowmaking`, `snow_in_frame`, `obscured`, and `lens_covered`.
- The current CNN training target is binary: `no_snowmaking` means clear and
  every other label means obscured/non-clear. Weather data interprets likely
  causes at inference time.
- Auto-flagging never silently retrains or replaces the active model. Review,
  retraining, evaluation, and model promotion remain deliberate human steps.
- ROI coordinates may be drawn in either direction. Use each ROI object's
  normalized `coords` property for drawing, cropping, or masking; retain raw
  coordinates only when faithfully serializing stored configuration.

## Repository map

- `src/snowmaking/`: installable shared processing core and adapters.
- `cloud_handler.py`, `Dockerfile`, and `infra/`: cloud runtime boundary.
- `config/`: reviewed versioned runtime-registry sources.
- `tests/`: offline contracts, reliability, and compatibility checks.
- `older-files/`: archived script-based prototype and its supporting configs.
- `older-files/snowmaking analysis/main.py`: old one-shot OCR/CV/weather
  pipeline retained for compatibility only.
- `older-files/snowmaking analysis/cv_label_images.py` and
  `flagged_review.py`: old Tkinter labeling/review applications.
- `older-files/snowmaking analysis/cv_train_model.py`, `cv_predict.py`, and
  `cv_evaluate.py`: old CNN workflow.
- `older-files/snowmaking analysis/timestamp_*.py`: old timestamp/OCR tools.
- `quickstart.yaml`: detailed operator runbook and command reference.
- `docs/ROADMAP.yaml`, `TODO.md`, and `docs/TODO.md`: planned work.
- `docs/api.md`: public function/class reference.

The archived directory name `older-files/snowmaking analysis` contains a
space. Quote it in shell commands. Run commands from the repository root unless
a script explicitly says otherwise.

## Common commands

```bash
python -m venv venv
source venv/bin/activate
pip install -e .
snowmaking --help
snowmaking preflight
python "older-files/snowmaking analysis/help.py"
python "older-files/snowmaking analysis/main.py" --no-ocr
python "older-files/snowmaking analysis/cv_label_images.py"
bash older-files/train.sh --images /path/to/labeled_images --fast
```

Do not launch a full model training run, call the live weather/webcam services,
or open a Tkinter GUI merely as a validation step unless the user requests it.

## Change discipline

- Keep paths anchored to the repository root as the existing modules do; do
  not make behavior depend on the caller's current directory.
- Add or update docstrings for materially changed modules, functions, and
  classes. Update `docs/api.md` when the public Python surface changes.
- Keep generated datasets, label exports, images, models, evaluation output,
  credentials, and local environments out of commits unless the user
  explicitly asks to version a specific artifact.
- Do not commit, push, rewrite Git history, or replace model files unless the
  user asks.
- Preserve unrelated user changes in a dirty worktree.

## Validation

For ordinary Python edits, start with the smallest relevant check. A safe
repository-wide syntax check is:

```bash
python -m compileall -q src/snowmaking cloud_handler.py \
  "older-files/snowmaking analysis" older-files/snowmaking_trainer.py
PYTHONPATH=src python -m unittest discover -s tests -v
```

The offline unit suite covers the shared core and compatibility contracts. For
ML, GUI, network, or data-dependent changes, report what could and could not be
exercised. Never claim that a GUI flow or trained model was validated from
compilation alone.
