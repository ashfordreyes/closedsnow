# Megaplan part 2: one unified ClosedSnow system

Hand this whole file to a coding agent as its prompt. Written 2026-12-07 from a planning session with the user, after three read-only surveys of the repo. Every decision marked **Decided** was made by the user in that session. Do not reopen these decisions. If something in the repo contradicts them, stop and ask.

Part 1 (`megaplan.md`, 2026-12-04) built the chat-first `new-web/`, Storm Watch, `bin/closedsnow` and the mock guide. It has been carried out. Do not redo it.

---

## 0. Before you change anything

1. Read `AGENTS.md` and follow it. The rules are mandatory:
   - Add a `changelog.txt` line for every file you change, in the same turn.
   - Add the ADRs listed in section 10, and set old ADRs' Status lines as listed there. Never edit an old ADR's body.
   - Update the Miro board as described in section 10.
   - Do not commit or push unless the user asks. At each stop point (section 9), suggest a commit message and let the user commit.
   - Claude Code and Codex log conversations through hooks. Do not log by hand.
2. Read:
   - `docs/chat-guide.md` (product brief and the six planned tools).
   - ADRs 0005, 0009, 0019, 0022, 0026, 0028, 0033, 0034 and 0035.
   - `bin/closedsnow` and `bin/README.md`.
   - `snowmaking-analysis-v2/README.md`, `docs/migration.md`, `src/snowmaking/{paths,cli,processing,datasets,labels,registry,candidates}.py`.
   - `tropopoint/DESIGN.md` and `tropopoint/backend/app/main.py`.
3. Read the Miro board (https://miro.com/app/board/uXjVEKyAdio=/, see `docs/miro-board.md`). If it conflicts with this file, this file wins, because its decisions are newer. List the differences in your report.
4. **Run the baseline first** (section 8, check 0) and save the output. You will compare against it after every phase.
5. Current `git status`: `docs/conversations/prompts.md` is modified by the logging hook, which is expected. `tropopoint/frontend/next-env.d.ts` is modified too, and that file is deleted in phase 1, so ignore it.

## 1. Goal

The repo grew by absorbing two other repos (`tropopoint`, `snowmaking-analysis-v2`) and by replacing its web app twice. It now has three frontends, four unrelated Python setups, no CI, nested agent rules and logs, a CV project whose training and prediction code is missing, and a hosting ADR that the code does not follow.

Make it **one system with clear component boundaries**:

- **One component per folder at the root,** each with its own manifest, lockfile, tests and container image. No component imports another component's code. Components talk over HTTP or through files whose shape is a JSON Schema in `contracts/`.
- **The snowmaking CV project becomes `vision/`**, a staged pipeline: capture → preprocess → label → dataset → train → evaluate → predict. The deleted legacy code is restored into those stages.
- **Everything runs on the user's home PC** behind Cloudflare, in rootless Podman containers managed by systemd, with one gateway in front.
- **CI runs from the root `.github/`**, one workflow per component, filtered by path.

## 2. Decisions already made (do not reopen)

| Topic | Decision |
|---|---|
| Repo shape | **One repo, many services.** Backends are **not** merged into one process or one Python environment. |
| Renames | `tropopoint/backend/` → **`radar/`**, `snowmaking-analysis-v2/` → **`vision/`**, `new-web/` → **`web/`**. `api/`, `forecast/`, `bin/`, `datasets/`, `docs/` keep their names. |
| Dead frontends | **Delete** `old-web-exists-for-docs/` and `tropopoint/frontend/` (Next.js). The map lives only in `web/src/map/`. The rest of `tropopoint/` goes too (section 5.1). |
| Nested cruft | **Strip** nested `AGENTS.md`, `CLAUDE.md`, changelogs, TODOs, roadmaps and prompt logs from subprojects. Archive history files and move useful docs to the root (section 5.1). Root `AGENTS.md` is the only rule file. |
| CI | **Root `.github/workflows/`**, one workflow per component with `paths:` filters. Tests only, no deploy jobs. |
| Python | **Separate projects, one per component**, each with its own `pyproject.toml`, `uv.lock` and `.venv`, managed by `uv`. **No uv workspace and no root Python environment**, because a workspace resolves every member against one lock and the CV stack would conflict with the rest. |
| Legacy CV code | **Restore it into stages.** Recover the files deleted in upstream commit `977e68d` and port them into `vision/`'s staged layout, keeping their logic (section 6). |
| CV framework | **Keep TensorFlow/Keras** (MobileNetV2 transfer learning, as in the legacy code). Fix `docs/chat-guide.md`, which says PyTorch. |
| CV data | **Starting over.** No usable images, labels or weights survive. The pipeline must work from an empty data directory, starting with capture. |
| CV training | **Runs on Google Colab** (GPU), not on the host. The host builds a dataset bundle; Colab trains; the model artifact comes back to the host. |
| GCP code | **Delete** `vision`'s Google Cloud stack: Terraform, Cloud Run/Eventarc handler, Dockerfile for Cloud Run, Firestore and GCS adapters and the `[cloud]` extra. Keep the local adapters (filesystem + SQLite). It stays recoverable from git history. |
| Hosting | **Everything on the home PC**, as ADR-0019 says: web, guide, radar and the vision jobs. Cloudflare Tunnel, no port forwarding. |
| Host machine | Ryzen 7 2700X (8 cores), 16 GB RAM, RTX 2060 6 GB, 512 GB NVMe + 1 TB HDD. Runs Fedora 44 today; **the server OS is not chosen yet.** |
| Runtime | **Rootless Podman containers managed by systemd Quadlet files.** No Docker, no compose. |

## 3. Defaults chosen in planning (change only with the user's OK)

These were not asked of the user. They are the planner's recommendations. Follow them, and mention each in your report so the user can override it.

- **Python 3.12 in every project** (`.python-version` file). TensorFlow has no 3.14 wheels and Colab runs 3.12 **[verify Colab's current Python and TF versions before pinning]**. `vision`'s `requires-python >=3.13.9` must be lowered to allow 3.12.
- **One gateway: Caddy** in a container. It serves the built `web/` static files, proxies `/api/*` to the guide and `/v1/*` to radar, and **adds `x-radar-api-secret` server-side**. This is the "deployed radar proxy" that ADR-0022 and ADR-0034 left as a follow-up. `cloudflared` sends all traffic to Caddy and nothing else.
- **Deploy is pull-based and manual on the host:** `git pull`, then `closedsnow deploy`, which builds images locally and restarts units. Building images in CI and pulling them with `podman auto-update` is a follow-up, not this pass.
- **Vision runs as timers, not as a server:** capture → preprocess → predict runs on a systemd timer and writes files. The guide reads those files later. No vision HTTP API.
- **Keep the Python package name `snowmaking`** inside `vision/` (distribution name `closedsnow-vision`) to limit churn. The CLI stays `snowmaking`.
- **Data on the host lives under one data root on the 1 TB HDD**, mounted into containers. Each component keeps its current env var for its own directory (for example `CLOSEDSNOW_DATASETS` for `api/`). In development the defaults are repo-local gitignored folders.

## 4. What exists today (verified 2026-12-07)

**Root:** no root `pyproject.toml`, `package.json`, Makefile or CI. The only orchestrator is `bin/closedsnow` (Python, standard library; `start dev|prod`, `chat`, `check`). It hard-codes `tropopoint/backend`, `tropopoint/backend/.venv` and `new-web` (lines 24–36, 181, 380–384, 535–545, 614–656). `.githooks/pre-commit` runs a secret scan (ADR-0027).

**`new-web/`:** Vite 8, React 19, TypeScript 7, Tailwind 4, Firebase, MapLibre, Vitest, npm. Routes `/` chat, `/about`, `/login`, `/map` (Storm Watch, `src/map/`). `vite.config.ts` proxies `/v1` → `RADAR_BACKEND` (adds the secret) and `/api` → `CHAT_BACKEND`. Stray tracked file: `new-web/starterprompt.md`. `package.json` name is `closedsnow-new-web`.

**`api/`:** the guide harness (ADR-0035). FastAPI, Pydantic AI, FastMCP. `api/pyproject.toml`, pip, no lockfile. Runs with `uvicorn guide.app:app_factory --factory --port 8100`. Only `get_conditions` is built; it reads `datasets/*.json`. Tests: `api/tests/test_guide.py`.

**`tropopoint/`:**
- `backend/`: FastAPI radar tile server, package `radar-api`. Endpoints `/healthz` and `/v1/*` (status, stations, alerts, outlooks, cape, snowsquall, mesoscale discussions, composite, goes, radars incl. volume and cross-section). Every request needs `x-radar-api-secret`. Pulls NEXRAD, MRMS and GOES from public S3, plus NWS and SPC over HTTP. The cache is a GCS bucket if `RADAR_CACHE_BUCKET` is set, otherwise `/tmp/radar-cache`.
  - Tests: 92 passing (`.venv/bin/python -m pytest -q`).
  - Its `Dockerfile` targets Cloud Run (port 8080, `K_SERVICE`).
  - `radar_api.egg-info/` is committed by mistake.
  - `main.py:62` uses the deprecated `@app.on_event("startup")`.
  - `backend/.env.example` puts a personal email in `NWS_USER_AGENT`.
  - No CI workflow exists, here or in the user's upstream clone.
- `frontend/`: Next.js 16 copy of the map, superseded by `new-web/src/map/`.
- `bin/tropopoint`: launcher, superseded by `bin/closedsnow`.
- `DESIGN.md`: still the design reference for Storm Watch (ADR-0034).
- Other files: `DEPLOYMENT.md` (Vercel/Cloud Run, stale), `PLAN.txt` (3D work, not wanted), `CLAUDE.md` ("FirnDB"), `README.md`, its own `.gitignore`, empty `package-lock.json` files.

**`snowmaking-analysis-v2/`** (package `snowmaking`, setuptools, `requires-python >=3.13.9`, core dependency Pillow, extras `[legacy]` and `[cloud]`):
- `src/snowmaking/`: contracts and governance around the CV pipeline:
  - `labels.py`: label schema `snowmaking`, `no_snowmaking`, `snow_in_frame`, `obscured`, `lens_covered`.
  - `registry.py`: cameras and ROIs.
  - `timestamps.py`: timestamp resolution with an OCR *port*.
  - `processing.py`: `ImageProcessor` with injected predictors.
  - `datasets.py`: chronological, event-grouped split manifests.
  - `candidates.py`: candidate/promotion governance.
  - `preflight.py` (2,929 lines), `review_sync.py`, `outcomes.py`, `weather_history.py`.
  - `adapters/{local,cloud,legacy}.py`.
  - `cli.py`: `preflight`, `process-image`, `run-local`, `sync-review`, `train-candidate`, `evaluate-candidate`, `publish-candidate`, `promote-model`.
- **What is broken or missing:**
  - `train-candidate` always returns `blocked`.
  - The only real predictor (`adapters/legacy.py`) imports `older-files/snowmaking analysis/cv_predict.py`, which does not exist.
  - `paths.py` points at `older-files/…` and `dataset/massanutten-historical-weather-data.csv`, which exist nowhere.
  - `tests/test_legacy_contracts.py` reads `older-files/` with no skip guard.
  - `config/registry.v1.json` is missing; only `registry.v1.example.json` exists.
- **Root detection is broken in the monorepo.** `paths.py` requires both `pyproject.toml` and `AGENTS.md` in one folder, so it only works because the nested `AGENTS.md` exists. Deleting that file breaks it (section 5.3).
- `cv_label_images.py` (top level, Tkinter) sets `REPO_ROOT = parent.parent`, which now resolves to the **monorepo root**, so it would write label files there. It is a newer copy of the legacy labeler.
- `remove_night_images.py` (top level) filters night frames.
- Tests use `unittest`: `PYTHONPATH=src python -m unittest discover -s tests`.
- Cruft: `AGENTS.md`, `CLAUDE.md`, `CHANGELOG.md`, `TODO.md`, `docs/TODO.md`, `docs/ROADMAP.yaml`, `docs/SESSION_HANDOFF.md`, `ideas.md`, `quickstart.yaml`, `prompts.txt`, `docs/prompts.txt`, `docs/prompt-log.md`, `docs/audits/…` (a 476 KB HTML report), `.github/workflows/ci.yml` (never runs from a subfolder), and a nested `.gitignore` and `.dockerignore`.

**The deleted legacy CV code.** The user's upstream clone at `/home/a/Developer/snowmaking-analysis-v2` (clean, at `c77a98d`) has it in history. Commit `977e68d` (2026-08-18) deleted `older-files/`, 29 files and about 11,900 lines. Read it with:
```
git -C /home/a/Developer/snowmaking-analysis-v2 show '977e68d^:older-files/snowmaking analysis/<file>'
```
Note the space in `snowmaking analysis`. The files:
- `main.py`: webcam fetch → OCR → CV → weather → flag → log. `WEBCAM_URL` is defined in its config.
- `cv_train_model.py`: TF/Keras MobileNetV2, `sklearn` `train_test_split`.
- `cv_predict.py`, `snowmaking_predictor.py`: two predictors; find out which one is canonical.
- `cv_evaluate.py`.
- `timestamp_reader.py`, `timestamp_labeler.py`, `timestamp_finetune.py`: OCR of the burned-in timestamp.
- `cv_label_images.py`, `snowmaking_labeler.py`, `flagged_review.py`, `cv_reset_labels.py`.
- `extract_timelapse_frames.py`, `weather_api.py`, `weather_crossref.py`.
- Helpers: `file_renamer.py`, `image_deleter.py`, `dataset_reset.py`, `help.py`, `quick_start.py`, `setup_project.py`, `test.py`, `example_integration.py`.
- `../snowmaking_trainer.py`, `../train.sh` (assumed an RTX 2060 under WSL2).
- Config: `../roi_config.json`, `../timestamp_roi_config.json`.

**No weights, images or labels exist anywhere.** They were always gitignored.

**Other folders:**
- `forecast/`: `pyproject.toml` (Python >=3.12,<3.14) and `scripts/download_hrrr.py`, which reads `datasets/hrrr_size_test/cells.json`. No tests.
- `datasets/`: gitignored data. Three WeatherSTEM seasons plus `hrrr/` and `hrrr_size_test/`.
- `manualsnow/home.html`: the user's copy source (ADR-0017).
- `ideas/`: `ideas.txt` and a `.pptx`.

**Stale docs and ADRs** (fix through new ADRs and Status lines, section 10):
- ADR-0018 says `web/` is the app.
- ADR-0019 says "no third-party login" (contradicted by 0026, Firebase).
- ADR-0026 says tropopoint "already uses Identity Platform", which is false in the code.
- ADR-0028 says the harness sits "behind Open WebUI".
- ADR-0005 promised `contracts/`, `vision/` and `docs/architecture.md`, and none exist.
- `docs/chat-guide.md` cites ADR-0023 and says "PyTorch webcam CNN".
- `docs/plan.md` mentions Open WebUI.

## 5. Phase 1: layout, renames and cleanup

### 5.1 Moves and deletions

Use `git mv` and `git rm` so history follows the files. After the moves, the root holds:

```
api/         guide harness (unchanged)
radar/       was tropopoint/backend
vision/      was snowmaking-analysis-v2
web/         was new-web
forecast/    unchanged
contracts/   new: JSON Schemas shared between components
deploy/      new in phase 4: Containerfiles' shared bits, Quadlets, Caddyfile, cloudflared template
bin/         closedsnow CLI + mock_guide.py
datasets/    gitignored data (unchanged)
docs/        ADRs, conversations, architecture.md (new), plan.md, chat-guide.md, miro-board.md
manualsnow/, ideas/   unchanged
```

**`tropopoint/`:**
- `backend/` → `radar/`.
- `DESIGN.md` → `docs/storm-watch-design.md`. Update ADR-0034 references by noting the new path in the new ADR, and update the reference in `web/` code comments.
- Delete `frontend/`, `bin/tropopoint`, `PLAN.txt`, `DEPLOYMENT.md`, `CLAUDE.md`, `README.md`, `.gitignore`, the empty `package-lock.json` files and `radar_api.egg-info/`. Before deleting `README.md` and `DEPLOYMENT.md`, move anything still true about the backend (env vars, data sources, how to run) into a short `radar/README.md`.
- Then `tropopoint/` must be gone entirely.

**`radar/`:**
- Replace the personal email in `.env.example`'s `NWS_USER_AGENT` with a placeholder such as `ClosedSnow (contact: you@example.com)`.
- Delete the GCS cache branch only if it is dead after section 7. The decision covers `vision`'s GCP code, not radar's, so **ask before removing radar's GCS cache**, or leave it and note it.

**`snowmaking-analysis-v2/` → `vision/`:**
- Move to `docs/conversations/archive/snowmaking-analysis-v2/`, **unchanged**: `prompts.txt`, `docs/prompts.txt` (rename it `docs-prompts.txt`), `docs/prompt-log.md`, `CHANGELOG.md`. They are history and the root rules forbid rewriting logs.
- Fold anything still useful from `ideas.md`, `TODO.md`, `docs/TODO.md`, `docs/ROADMAP.yaml` and `quickstart.yaml` into `vision/README.md` (a "Not built yet" section) or `docs/chat-guide.md`'s ideas list, then delete them. Keep the rule from `ideas.md` that **only human-reviewed labels may train a model**.
- Delete `AGENTS.md`, `CLAUDE.md`, `docs/SESSION_HANDOFF.md`, `docs/audits/`, `.github/`, `.dockerignore`, and the GCP stack (section 6.1).
- Merge the nested `.gitignore` into the root `.gitignore`, scoped to `/vision/`, and drop its exceptions for files that do not exist (`older-files/*.json`, the `Zone.Identifier` line).

**Delete:** `old-web-exists-for-docs/`, `new-web/starterprompt.md`.

**Keep but rename:** none. `megaplan.md` and this file stay at the root as records.

### 5.2 Fix every reference

After the moves, `grep -rn` for `tropopoint`, `new-web`, `snowmaking-analysis-v2`, `old-web-exists-for-docs` and `older-files` across the repo, excluding `docs/conversations/`, `changelog.txt` and old ADR bodies (those are history; leave them). Fix:
- `bin/closedsnow`: `BACKEND`, `FRONTEND`, the setup hints, the `.env` path and the venv paths. Venvs now come from `uv` (`<component>/.venv`).
- `bin/README.md`, `api/README.md`, `docs/chat-guide.md`, `docs/miro-board.md`, `docs/plan.md` (point the stale lines to the current ADRs; do not rewrite the plan).
- `web/package.json` name → `closedsnow-web`. `web/.env.example` comments.
- Code comments in `web/src/map/` that credit tropopoint may stay, but point any path to `docs/storm-watch-design.md`.

The user-visible name is **ClosedSnow**. Repo, package and CLI names are **closedsnow**. Fix "Closed Snow" and "FirnDB" where they are user-visible or in current docs.

### 5.3 `vision/` root detection

`paths.py` must not depend on `AGENTS.md`. Resolve the **component root** (`vision/`) in this order:
1. an explicit argument;
2. `SNOWMAKING_REPO_ROOT` (keep the name for compatibility, document it as the *vision* root);
3. the folder holding the `pyproject.toml` whose `[project].name` is `closedsnow-vision`, found by walking up from `__file__`.

Then remove the `older-files` paths:
- `legacy_*`, `roi_config`, `labels_*`, `models`, `reviewed_images` point into the new data root (section 6.2).
- ROI config moves into the registry (section 6.3).

Update `tests/test_paths.py` and add a test that deleting `AGENTS.md` changes nothing.

## 6. Phase 2 and 3: `vision/` as a staged CV pipeline

### 6.1 Delete the GCP stack (Decided)

Delete `infra/terraform/`, `cloud_handler.py`, `src/snowmaking/cloud_event.py`, `adapters/cloud.py`, the `Dockerfile` (a new Containerfile comes in phase 4), the `[cloud]` extra and their tests (`tests/test_cloud_event.py` and any cloud adapter tests). Remove the cloud branches from `adapters/__init__.py`, `cli.py` and `preflight.py`. Every remaining test must pass.

### 6.2 Data layout (never in git)

One data root, set by `SNOWMAKING_DATA_DIR`. In development it defaults to `vision/data/` (gitignored); on the host it is a folder on the HDD. Inside it:

```
raw/<resort>/<camera>/YYYY/MM/DD/<resort>_<camera>_<YYYY-MM-DDTHH-MM-SSZ>.jpg
quarantine/          frames that failed checks, with a reason file
crops/               ROI crops, derived and safe to delete
labels/              human labels (the only hand-made data, back it up)
datasets/<id>/       split manifests + a bundle zip for Colab
models/<model-id>/   model.keras + model_card.json
metadata.sqlite3     the existing SQLiteMetadataStore
observations/latest.json   newest prediction per camera (contract, section 6.4)
```

Gitignore all of it. Add `vision/data/.gitkeep` only if the code needs the folder to exist; otherwise create folders at runtime.

### 6.3 The stages

**Triage first.** Extract the 29 legacy files to the session scratchpad (never into the repo as-is). Write `vision/docs/legacy-triage.md`: one row per legacy file, giving the stage it goes to, whether it is ported, merged into an existing `src/snowmaking` module, or dropped, and why. Rules:
- **When `src/snowmaking` already owns a concern, extend it.** Do not add a parallel legacy path. Examples: `datasets.py` owns splits, `labels.py` owns the label schema, `registry.py` owns cameras and ROIs, `processing.py` owns the per-image flow, `candidates.py` owns promotion.
- Of `cv_predict.py` and `snowmaking_predictor.py`, keep one predictor. Pick by reading both, and record why.
- `cv_label_images.py` exists twice. The top-level copy is newer (edited in commit `9618063`). Diff them and keep the newer behaviour.
- Drop one-off helpers (`help.py`, `quick_start.py`, `setup_project.py`, `test.py`, `example_integration.py`, `dataset_reset.py`, `image_deleter.py`, `file_renamer.py`) unless the triage finds something a stage needs.
- `weather_api.py` and `weather_crossref.py`: the weather context overlaps `forecast/` and the guide's `get_conditions`. Do not build a shared weather library. Keep only what a vision stage actually reads, inside `vision/`, and say in the triage what overlaps.

Then build the stages as modules under `src/snowmaking/`, each reachable from the `snowmaking` CLI:

1. **capture** (`snowmaking capture`): fetch the live snapshot for each camera in the registry, from legacy `main.py`'s `fetch_webcam_image`.
   - Save into `raw/` with the UTC naming above.
   - Skip night frames (from `remove_night_images.py`; use sun position or the registry's daylight window, not a fixed clock).
   - Dedupe identical frames by hash.
   - Send a descriptive `User-Agent`. Keep the interval in the registry, **default 15 minutes, daylight only**.
   - **Ask the user to confirm the webcam URL(s) and that capturing them is allowed by the resort's terms before enabling the timer in phase 4.**
2. **preprocess** (`snowmaking process-image` / `run-local`, existing): timestamp OCR from `timestamp_reader.py` behind the existing OCR port in `timestamps.py`, then ROI crop, then the existing quarantine and preflight checks.
   - `roi_config.json` and `timestamp_roi_config.json` become fields of the registry (`config/registry.v1.json`, created from the example). The registry is the one place cameras and ROIs are defined.
   - Keep OCR dependencies in an optional extra.
3. **label** (`snowmaking label`): the Tkinter labeler and `flagged_review.py`.
   - Fix `REPO_ROOT` to use the data root.
   - Write labels in the `labels.py` schema with a `reviewed_by` and `reviewed_at`.
   - `review_sync.py` stays the import/export path.
   - The labeler is a desktop tool. It must run from any clone, with `SNOWMAKING_DATA_DIR` pointing at a copy or a mount of the host's data.
4. **dataset** (`snowmaking build-dataset`): use `datasets.py`'s **chronological, event-grouped splits**. **Remove the legacy `train_test_split` random split**: neighbouring frames are near-duplicates, so a random split leaks.
   - Only human-reviewed labels are used.
   - Output: a split manifest plus a **bundle zip** (crops + manifest + label schema version + SHA-256 of every file) ready to upload to Google Drive.
5. **train** (Colab, Decided): port `cv_train_model.py` into `snowmaking.train` and drive it from `vision/notebooks/train_colab.ipynb`.
   - The notebook only: mounts Drive, installs `vision` with the `train` extra from the repo (git URL or uploaded wheel), runs the train module against the bundle, and saves the artifact to Drive.
   - Keep notebook outputs cleared in git.
   - The artifact is `models/<model-id>/model.keras` plus `model_card.json`, holding:
     - model id and created time;
     - dataset manifest hash and label schema version;
     - TensorFlow and Keras versions;
     - input size and class list;
     - validation and test metrics.
   - `snowmaking train-candidate` stops returning a hard-coded `blocked`. On the host it prints the Colab steps, because training does not run there.
6. **evaluate** (`snowmaking evaluate-candidate`): port `cv_evaluate.py`. It produces the metrics and confusion matrix on the held-out split and records them through `candidates.py`.
7. **predict** (`snowmaking predict` / within `run-local`): port the chosen predictor as the real predictor adapter for `ImageProcessor`. It replaces `adapters/legacy.py`, which is then deleted.
   - It loads only a **promoted** model (`promote-model`).
   - It **refuses a model whose TF/Keras major.minor differs from the installed one**, with a clear error. Training and inference versions must match.
   - With no promoted model, it records "no model" and still writes `observations/latest.json` with `available: false`. This is the state right after this work, because no weights exist.

**Dependencies (in `vision/pyproject.toml`):**
- Base: Pillow and whatever `src` needs without ML.
- Extras: `ocr`, `ml` (TensorFlow, numpy, scikit-learn only if still used, matplotlib only if evaluation needs it), `label`, `dev`.
- Pin TensorFlow to one minor version and use the same pin in the notebook.
- The host container installs base + `ocr` + `ml`.
- CI installs base + `dev`. Tests that need TensorFlow are skipped when it is missing, with a reason, and **one** CI job installs `ml` to run them.

**Tests:**
- Keep `unittest` tests but run them with `pytest`, so `closedsnow check` and CI use one runner.
- Rewrite `test_legacy_contracts.py` to test the ported modules.
- Add tests for:
  - the capture file naming and dedupe (with a fake HTTP response);
  - the split leakage rule (no event and no adjacent frames across splits);
  - the bundle manifest hashes;
  - the model-card version check;
  - the "no model" observation.
- Do not train a real model in tests. A tiny Keras model built in the test is fine in the `ml` job.

### 6.4 The vision → guide contract

Create `contracts/webcam-observation.v1.schema.json` (JSON Schema 2020-12), the shape of `observations/latest.json`. Per camera:
- `resort`, `camera`, `captured_at` (UTC);
- `image_path` (relative to the data root);
- `available`, `reason`;
- `model_id`, `labels` (per ROI: label and confidence);
- `summary`: one quotable line, per `docs/chat-guide.md`, for example `Summit cam, 9:40 AM: snowmaking on (confidence 0.93).`

`vision` validates its output against the schema in tests. The guide's `check_webcam` tool reads this file. **Building that tool is a follow-up**, because there is no model yet. Mention it in the report.

Add a `contracts/README.md` saying who produces and who consumes each schema, and that a producer change needs a schema version bump.

## 7. Phase 2 (continued): Python tooling and CI

### 7.1 uv per project

For `api/`, `radar/`, `forecast/` and `vision/`:
- `.python-version` = 3.12. Check that each project's dependencies resolve on 3.12; if one cannot, stop and ask.
- `uv lock`, committed. The venv is `<component>/.venv`. Setup is `uv sync` (plus `--extra` where needed).
- `bin/closedsnow` uses `<component>/.venv/bin/python` and prints `cd <component> && uv sync` as the setup hint.
- Move `radar`'s `@app.on_event("startup")` to a lifespan handler. It is a small, safe fix that keeps tests quiet. Keep behaviour identical.

Do not add a root `pyproject.toml`, uv workspace, Makefile or justfile. `bin/closedsnow` stays the one entry point.

### 7.2 `closedsnow check` covers everything

Add rows for:
- `vision` (pytest, base);
- `vision ml` (SKIP if the `ml` extra is not installed);
- `forecast` (SKIP "no tests yet");
- `contracts` (every `contracts/*.schema.json` is valid JSON Schema; this needs no new dependency if a component venv already has `jsonschema`, otherwise run it inside `vision`'s venv).

Keep every existing row.

### 7.3 CI (`.github/workflows/`, Decided)

One workflow per component, each with `on: push` and `pull_request` filtered by `paths:` (its own folder, `contracts/**`, and the workflow file):
- `web.yml`: Node (match the local major, record it in `web/.nvmrc`), `npm ci`, `npm run build`, `npm test`.
- `api.yml`, `radar.yml`, `forecast.yml`: `astral-sh/setup-uv`, `uv sync --locked`, pytest.
- `vision.yml`: a base job, plus an `ml` job installing the `ml` extra.
- `secrets.yml` (no path filter): run the same scan as `.githooks/pre-commit` on the diff.

No deploy jobs and no repository secrets needed. Use pinned major versions of actions.

## 8. Phase 4: self-hosting on the home PC

Everything goes in `deploy/`, plus one `Containerfile` per component in its own folder. **Do not create Cloudflare resources, buy a domain, or install anything on the host.** Write the files and the runbook; the user runs them.

### 8.1 Services

| Unit | Image | Listens | Notes |
|---|---|---|---|
| `closedsnow-gateway` | Caddy | 127.0.0.1:8080 only | Serves `web/dist`, `/api/*` → guide, `/v1/*` → radar with the secret header added. Sets security headers (CSP fit for Firebase and MapLibre, HSTS via Cloudflare, `X-Content-Type-Options`, `Referrer-Policy`). |
| `closedsnow-guide` | `api/Containerfile` | pod network only | Real `api/`, Firebase verification on (`FIREBASE_PROJECT_ID`). **Never** `GUIDE_ALLOW_ANONYMOUS` in production. |
| `closedsnow-radar` | `radar/Containerfile` | pod network only | Local disk cache on a volume, `RADAR_API_SECRET` ≥ 32 bytes from a Podman secret. |
| `closedsnow-tunnel` | `cloudflared` | outbound only | Ingress: hostname → `http://gateway:8080`. Token from a Podman secret. |
| `closedsnow-vision.timer` + `.service` | `vision/Containerfile` | none | Runs capture → preprocess → predict every 15 min in daylight. Writes into the vision data volume. **Disabled by default** until the user confirms the webcam (section 6.3). |

- Use Quadlet files (`.container`, `.network`, `.volume`, `.timer`) for rootless Podman under a dedicated user. Put them in `deploy/quadlet/`. **Check the Quadlet syntax against the Podman version in Fedora 44** and note the minimum Podman version.
- Containers: non-root user, read-only root filesystem where the app allows it, `NoNewPrivileges`, no added capabilities, only the volumes they need, health checks, `Restart=on-failure`.
- The guide reads `vision`'s `observations/` **read-only** and `datasets/` read-only.
- Secrets (`RADAR_API_SECRET`, the LLM API key, the tunnel token, Firebase config) go in Podman secrets, created by a documented command. Never in the repo, never in an image, never printed.
- `web` is built in a build stage and copied into the gateway image. There is no Node at runtime.

### 8.2 `closedsnow deploy`

Add a `deploy` command to `bin/closedsnow`:
- builds the images whose folder changed since the last deploy (or `--all`);
- installs the Quadlets into `~/.config/containers/systemd/`;
- runs `systemctl --user daemon-reload` and restarts the changed units;
- waits for the health checks and prints a table.

`closedsnow deploy --dry-run` prints what it would do. It never runs `git pull` itself.

### 8.3 Security and efficiency (the user asked about both)

Write `deploy/README.md` as a runbook in plain language:
- Install steps.
- The server OS choice: **the plan must work on any systemd Linux with a recent Podman**. Recommend staying on Fedora (Server edition, or the current install with `dnf-automatic` security updates), since Podman and Quadlet are first-class there. Say what changes on Debian or Ubuntu Server.
- How to create the Cloudflare Tunnel and DNS.
- A **"Security checklist"** section:
  - no inbound ports (firewall closed except SSH from the LAN, key-only);
  - automatic security updates;
  - rootless containers;
  - secrets handling;
  - a Cloudflare rate-limiting rule on `/api/*` (LLM cost) and a spend cap on the LLM API key;
  - Firebase authorised domains;
  - what an attacker gets if each container is compromised.
- An **"Efficiency"** section:
  - expected load on the 8-core / 16 GB host (radar tile rendering is the CPU-heavy part);
  - Cloudflare caching for the static site;
  - which radar responses could be cached at the edge (a follow-up);
  - a note that the GPU is unused by the server, so it is free for local work.
- A **"Backups"** section (ADR-0019, R2): the guide's SQLite log, `vision/labels/`, `vision/models/`, `vision/metadata.sqlite3`, and the mountain notes when they exist.
  - Raw images are large and re-capturable going forward; ask the user whether to back them up.
  - Write a backup script and a timer, but leave them **disabled** until the user adds R2 credentials.
- **"Updating"**: `git pull && closedsnow deploy`.

### 8.4 Local development stays the same

`closedsnow start dev` keeps working with the new paths: mock guide, radar via uv venv, Vite. Containers are for production only. Do not make development need Podman.

## 9. Order of work and stop points

0. **Baseline.** Run `closedsnow check`, `cd tropopoint/backend && .venv/bin/python -m pytest -q`, and `cd snowmaking-analysis-v2 && PYTHONPATH=src python -m unittest discover -s tests`. Save the output. Expect the legacy-contract test to error.
1. **Phase 1** (section 5): moves, deletions, references, `vision` root detection. Re-run the baseline commands at their new paths: the same tests pass, except the legacy-contract test.
   - **STOP.** Report the new tree (`tree -L 2 -I node_modules`), the test results and a suggested commit message.
2. **Phase 2** (sections 6.1, 7): delete the GCP stack, uv everywhere, `closedsnow check` rows, CI.
   - **STOP.** Report and suggest a commit.
3. **Phase 3** (sections 6.2–6.4): triage, stages, contract, notebook, tests.
   - **STOP.** Report what each stage does, the triage table summary, and exactly what the user must do to start collecting data.
4. **Phase 4** (section 8): containers, Quadlets, gateway, deploy command, runbook.
   - **STOP.** Report.
5. **Records** (section 10) and the final acceptance checks (section 11).

If running non-interactively, continue past stop points, but put each stop report in the final report.

## 10. Records to update (AGENTS.md)

**ADRs.** The next free number is **0036**; check `docs/adr/` first.

- **ADR-0036: Unified monorepo layout.**
  - Cover: the renames, the deletions, one folder per component, no cross-component imports, `contracts/` as the interface, `docs/architecture.md`.
  - Status changes:
    - ADR-0018 → `superseded by ADR-0036` (`web/` is now the former `new-web/`).
    - ADR-0009 → `superseded by ADR-0038`.
    - ADR-0022 → `superseded by ADR-0036`. Note in 0036 that the deployed proxy is now the gateway (ADR-0039).
- **ADR-0037: One uv project per Python component, Python 3.12, no workspace.**
  - Alternatives: a uv workspace (one shared lock, so TensorFlow conflicts reach every service); one root venv; pip with no locks (today, unreproducible).
- **ADR-0038: `vision/` is a staged CV pipeline. Legacy code restored, TF/Keras, Colab training.**
  - Cover: the stage list, the data layout, chronological splits replacing random splits, the model card and version check, human-reviewed labels only, GCP stack deleted, the observation contract.
  - Alternatives: rewrite in PyTorch (rejected by the user; `chat-guide.md` is corrected); train on the host's RTX 2060 (the user chose Colab); keep the GCP stack dormant (rejected).
- **ADR-0039: Self-host with rootless Podman + Quadlet behind a Caddy gateway and Cloudflare Tunnel.**
  - Cover: the units, secrets, the gateway as the deployed radar proxy, the security checklist, manual pull-based deploys.
  - Restate that sign-in is Firebase (ADR-0026), which corrects ADR-0019's "no third-party login".
  - ADR-0019 → `superseded by ADR-0039`.
  - Alternatives: Docker Compose (root daemon), plain systemd + venvs (weak isolation), a GCP VM or Cloud Run (costs money; the user wants it cheap).
- **ADR-0040: CI in root `.github/workflows`, one workflow per component, tests only.**
- ADR-0028 → `accepted (Open WebUI text superseded by ADR-0031/0032)`. ADR-0026's tropopoint claim is corrected in ADR-0039's text; do not edit 0026's body.

**`docs/architecture.md`** (promised by ADR-0005): one table with each component, its purpose, language, entry point, port, test command, data it reads and writes, and its container. Below it, the request flow: browser → Cloudflare → gateway → guide / radar / static, and the vision timer → `observations/` → guide. Keep it under 80 lines. Link it from `AGENTS.md`'s top section (add one line; that is a convention change, so log it in the changelog and cover it in ADR-0036).

**`docs/chat-guide.md`:** change the request flow to the gateway, ADR-0023 → ADR-0032, and "PyTorch webcam CNN" → "TF/Keras webcam CNN (ADR-0038)".

**`changelog.txt`:** one line per logical change, time from `date -u +"%Y-%m-%d %H:%M:%SZ"`.

**Miro board:**
- Rename the boxes to `web/`, `radar/`, `vision/`.
- Remove the Next.js tropopoint frontend and old `web/` boxes, or mark them deleted.
- Add `contracts/`, the gateway (Caddy), `cloudflared`, the vision timer, and the `observations/latest.json` → guide connector (dashed, labelled "follow-up: check_webcam").
- Show the vision stages as a chain inside the `vision/` box, with "train (Colab)" outside the host boundary.
- Add a host boundary around everything that runs on the home PC.
- **Never recolour existing tags.** Colours on new tags are guesses: say so in your report.
- Add a blue status sticky with the date.
- Check that every ADR number on the board exists in `docs/adr/`.

## 11. Acceptance checks (run them and report the real output)

1. `ls` at the root shows the layout in 5.1. `tropopoint/`, `snowmaking-analysis-v2/`, `new-web/` and `old-web-exists-for-docs/` do not exist.
2. `grep -rn "tropopoint\|new-web\|snowmaking-analysis-v2\|old-web-exists-for-docs\|older-files" --exclude-dir={node_modules,.venv,.git,conversations} . | grep -v changelog.txt | grep -v 'docs/adr/00[0-3]'` returns nothing but deliberate credits. Paste anything left and explain it.
3. `find . -name AGENTS.md -o -name CLAUDE.md | grep -v node_modules` shows only the root files.
4. In each Python component, `uv sync --locked` then pytest passes. Paste the counts. Radar must still show 92+ passing.
5. `cd web && npm ci && npm run build && npm test` passes.
6. `closedsnow check` exits 0. Paste its table. The `vision ml` row passes or is a SKIP with a reason.
7. `closedsnow start dev --no-radar` and `closedsnow start dev` still work. `/` chats with the mock, and `/map` loads tiles.
8. Vision, run with `SNOWMAKING_DATA_DIR` pointing at a fresh scratchpad folder:
   - `snowmaking preflight` reports clearly that there is no model and no labels, and fails nothing it should not.
   - `snowmaking capture --once` saves one frame with the right name, **only after the user has confirmed the webcam URL**. Otherwise test with a local image and say so.
   - `run-local` on that frame writes `observations/latest.json`, which validates against the contract with `available: false`.
   - `snowmaking build-dataset` with a few fake reviewed labels produces a bundle whose manifest hashes verify.
9. `vision/notebooks/train_colab.ipynb` has cleared outputs. The steps in `vision/README.md` are enough for the user to run it. You cannot run Colab; say so.
10. `podman build` succeeds for every Containerfile, if Podman is available. `closedsnow deploy --dry-run` prints a sensible plan. Do not start the production units unless the user asks.
11. The workflow YAML files are valid. Run `actionlint` if available; otherwise parse them and say so.
12. The secret scan passes on the full diff. No personal email remains in `radar/.env.example`.

## 12. Non-goals (do not build)

- The guide's `check_webcam` tool, or any other of the five unbuilt guide tools.
- Training a real model, or collecting or labelling data beyond the smoke test in check 8.
- Removing radar's 3D volume and cross-section endpoints, even though no frontend uses them now (a follow-up).
- Building images in CI, a container registry, or `podman auto-update`.
- Creating Cloudflare, R2, Firebase or Google resources, or changing anything on the host outside the repo.
- Switching the CV framework, or merging `forecast/` and `vision/` weather code.
- New product features, copy or pages.

## 13. Report at the end

Write the report in short, plain language:
- What changed per phase, and the real output of each acceptance check.
- The defaults from section 3, so the user can confirm or override each.
- The legacy triage summary: what was ported, merged and dropped.
- What the user must do next, in order:
  - confirm the webcam URL and terms;
  - enable the capture timer;
  - label;
  - build a bundle;
  - run the Colab notebook;
  - promote the model.
- What you skipped and why.
- The Miro tag colours you guessed.
- Follow-ups:
  - `check_webcam` in the guide;
  - `closedsnow start` running the real `api/`;
  - CI-built images with `podman auto-update`;
  - edge caching for radar;
  - removing the unused 3D endpoints;
  - raw-image backups;
  - choosing the server OS.
