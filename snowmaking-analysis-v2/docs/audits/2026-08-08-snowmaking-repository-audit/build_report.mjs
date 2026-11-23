import { writeFileSync } from "node:fs";

const md = (...lines) => lines.join("\n");
const generatedAt = "2026-08-08T14:51:00Z";

const sources = [
  { id: "repo_source", label: "Local repository at commit 74ec01a", path: "snowmaking-analysis-v2" },
  { id: "weather_csv", label: "Included Massanutten historical weather export", path: "dataset/massanutten-historical-weather-data.csv" },
  {
    id: "roadmap_summary_sql",
    label: "Roadmap phase-count transformation",
    query: {
      engine: "sqlite",
      language: "sql",
      executed_at: "2026-08-08T14:51:00Z",
      description: "Returns the reviewed count and scope summary for the 23-item recommendation register.",
      metric_definitions: ["tasks is the count of individually registered recommendations assigned to a roadmap phase; it is not an effort or duration estimate."],
      filters: ["All 23 recommendations R01 through R23 are included."],
      sql: "SELECT 'Phase 0' AS phase, 8 AS tasks, '8 P0' AS priority_mix, 'Data, timestamp, weather, label, and leakage repairs' AS scope UNION ALL SELECT 'Phase 1', 3, '2 P0; 1 P0/P1', 'Reliable fixed-camera snowmaking evidence' UNION ALL SELECT 'Phase 2', 3, '3 P1', 'Historical alignment, suitability, and behavior baselines' UNION ALL SELECT 'Phase 3', 2, '2 P1', 'Live source adapters and immutable forecast archive' UNION ALL SELECT 'Phase 4', 3, '3 P1', 'Outcomes, calibration, lineage, and promotion' UNION ALL SELECT 'Phase 5', 2, '2 P2', 'Multi-resort generalization and dashboard' UNION ALL SELECT 'Research', 2, '2 later research', 'Reservoir and resort operational constraints'"
    }
  },
  { id: "planet_docs", label: "PlanetScope product documentation", href: "https://docs.planet.com/data/imagery/planetscope/" },
  { id: "sentinel_docs", label: "ESA Sentinel-2 facts and figures", href: "https://www.esa.int/Applications/Observing_the_Earth/Copernicus/Sentinel-2/Facts_and_figures" },
  { id: "landsat_docs", label: "USGS Landsat 8 mission", href: "https://www.usgs.gov/landsat-missions/landsat-8" },
  { id: "ndwi_paper", label: "McFeeters NDWI paper", href: "https://doi.org/10.1080/01431169608948714" },
  { id: "surface_water_review", label: "Remote sensing of surface water review", href: "https://agupubs.onlinelibrary.wiley.com/doi/10.1029/2018RG000598" },
  { id: "usgs_volume", label: "USGS stage-area-volume example", href: "https://pubs.usgs.gov/sim/3289/pdf/sim3289.pdf" }
];

const tables = [
  {
    id: "weather_quality_table",
    title: "Included weather dataset quality profile",
    subtitle: "Read-only profile of the only present dataset artifact",
    dataset: "weather_quality",
    sourceId: "weather_csv",
    defaultSort: { field: "check", direction: "asc" },
    density: "dense",
    layout: "full",
    columns: [
      { field: "check", label: "Check", type: "text" },
      { field: "result", label: "Observed result", type: "text" },
      { field: "implication", label: "Implication", type: "text" }
    ]
  },
  {
    id: "critical_risk_table",
    title: "Critical defect and scientific-validity register",
    subtitle: "Defects are ordered by audit identifier, not by apparent model accuracy",
    dataset: "critical_risks",
    sourceId: "repo_source",
    defaultSort: { field: "id", direction: "asc" },
    density: "dense",
    layout: "full",
    columns: [
      { field: "id", label: "ID", type: "text" },
      { field: "priority", label: "Priority", type: "text" },
      { field: "defect", label: "Defect", type: "text" },
      { field: "evidence", label: "Repository evidence", type: "text" },
      { field: "impact", label: "Scientific or product impact", type: "text" }
    ]
  },
  {
    id: "schema_table",
    title: "Proposed canonical data model",
    subtitle: "SQLite is sufficient for MVP metadata; raw payloads, images, and analytic extracts can remain in files or object storage",
    dataset: "schema_register",
    sourceId: "repo_source",
    defaultSort: { field: "entity", direction: "asc" },
    density: "dense",
    layout: "full",
    columns: [
      { field: "entity", label: "Entity", type: "text" },
      { field: "grain_key", label: "Grain and key", type: "text" },
      { field: "required_fields", label: "Required fields", type: "text" },
      { field: "critical_rule", label: "Critical rule", type: "text" }
    ]
  },
  {
    id: "metrics_table",
    title: "Required subsystem metrics and split discipline",
    subtitle: "All reported probabilities require out-of-time evaluation and a disjoint calibration set",
    dataset: "metric_plan",
    sourceId: "repo_source",
    defaultSort: { field: "subsystem", direction: "asc" },
    density: "dense",
    layout: "full",
    columns: [
      { field: "subsystem", label: "Subsystem", type: "text" },
      { field: "metrics", label: "Required metrics", type: "text" },
      { field: "slices", label: "Required slices", type: "text" },
      { field: "split_or_baseline", label: "Split or baseline rule", type: "text" }
    ]
  },
  {
    id: "roadmap_table",
    title: "Prioritized recommendation register",
    subtitle: "Every recommendation includes evidence, rationale, priority, difficulty, dependencies, and a measurable acceptance criterion",
    dataset: "roadmap",
    sourceId: "repo_source",
    defaultSort: { field: "id", direction: "asc" },
    density: "dense",
    layout: "full",
    columns: [
      { field: "id", label: "ID", type: "text" },
      { field: "phase", label: "Phase", type: "text" },
      { field: "recommendation", label: "Recommendation", type: "text" },
      { field: "evidence", label: "Evidence", type: "text" },
      { field: "why", label: "Why needed", type: "text" },
      { field: "priority", label: "Priority", type: "text" },
      { field: "difficulty", label: "Difficulty", type: "text" },
      { field: "dependencies", label: "Dependencies", type: "text" },
      { field: "acceptance", label: "Measurable acceptance criterion", type: "text" }
    ]
  }
];

const charts = [
  {
    id: "phase_chart",
    title: "Recommendation count by roadmap phase",
    subtitle: "23 registered recommendations; counts show sequencing, not effort-weighted duration",
    question: "Where is the implementation work concentrated across the roadmap?",
    rationale: "A compact categorical bar chart shows that foundation work precedes modeling and product expansion.",
    type: "bar",
    dataset: "phase_counts",
    sourceId: "roadmap_summary_sql",
    valueFormat: "number",
    layout: "full",
    encodings: {
      x: { field: "phase", type: "nominal", label: "Roadmap phase" },
      y: { field: "tasks", type: "quantitative", label: "Registered recommendations" },
      tooltip: [
        { field: "priority_mix", type: "text", label: "Priority mix" },
        { field: "scope", type: "text", label: "Scope" }
      ]
    }
  }
];

const blocks = [
  {
    id: "title",
    type: "markdown",
    body: md("# Snowmaking Analysis System: Repository Audit and Product Architecture")
  },
  {
    id: "executive_summary",
    type: "markdown",
    body: md(
      "## Executive summary",
      "",
      "**Verdict: the repository is not ready for CNN retraining and is not presently capable of producing a scientifically defensible snowmaking forecast.** The image dataset, CV labels, timestamp labels, model bundle, immutable split manifest, and evaluation artifacts are absent. That is consistent with the user's note that image download is still underway, but it prevents class-balance analysis, duplicate detection, pretrained-OCR benchmarking, metric reproduction, or leakage-safe split generation.",
      "",
      "The most consequential code finding is semantic: the five-label UI is useful, but training maps only `no_snowmaking` to zero and maps `snowmaking`, `snow_in_frame`, `obscured`, and `lens_covered` to one. The CNN is therefore an obscured/non-clear classifier, not an active-snowmaking detector. A separate architecture defect projects the four 1920×1080 ROIs onto a 7×7 feature map; every ROI is one cell and `area2` and `area22` map to the same cell, forcing identical outputs for those two heads.",
      "",
      "The smallest credible MVP is deliberately narrower than the full vision: one fixed Massanutten camera, a visibility/quality gate, a crop-based active-snowmaking detector, provenance-rich timestamps, reproducible historical weather joins, a physical-suitability baseline, and a separate calibrated behavior model trained only on information available at prediction time. Forecast versions and target-time outcomes must be immutable before any forecast-performance claim is made.",
      "",
      "This was a read-only application audit at commit `74ec01a21c3790a3a38ada8986514e3c9eda2468`. The workspace remote is `ashfordreyes/snowmaking-analysis-v2`, not the requested `ashfordreyes/snowmaking-analysis-system`; confirm whether these are intended to be the same repository. No CNN or OCR training, GUI, webcam request, or live weather request was run. Twenty-four Python files parsed successfully, but syntax is not behavioral validation."
    )
  },
  {
    id: "section_1",
    type: "markdown",
    body: md(
      "## 1. Current system summary",
      "",
      "The repository is a collection of Python prototype scripts rather than a deployable package. `snowmaking analysis/main.py` fetches or accepts one image, OCRs an embedded timestamp, fetches current WeatherSTEM/weather.com data, runs the CV verifier, and rewrites a JSON pipeline log. `cv_label_images.py`, `cv_train_model.py`, `cv_predict.py`, `cv_evaluate.py`, and `flagged_review.py` implement a fixed-camera ROI labeling/training/review loop. `weather_crossref.py` attempts historical image-weather matching. `snowmaking_trainer.py`, `snowmaking_labeler.py`, and `snowmaking_predictor.py` form a separate legacy weather/behavior prototype.",
      "",
      "The runtime is Massanutten-specific: current station, webcam, geocode, forecast API key, one image geometry, and one global ROI configuration are hardcoded in `weather_api.py:19-23,41-47`, `cv_predict.py:47-58`, and `snowmaking_predictor.py:39-51`. Result schemas have no resort, camera, station, forecast-run, or source IDs (`cv_predict.py:176-207`).",
      "",
      "Only `dataset/massanutten-historical-weather-data.csv` is present as data. It has SHA-256 `7273fb5713a611f89bb0d4df65af139a26807cfd116e9803ed148de138a674ab`. No images, videos, CV labels, timestamp labels, `.keras` models, model configs, evaluation reports, split manifests, or archived forecasts exist locally. The similarly named tracked `data (2).jsonZone.Identifier` is a Windows transfer sidecar, not weather data."
    )
  },
  { id: "weather_quality", type: "table", tableId: "weather_quality_table" },
  {
    id: "section_2",
    type: "markdown",
    body: md(
      "## 2. What currently works",
      "",
      "Useful prototype components should be retained selectively:",
      "",
      "- The labeling UI exposes the five intended semantic labels with understandable definitions (`cv_label_images.py:3-10,596-633`).",
      "- ROI drawing, cropping, and visualization use normalized `ROI.coords`, so reverse-drawn rectangles are handled correctly (`cv_label_images.py:125-153,931-952`; `cv_train_model.py:96-109`).",
      "- Partial image annotations are excluded and all ROIs for a given image stay together in the current split (`cv_train_model.py:365-370,382-395`). This is necessary, though not sufficient, because adjacent images still leak.",
      "- The trainer uses ImageNet transfer learning, early stopping, and learning-rate reduction (`cv_train_model.py:839-897,911-965`).",
      "- The evaluator already computes precision, recall, F1, MCC, ROC-AUC, PR-AUC, Brier score, confusion matrices, score distributions, and reliability diagrams (`cv_evaluate.py:96-141,189-299`). These functions are a useful base once the target and test design are repaired.",
      "- Human review is explicit and does not silently retrain or promote a model (`cv_predict.py:64-75`; `flagged_review.py:3-14`), which matches the intended governance boundary.",
      "- The weather export contains temperature, humidity, dew point, wind, gust, direction, pressure, and rain fields needed for a baseline. `weather_crossref.find_nearest_record` derives Stull wet-bulb separately from the provider's wet-bulb-globe-temperature field (`weather_crossref.py:180-198`).",
      "",
      "These are engineering assets, not evidence that the current system answers the product question."
    )
  },
  {
    id: "section_3",
    type: "markdown",
    body: md(
      "## 3. Critical defects or scientific-validity risks",
      "",
      "The current documented 95.8% mean accuracy and 0.983 ROC-AUC (`docs/SESSION_HANDOFF.md:24-35`) should be treated as a smoke-test anecdote, not a product metric. The model, exact data, labels, split, and evaluation artifacts are absent, and the random frame split makes adjacent-frame and near-duplicate leakage likely. The degree of inflation cannot be quantified until the images arrive.",
      "",
      "The risk register below separates confirmed code defects from data-dependent risks. Overfitting to camera position, lighting, season, and the timestamp overlay is a high-probability risk because there is one camera, a fixed view, dense frames, no grouped test, and no overlay/background ablation; it is not yet directly measurable."
    )
  },
  { id: "critical_risks", type: "table", tableId: "critical_risk_table" },
  {
    id: "section_4",
    type: "markdown",
    body: md(
      "## 4. Missing product capabilities",
      "",
      "The prototype lacks the contracts needed to become an intelligence product:",
      "",
      "- No stable resort, camera, camera-view, ROI, station, image, event, forecast-run, prediction, or outcome identifiers.",
      "- No capture-time resolver implementing ingestion timestamp → object path/filename → image metadata → OCR, and no record of candidate timestamps, confidence, timezone, DST fold, or conflicts.",
      "- No loader for the included CSV, station registry, unit contract, signed time-delta join, distance/elevation metadata, QC policy, or versioned image-weather join.",
      "- No physically grounded suitability subsystem distinct from observed resort behavior.",
      "- No as-issued forecast archive, issuance time, retrieval time, model cycle, raw payload hash, valid-time range, or lead-time key.",
      "- No target-time verifier joining actual observations and usable webcam evidence; obscured images currently cannot be represented as an unresolved outcome.",
      "- No calibrated probability artifact, disjoint calibration set, expected calibration error, log loss, lead-time reliability, or model promotion registry.",
      "- No automated tests, CI, service/scheduler configuration, database migration story, structured logs, health checks, data-quality alerts, or deployment packaging. `pyproject.toml:21-22` declares no modules, and `snowmaking analysis/test.py:6-31` is a hardcoded run-on-import diagnostic rather than a test.",
      "- Documentation and entry points have drifted: `quick_start.py` and `example_integration.py` reference missing or incompatible paths/classes, while `docs/howtouseit.md` describes four labels and unsupported commands."
    )
  },
  {
    id: "section_5",
    type: "markdown",
    body: md(
      "## 5. Recommended target architecture",
      "",
      "Use separate models because the causal questions and labels differ. A combined end-to-end multimodal model is not justified for the MVP; it would hide missing-data behavior, increase leakage risk, and make calibration and debugging harder.",
      "",
      "    Webcam/object source ──> image asset + timestamp candidates ──> resolved capture time",
      "                                │                                  │",
      "                                └──> visibility gate ──> active-snowmaking CV evidence",
      "                                                                   │",
      "    Raw observations ──> canonical weather observations ───────────┤",
      "    As-issued forecasts ──> immutable forecast runs ──> features ──┼──> outcome ledger",
      "                                                     │             │",
      "                                                     ├──> physical suitability",
      "                                                     └──> resort behavior probability",
      "                                                                    │",
      "    target time ──> actual weather + usable webcam evidence ────────┴──> evaluation/calibration/retraining",
      "",
      "**Image subsystem.** First decide whether the view is usable. On usable views, run a crop-based active-snowmaking detector. Treat `snowmaking=1`; treat `no_snowmaking` and `snow_in_frame` as behavior negatives when the view is adequate; treat `obscured` and `lens_covered` as unobservable/quality states, not behavior positives or negatives. A two-head visibility-plus-activity network is reasonable later, but two simple stages are easier to validate.",
      "",
      "**Physical-suitability subsystem.** Begin with transparent wet-bulb/equipment-envelope rules plus persistence and wind restrictions. Its output is a suitability or efficiency band, not a claim that the resort will operate. Resort-provided gun curves, terrain exposure, water and power limits are required before calling it operationally optimized.",
      "",
      "**Behavior subsystem.** Start with regularized logistic regression and a small gradient-boosted tree comparison. Use only variables known at forecast issuance: forecast wet bulb, temperature–humidity interaction, wind/gust/direction, duration below thresholds, recent observed weather, recent verified behavior, hour/day/season, elevation difference, station distance, provider, missingness, and lead time. Keep a separate realized-weather diagnostic model; never present its performance as forecast performance.",
      "",
      "**MVP boundary.** One Massanutten resort, one fixed camera, one primary station plus one independent forecast/observation source, local filesystem/object storage for images and raw payloads, SQLite for metadata and version ledgers, and Parquet for analytical snapshots. Design identifiers for multiple sites now, but defer multi-resort learning and an operations dashboard until one-camera evidence is reliable."
    )
  },
  {
    id: "section_6",
    type: "markdown",
    body: md(
      "## 6. Proposed data model and schemas",
      "",
      "All time used for computation should be timezone-aware UTC. Preserve local time, IANA timezone, UTC offset, and DST fold for auditability. Store raw provider payloads and normalized records append-only; derived tables must retain parser, schema, and join-policy versions. Stable IDs should be content- or source-derived where possible, never basenames alone.",
      "",
      "The table below is the minimum schema set. It is intentionally relational and provider-neutral rather than an elaborate feature store."
    )
  },
  { id: "schema", type: "table", tableId: "schema_table" },
  {
    id: "section_7",
    type: "markdown",
    body: md(
      "## 7. Model and evaluation strategy",
      "",
      "**Split before modeling.** Resolve timestamps, cluster exact and perceptual duplicates, assign camera/view and event IDs, then create frozen chronological grouped train/validation/calibration/test manifests. Images from the same source video, snowmaking episode, duplicate cluster, or nearby time window must never cross partitions. A practical starting event window is 6–12 hours, refined using temporal gaps and reviewer-defined episodes. Hold out the newest season for the final test when enough seasons exist; until the next years arrive, a defensible season generalization result is impossible.",
      "",
      "**CV baseline.** Compare a simple ROI-crop MobileNet/EfficientNet transfer-learning model with an interpretable image baseline. Remove horizontal flips unless ROI geometry and label association are transformed together; use the backbone's documented preprocessing; mask timestamp overlays or report a masked/unmasked ablation. Report frame-level metrics secondarily and event-level bootstrap intervals primarily. Include day/night, ground snow, natural snowfall, fog/cloud, grooming, lens obstruction, and suitable-weather/no-operation negatives.",
      "",
      "**OCR decision.** Zero-shot OCR is a fallback experiment, not a training goal. Once images arrive, draw a representative manually verified sample across camera, overlay format, day/night, glare, fog/snow, compression, season, and resolution. Evaluate Tesseract and PaddleOCR before any fine-tuning. Fine-tune only if the fallback is still materially useful and fails an agreed gate. The current random split and all-label evaluation in `timestamp_finetune.prepare_dataset` and `timestamp_finetune.evaluate` (`timestamp_finetune.py:160-166,417-472`) are not acceptable.",
      "",
      "**Forecast model.** Compare climatology by resort/month/hour, persistence, a wet-bulb suitability rule, logistic regression, and gradient boosting. Fit calibration only on a disjoint chronological calibration set; choose Platt/temperature scaling for smaller samples and compare isotonic only when sample volume supports it. Operating thresholds must be selected on validation data from a declared business cost or alert-capacity rule, not on the locked test set."
    )
  },
  { id: "metrics", type: "table", tableId: "metrics_table" },
  {
    id: "section_8",
    type: "markdown",
    body: md(
      "## 8. Forecast-versioning and feedback-loop design",
      "",
      "Every provider fetch creates an immutable `forecast_run`; never overwrite the last forecast. Save provider and source model, issue/model-cycle time, retrieval time, location, raw payload URI and SHA-256, parser/schema version, and every valid interval. Each normalized value stores canonical units, member/quantile where relevant, and lead hours computed from issue time to valid time. Each behavior or suitability prediction references exact forecast-run, feature-set, model, calibration, and camera/resort versions.",
      "",
      "At the target time, create an outcome record through an idempotent verifier:",
      "",
      "1. Ingest actual observations with source observation time, retrieval time, station/QC provenance, and no future data beyond the evaluation cutoff.",
      "2. Resolve contemporaneous webcam images and visibility. An obscured or missing image is an unresolved behavior outcome, never `no_snowmaking`.",
      "3. Link actual weather and webcam evidence to the immutable prediction and forecast versions.",
      "4. Compute errors by lead-time bucket and data-availability status; preserve late corrections as new versions rather than destructive edits.",
      "5. Add reviewed outcomes to a candidate dataset snapshot. Retraining, evaluation, calibration, and model promotion remain deliberate human steps.",
      "",
      "The critical leakage boundary is information time. Realized target-time weather may be used to study the historical relationship between conditions and behavior, but the operational forecast model must be evaluated using only the as-issued forecast and observations available at prediction generation. A query should be able to reconstruct exactly what the system knew at any historical issuance."
    )
  },
  {
    id: "section_9",
    type: "markdown",
    body: md(
      "## 9. Reservoir-monitoring feasibility",
      "",
      "Reservoir monitoring should be a separate later-research track, not part of the first MVP. [PlanetScope](https://docs.planet.com/data/imagery/planetscope/) offers roughly 3 m multispectral imagery and frequent revisit, which may support green/NIR [NDWI](https://doi.org/10.1080/01431169608948714) surface-water masks for a sufficiently large, unobstructed pond. Standard PlanetScope bands do not include SWIR, so canonical MNDWI is generally unavailable. [Sentinel-2](https://www.esa.int/Applications/Observing_the_Earth/Copernicus/Sentinel-2/Facts_and_figures) supplies 10 m visible/NIR and 20 m SWIR with nominal five-day revisit; it supports NDWI/MNDWI but may be too coarse for a small resort reservoir. [Landsat 8](https://www.usgs.gov/landsat-missions/landsat-8) is generally too coarse and slow for this use.",
      "",
      "Nominal revisit is not usable revisit. Cloud, haze, terrain shadow, tree canopy, snow, ice, wind-roughened water, mixed shoreline pixels, changing sun angle, and georegistration error can dominate a small reservoir. Reviews of [surface-water remote sensing](https://agupubs.onlinelibrary.wiley.com/doi/10.1029/2018RG000598) also document confusion among water, snow/ice, shadow, and built surfaces.",
      "",
      "Satellite imagery can estimate visible surface area; it cannot establish usable volume by itself. Volume requires a calibrated stage–area–volume relation, terrain/bathymetry, or gauge-linked empirical model, as illustrated by [USGS stage-area-volume work](https://pubs.usgs.gov/sim/3289/pdf/sim3289.pdf). It also cannot reveal pump condition, intake elevation, reserved water, permitted withdrawal, or operating policy without resort data.",
      "",
      "Prefer, in order: resort SCADA/level-sensor or staff gauge access; a public gauge where hydraulically relevant; a fixed calibrated shore camera; resort reports; and a precipitation/inflow/evaporation/withdrawal water-balance model. A satellite pilot is justified only with a known reservoir polygon and ground truth. Acceptance should require at least 30 usable scenes across seasons, measured usable-scene rate, shoreline IoU of at least 0.90 or surface-area MAPE of at most 10% against ground truth, and an explicit stop rule. Do not publish volume unless a gauge/bathymetry-backed stage–area–volume model meets an agreed error threshold."
    )
  },
  {
    id: "section_10",
    type: "markdown",
    body: md(
      "## 10. Deployment, monitoring, and retraining requirements",
      "",
      "**Research prototype.** Use one tested CLI, a root-anchored configuration module, SQLite metadata, local/object-file raw storage, Parquet analytical snapshots, structured JSON logs, and a lightweight scheduler. Quarantine the stale `quick_start.py`, `example_integration.py`, and contradictory runbook sections until they either pass smoke tests or are explicitly marked legacy. Add deterministic configuration and secrets via environment variables; never retain the forecast API key in source.",
      "",
      "**Operational product.** Require idempotent ingestion, retry/backoff, atomic writes, schema migrations, provider rate-limit handling, raw-data retention, UTC clock checks, health/readiness endpoints, role-based review/promotion, audit logs, backups, and documented recovery. Containerization or a managed job runner is warranted only after the CLI/data contracts stabilize; Kubernetes is unnecessary for the MVP.",
      "",
      "**Monitoring.** Track image freshness/readability/hash duplication, camera view alignment, timestamp-source mix and conflicts, OCR acceptance/failure, weather freshness and missingness, station distance/elevation, join delta and match rate, forecast-run completeness, outcome coverage, label distribution, prediction drift, calibration by lead time, and latency/error rates. Alert separately on upstream absence, data-quality quarantine, model/OOD abstention, and service failure.",
      "",
      "**Retraining and promotion.** Retraining is batch and human-triggered. Each candidate must record git SHA, environment/dependency lock, seeds, image/label/split hashes, feature schema, hyperparameters, metrics, calibration artifact, intended camera/view, and decision thresholds. Promotion requires locked-test and regression gates; rollback keeps the prior model immutable. Time-based retraining can be quarterly or seasonal initially, but drift/data-volume gates should determine whether a new candidate is worth evaluating."
    )
  },
  {
    id: "section_11",
    type: "markdown",
    body: md(
      "## 11. Prioritized implementation roadmap",
      "",
      "**Phase 0 — Data and scientific-validity repairs:** R01–R08. Stop before training until paths, labels, timestamps, weather provenance, duplicates, and split generation pass preflight.",
      "",
      "**Phase 1 — Reliable snowmaking-detection model:** R09–R11. Deliver one-camera visible-active-snowmaking evidence with an explicit visibility abstention and locked-event evaluation.",
      "",
      "**Phase 2 — Historical weather alignment and baseline prediction:** R12–R14. Establish relationships using realized observations, but label those results retrospective and not forecast performance.",
      "",
      "**Phase 3 — Live observations, forecast ingestion, and forecast versioning:** R15–R16. Archive complete as-issued runs before fitting or claiming forecast skill.",
      "",
      "**Phase 4 — Outcome verification, calibration, and retraining:** R17–R19. Close the loop, measure by lead time, and retain deliberate model promotion.",
      "",
      "**Phase 5 — Multi-resort generalization and operational dashboard:** R20–R21. Expand only after fixed-camera reliability and data contracts are demonstrated.",
      "",
      "**Research track — Reservoir monitoring and external constraints:** R22–R23. Resort-provided water, equipment, staffing, terrain, power, and operating-priority data are required for operational optimization."
    )
  },
  { id: "phase_chart_block", type: "chart", chartId: "phase_chart" },
  { id: "roadmap", type: "table", tableId: "roadmap_table" },
  {
    id: "section_12",
    type: "markdown",
    body: md(
      "## 12. Open questions and decisions requiring user input",
      "",
      "1. Is `ashfordreyes/snowmaking-analysis-v2` the intended repository, or is `ashfordreyes/snowmaking-analysis-system` a separate codebase that must also be audited?",
      "2. What are the exact camera ID, webcam provider, capture method, image naming convention, resolution history, overlay formats, and known camera moves?",
      "3. What station/provider produced the included CSV, what are every field's units, coordinates, elevations, timezone and DST semantics, QC conventions, and data-use rights?",
      "4. For labeling, does `snowmaking` require an active visible plume, an operating gun, either, or a resort-level event inferred from any ROI? How should uncertain plumes and mixed ROIs be adjudicated?",
      "5. What prediction target is useful: any snowmaking in the next hour, per-ROI activity, an operating window, or a resort-level shift? What false-positive/false-negative tradeoff is acceptable?",
      "6. Which forecast providers and budgets are acceptable? NWS and METAR can form the inexpensive independent baseline; private/resort-adjacent providers require credentials, terms, and station metadata.",
      "7. Can the resort provide equipment envelopes, gun inventory, trail priorities, reservoir stage/SCADA, withdrawal limits, staffing/maintenance, energy constraints, or historical operating logs? These are optional for a research MVP but required for credible operational optimization.",
      "",
      "### CNN retraining readiness",
      "",
      "**Not ready. Blocking checklist:**",
      "",
      "- [ ] Downloaded images are present, readable, hashed, and mapped to a camera/view.",
      "- [ ] One canonical five-label export exists and every record resolves one-to-one to an image hash and exact current ROI set.",
      "- [ ] Reviewer outputs enter the same manifest instead of writing an unresolved synthetic filename.",
      "- [ ] Active-snowmaking and visibility/obscuration targets are separated and versioned.",
      "- [ ] `area2`/`area22` mask collision, one-cell ROI resolution, invalid flips, and backbone preprocessing are repaired and tested.",
      "- [ ] Capture timestamps follow trusted ingestion → filename/path → metadata → OCR; timezone and conflicts are explicit.",
      "- [ ] Pretrained OCR is benchmarked on a representative grouped sample; fine-tuning remains conditional.",
      "- [ ] The included CSV is loaded with confirmed station, units, timezone, checksum, QC, and resampling policy.",
      "- [ ] Image-weather joins are reproducible with signed time delta, station distance/elevation, missingness, and provenance.",
      "- [ ] Exact/near duplicates and nearby/event groups are identified; chronological grouped train/validation/calibration/test manifests are frozen.",
      "- [ ] Class and independent-event balance—including nighttime, ground snow, natural snowfall, fog/cloud, grooming, lens faults, and suitable-weather/no-operation negatives—is documented.",
      "- [ ] Train/evaluate/serve preprocessing parity, model provenance, and locked-test evaluation are automated.",
      "",
      "### First five concrete implementation tasks—pending approval",
      "",
      "1. Build a read-only preflight command that inventories dataset paths, hashes, schemas, missing artifacts, orphan labels, and duplicate assets (R01).",
      "2. Define the canonical IDs/schemas and repair the root path plus review-ingestion contract without changing label semantics yet (R02–R03).",
      "3. Implement the provenance-aware timestamp-candidate resolver and prepare a representative zero-shot OCR benchmark—not OCR training (R04–R05).",
      "4. Implement and validate the historical CSV loader/QC report, confirm provider timezone/units/station metadata, and produce reproducible signed-delta joins (R06–R07).",
      "5. Generate exact/perceptual duplicate clusters, time/event groups, and dry-run leakage-safe split manifests; only then decide whether CNN retraining can start (R07–R08).",
      "",
      "No implementation should begin until you approve the work package and resolve the repository identity plus available station/camera metadata."
    )
  }
];

const weatherQuality = [
  { order: 1, check: "Artifact and checksum", result: "598,478 rows × 19 columns; SHA-256 7273fb5713a611f89bb0d4df65af139a26807cfd116e9803ed148de138a674ab", implication: "Useful source file, but it is gitignored and needs a tracked manifest/checksum." },
  { order: 2, check: "Coverage", result: "2023-10-26 14:53:32 through 2024-10-31 14:52:40; 364 dates across a 372-day span", implication: "Not a complete October-to-October calendar interval." },
  { order: 3, check: "Timestamp integrity", result: "Zero parse failures and zero duplicate timestamps; timestamps are naive", implication: "Syntactically clean, but UTC alignment is impossible until timezone/DST semantics are confirmed." },
  { order: 4, check: "DST behavior", result: "Spring 02:00 hour absent; fall-back 01:00 hour has 141 records", implication: "Consistent with local US/Eastern time; the repeated fall hour is ambiguous without offset/fold provenance." },
  { order: 5, check: "Outages", result: "152 gaps >5 minutes; 37 >10 minutes; 8 >1 hour; largest 775,302 seconds", implication: "Eight complete dates, 2024-10-22 through 2024-10-29, are missing and joins must report explicit outage reasons." },
  { order: 6, check: "Cadence", result: "512,743 distinct minute bins; 427,845 bins with one row, 84,101 with two, 797 with three to five", implication: "Raw rows are not equally weighted independent examples; resample before modeling." },
  { order: 7, check: "Mountaintop nulls", result: "58,524 null mountaintop temperature and humidity values each, 9.779%; 100% missing in Oct–Nov 2023", implication: "Missingness is structural and must be retained as QC/provenance, not median-filled globally." },
  { order: 8, check: "Likely sentinel", result: "244 rows have both mountaintop temperature and humidity equal to zero", implication: "Treat as a sensor-quality failure candidate pending provider confirmation." },
  { order: 9, check: "Repeated measurements", result: "15,996 rows repeat a prior sensor vector; 12,812 are consecutive repeats", implication: "Likely unchanged telemetry rather than duplicate keys, but another reason to resample and group temporally." },
  { order: 10, check: "Missing provenance", result: "Headers omit units, station identity, coordinates, elevation, sensor height, timezone, provider observation semantics, and QC flags", implication: "Those fields are P0 dependencies for trustworthy wet-bulb features and image joins." },
  { order: 11, check: "Serialization", result: "CR-only record terminators", implication: "Standards-compliant CSV parsers work; line-oriented tooling may report the file as one physical line." },
  { order: 12, check: "Field semantics", result: "Includes Wet Bulb Globe Temperature plus dry bulb/RH needed to derive psychrometric wet bulb", implication: "WBGT must never be substituted for ordinary wet-bulb temperature." }
];
const criticalRisks = [
  { id: "C01", priority: "P0", defect: "Training target is not active snowmaking", evidence: "ROIDataLoader.prepare_data, snowmaking analysis/cv_train_model.py:372-392", impact: "Only no_snowmaking is negative; existing snow, active plumes, fog/obscuration, and lens faults all become one positive class." },
  { id: "C02", priority: "P0", defect: "Two ROI outputs are mathematically identical", evidence: "roi_config.json:2-34; ROIMaskLayer and ROISnowmakingModel, cv_train_model.py:116-179,817-887", impact: "All four ROIs collapse to one 7×7 cell each; area2 and area22 use the same cell, and shared weights force identical predictions." },
  { id: "C03", priority: "P0", defect: "Horizontal augmentation corrupts ROI labels", evidence: "ROIDataLoader._augment_image, cv_train_model.py:466-483", impact: "Pixels move left/right while fixed ROI masks and per-ROI labels do not; the dormant four-channel path can also flip channels independently." },
  { id: "C04", priority: "P0", defect: "Label/config path contracts disagree", evidence: "cv_label_images.py:114-119,465-468,750-790; cv_train_model.py:62-66,1082-1107; flagged_review.py:29-37", impact: "The labeler writes under the script directory while trainer/reviewer default to repository root; the GUI can silently use placeholder ROIs." },
  { id: "C05", priority: "P0", defect: "Random frame split leaks time and events", evidence: "ROIDataLoader.prepare_data, cv_train_model.py:412-421; extract_timelapse_frames.py:51-80", impact: "Adjacent or nearly identical frames can land in train and test; no camera, event, timestamp, or duplicate groups exist." },
  { id: "C06", priority: "P0", defect: "Reviewed examples are not trainable", evidence: "flagged_filename_key/save_and_advance, flagged_review.py:145-157,424-443; cv_train_model.py:359-364", impact: "Labels use a synthetic flagged filename while the real image is moved to a nested image.jpg path the trainer never resolves." },
  { id: "C07", priority: "P0", defect: "Stale or unknown labels are silently corrupted", evidence: "ROIDataLoader.prepare_data, cv_train_model.py:365-392", impact: "Dictionary length substitutes for exact ROI-key equality, missing expected ROIs default to clear, and any unknown label string becomes positive." },
  { id: "C08", priority: "P0", defect: "Confidence is an uncalibrated sigmoid", evidence: "CVPredictor.predict_from_image, cv_predict.py:380-413; thresholds at cv_predict.py:68-75", impact: "max(p,1-p) is displayed as confidence and reused for inferred cause labels despite no fitted calibrator or cause classifier." },
  { id: "C09", priority: "P0", defect: "Included weather data cannot be ingested", evidence: "WEATHER_FILE/load_weather_index, weather_crossref.py:37-41,95-133", impact: "Code expects a missing array-of-arrays JSON file while the actual artifact is a named-column CSV." },
  { id: "C10", priority: "P0", defect: "Historical images can use current weather", evidence: "read_capture_timestamp/gather_weather/run_once, main.py:73-108,142-169", impact: "A supplied historical image is OCR-timestamped but interpreted with live current conditions and the current forecast." },
  { id: "C11", priority: "P0", defect: "Timezone information is discarded", evidence: "WeatherAPIClient.find_nearest_hourly, weather_api.py:264-297", impact: "Offsets are stripped before comparison, so equal instants can appear hours apart; the CSV fall-back hour is also ambiguous." },
  { id: "C12", priority: "P0", defect: "Forecast versions are not retained", evidence: "gather_weather/log_pipeline_run, main.py:92-126; weather_api.py:123-166", impact: "Only one nearest hourly value is logged in a mutable JSON list; issue time, model cycle, full horizon, lead time, raw hash, and provenance are absent." },
  { id: "C13", priority: "P0", defect: "Reported metrics are not reproducible or decision-valid", evidence: "docs/SESSION_HANDOFF.md:24-35; cv_evaluate.py:18-20,434-498", impact: "Artifacts are absent, default evaluation includes training data, random split is leakage-prone, and best thresholds are selected on the evaluation set." },
  { id: "C14", priority: "P0", defect: "Timestamp pipeline violates source precedence", evidence: "read_capture_timestamp, main.py:73-89; read_timestamp, timestamp_reader.py:211-278; build_rename_plan, file_renamer.py:176-233", impact: "OCR is attempted first/treated as authority; candidate source, confidence, timezone, and conflicts are discarded. The configured timestamp ROI includes negative y." },
  { id: "C15", priority: "P0", defect: "Legacy weather model conflates suitability and behavior", evidence: "SnowmakingLabeler.mark_enough_snow, snowmaking_labeler.py:500-509; SnowmakingPredictor fallback, snowmaking_predictor.py:633-678", impact: "A suitable-weather flag can set did_snow, while arbitrary scores and raw RF probabilities are shown as behavior probabilities." },
  { id: "C16", priority: "P1", defect: "One-camera/site shortcuts and overlay overfit are untested", evidence: "cv_predict.py:47-58; roi_config.json:2-34; CHANGELOG.md:34-35; cv_train_model.py:443-449,839-863", impact: "Fixed composition, vegetation, lighting, season, and overlay can dominate; no leave-camera/season test or overlay ablation exists." },
  { id: "C17", priority: "P1", defect: "Prototype is not packageable or testable", evidence: "pyproject.toml:21-22; snowmaking analysis/test.py:6-31; quick_start.py:43-166; example_integration.py:10-35", impact: "No installable module, CI, real tests, service configuration, or reliable single runbook; multiple documented commands/classes do not exist." }
];
const schemaRegister = [
  { order: 1, entity: "resort", grain_key: "One resort; resort_id", required_fields: "name, IANA timezone, latitude/longitude, base/top elevation, active interval", critical_rule: "No hardcoded Massanutten logic outside seed configuration." },
  { order: 2, entity: "camera", grain_key: "One physical camera; camera_id", required_fields: "resort_id, provider/external ID, coordinates, elevation, timezone, active interval", critical_rule: "A camera move or material framing change creates a new camera_view version." },
  { order: 3, entity: "camera_view / roi_config", grain_key: "One geometry version; camera_view_id + roi_id", required_fields: "reference dimensions, raw and normalized coords, valid_from/to, config hash", critical_rule: "Validate bounds, exact ROI keys, overlap/collision, and effective feature resolution." },
  { order: 4, entity: "image_asset", grain_key: "One unique byte asset; image_id", required_fields: "camera/view, URI, original path/name, SHA-256, perceptual hash, ingestion UTC, dimensions, MIME", critical_rule: "Basename is metadata, never identity; preserve duplicate-cluster ID." },
  { order: 5, entity: "timestamp_candidate", grain_key: "One candidate source per image; candidate_id", required_fields: "source enum, raw value, parsed local/UTC, timezone/fold, uncertainty, parser/model version, validation status", critical_rule: "Sources: trusted ingestion, object path, filename, metadata, OCR; retain rejected alternatives." },
  { order: 6, entity: "timestamp_resolution", grain_key: "One current decision per image plus version history", required_fields: "chosen candidate, capture UTC/local, policy version, conflict seconds, status, resolver/reviewer", critical_rule: "OCR never silently overrides a stronger trusted source; unresolved conflicts are quarantined." },
  { order: 7, entity: "image_label", grain_key: "Image × ROI × annotation; label_id", required_fields: "five-label enum, annotator, review state, schema version, created UTC, event_id", critical_rule: "Exact image and ROI foreign keys; obscured/lens states are not behavior negatives." },
  { order: 8, entity: "event_group", grain_key: "Independent camera episode; event_id", required_fields: "camera/view, start/end UTC, source video/session, duplicate clusters, derivation version", critical_rule: "No event or near-time window crosses a dataset partition." },
  { order: 9, entity: "weather_station", grain_key: "Provider station identity; station_id", required_fields: "provider/external ID, coordinates, elevation, timezone, sensor metadata, units, validity", critical_rule: "Location/elevation and source validity are versioned, not inferred from a filename." },
  { order: 10, entity: "weather_observation", grain_key: "Station × observed time × source record", required_fields: "observed/retrieved UTC, canonical values/units, QC, raw record ID/hash, parser version", critical_rule: "Preserve raw rows; missing and sentinel values remain explicit." },
  { order: 11, entity: "image_weather_join", grain_key: "Image × join-policy version", required_fields: "observation/station, signed delta seconds, distance, elevation delta, match status/reason", critical_rule: "Idempotent nearest/prior-window policy; report unmatched cases rather than dropping them." },
  { order: 12, entity: "forecast_run", grain_key: "One immutable provider issuance/fetch; forecast_run_id", required_fields: "provider/model/location, issued/retrieved UTC, raw URI/hash, parser/schema version", critical_rule: "Never overwrite; enforce idempotency on provider/location/issue/hash." },
  { order: 13, entity: "forecast_value", grain_key: "Run × valid interval × variable/member/quantile", required_fields: "valid start/end UTC, lead hours, canonical value/unit, quality", critical_rule: "Missing is null with reason, never silently zero or default humidity." },
  { order: 14, entity: "cv_prediction", grain_key: "Image × ROI × model version", required_fields: "p_active_raw/calibrated, visibility state/probability, decision/abstention, generated UTC", critical_rule: "Probability semantics name the trained event and conditioning population exactly." },
  { order: 15, entity: "suitability_prediction", grain_key: "Resort/terrain unit × target interval × version", required_fields: "input forecast runs, wet-bulb/persistence/wind features, suitability band/probability, rule/model version", critical_rule: "Distinct from behavior; equipment-envelope assumptions and uncertainty are explicit." },
  { order: 16, entity: "behavior_prediction", grain_key: "Resort/camera target × generation time × model", required_fields: "target interval, forecast-run IDs, feature/model/calibration versions, calibrated probability, threshold", critical_rule: "Uses only information available at generated_at; every revision is retained." },
  { order: 17, entity: "outcome", grain_key: "Prediction target × outcome version", required_fields: "actual weather refs, webcam evidence/visibility, verified behavior, reviewer/status, evaluated UTC", critical_rule: "Missing/obscured evidence is unresolved, not a negative; late corrections append versions." },
  { order: 18, entity: "model_version / split_manifest", grain_key: "Immutable candidate and partition versions", required_fields: "git/env/seeds, data/label hashes, group assignments, feature schema, metrics, calibrator, thresholds, promotion state", critical_rule: "Training writes a candidate; only a deliberate promotion changes the active alias." }
];
const metricPlan = [
  { order: 1, subsystem: "Active-snowmaking image classifier", metrics: "Precision, recall, F1, PR-AUC; ROC-AUC secondary; confusion matrix; event-bootstrap confidence intervals; coverage/abstention", slices: "Resort, camera/view, ROI, season, day/night, ground snow, natural snowfall, fog/cloud, grooming, lens state", split_or_baseline: "Chronological event-grouped and duplicate-clustered; compare simple crop classifier and always-negative/event-prior baselines." },
  { order: 2, subsystem: "Visibility/quality gate", metrics: "Per-state precision/recall/F1; usable-view false-accept rate; abstention coverage and selective risk", slices: "Obscured versus lens-covered, light level, weather, camera/view", split_or_baseline: "Same frozen event partitions as activity model; no behavior scoring on rejected views." },
  { order: 3, subsystem: "Timestamp resolution and OCR fallback", metrics: "Source coverage, exact timestamp/minute/second accuracy, within ±1/±5 minute rate, parse failure, false-success rate, absolute-error distribution, conflict rate", slices: "Source, camera, overlay format, resolution, day/night, glare, snow/fog, season", split_or_baseline: "Camera/day/event grouped; compare trusted filename/metadata resolver with zero-shot Tesseract and PaddleOCR before fine-tuning." },
  { order: 4, subsystem: "Timestamp-weather joins", metrics: "Resolved-image rate, match rate, unmatched reasons, signed delta p50/p95/max, station distance/elevation delta, missingness/QC, provenance completeness", slices: "Camera, station/provider, season, timezone/DST interval, outage status", split_or_baseline: "Versioned deterministic policy; target ≥99% match among resolved images inside confirmed coverage/non-outage windows." },
  { order: 5, subsystem: "Physical suitability", metrics: "Rule agreement with validated wet-bulb/equipment envelope; classification or ranking metrics only when ground truth exists; sensitivity to sensor/forecast error", slices: "Lead time, wet-bulb band, wind/gust, persistence, terrain/equipment class", split_or_baseline: "Transparent wet-bulb+persistence rule is baseline; do not use resort behavior as physical-optimality ground truth." },
  { order: 6, subsystem: "Resort behavior forecast", metrics: "Brier score, log loss, expected calibration error, reliability plot, PR-AUC, precision/recall/F1 at declared operating thresholds", slices: "Lead-time buckets 0–6, 6–12, 12–24, 24–48, 48–72 hours and 3–7 days; resort/camera/season; suitable versus marginal weather", split_or_baseline: "Chronological train/validation/calibration/test; compare climatology, persistence, wet-bulb rule, and regularized logistic regression." },
  { order: 7, subsystem: "Forecast evolution", metrics: "Brier/log loss/ECE and reliability by lead time; probability revision magnitude/direction; forecast-vs-actual weather error", slices: "Provider/model cycle, lead bucket, target hour/season, station/location", split_or_baseline: "Only immutable as-issued runs known before target time; realized-weather model is an oracle diagnostic, never the operational benchmark." },
  { order: 8, subsystem: "Generalization", metrics: "All core classification/calibration metrics plus degradation from in-domain baseline", slices: "Leave-one-camera-out, leave-one-resort-out, leave-one-season-out", split_or_baseline: "Run only when each held-out unit has enough independent positive and negative events; report unsupported slices rather than pooling them away." },
  { order: 9, subsystem: "Data/product operations", metrics: "Freshness, completeness, schema/QC failure, image duplicate rate, timestamp-source mix, join coverage, outcome coverage, model/OOD drift, latency/error rate", slices: "Provider, station, camera/view, pipeline version", split_or_baseline: "Service-level thresholds are set from measured pilot behavior; data absence and model abstention are distinct incidents." }
];
const phaseCounts = [
  { phase: "Phase 0", tasks: 8, priority_mix: "8 P0", scope: "Data, timestamp, weather, label, and leakage repairs" },
  { phase: "Phase 1", tasks: 3, priority_mix: "2 P0; 1 P0/P1", scope: "Reliable fixed-camera snowmaking evidence" },
  { phase: "Phase 2", tasks: 3, priority_mix: "3 P1", scope: "Historical alignment, suitability, and behavior baselines" },
  { phase: "Phase 3", tasks: 2, priority_mix: "2 P1", scope: "Live source adapters and immutable forecast archive" },
  { phase: "Phase 4", tasks: 3, priority_mix: "3 P1", scope: "Outcomes, calibration, lineage, and promotion" },
  { phase: "Phase 5", tasks: 2, priority_mix: "2 P2", scope: "Multi-resort generalization and dashboard" },
  { phase: "Research", tasks: 2, priority_mix: "2 later research", scope: "Reservoir and resort operational constraints" }
];
const roadmap = [
  { order: 1, id: "R01", phase: "Phase 0", recommendation: "Create one read-only data/path preflight and tracked manifest.", evidence: "Missing defaults and zero image/label/model artifacts; weather_crossref.py:37-41; cv_label_images.py:114-119; .gitignore:80-86.", why: "Training currently skips missing files or reads different locations, so input integrity is unknown.", priority: "P0", difficulty: "Small–medium", dependencies: "Completed image download; known intended dataset roots.", acceptance: "One command reports resolved absolute paths, counts, checksums, schemas, unreadable/orphan assets, exact duplicates, and every label-to-image mapping; trainable references resolve one-to-one." },
  { order: 2, id: "R02", phase: "Phase 0", recommendation: "Adopt canonical multi-site IDs, schemas, and one root-anchored configuration/path module.", evidence: "cv_label_images.py:114-119,465-468 versus cv_train_model.py:62-66,1082-1107 and flagged_review.py:29-37; no resort/camera/station IDs in cv_predict.py:176-207.", why: "Current components disagree about file locations and cannot distinguish cameras, resorts, stations, or view versions.", priority: "P0", difficulty: "Medium", dependencies: "Confirm repository identity and initial Massanutten camera/station metadata.", acceptance: "Labeler, trainer, evaluator, predictor, reviewer, timestamp resolver, and joiner resolve the same configured resources; schema migrations and ID uniqueness tests pass." },
  { order: 3, id: "R03", phase: "Phase 0", recommendation: "Strictly validate label records and repair reviewed-item ingestion.", evidence: "cv_train_model.py:359-392; flagged_review.py:145-157,424-443.", why: "Stale ROI keys and unknown labels can be silently converted, while reviewed images are moved to paths training never consumes.", priority: "P0", difficulty: "Small–medium", dependencies: "R01–R02 canonical manifest and five-label schema version.", acceptance: "Unknown labels, stale/missing ROI keys, dimensions, duplicate keys, and missing files are quarantined with reasons; one reviewed item produces exactly one resolvable dataset record." },
  { order: 4, id: "R04", phase: "Phase 0", recommendation: "Implement a provenance-aware timestamp candidate resolver.", evidence: "main.py:73-89; timestamp_reader.py:167-181,211-278; file_renamer.py:176-233; timestamp_roi_config.json:4-7.", why: "OCR is currently primary/authoritative, timestamps are naive, and conflicts/uncertainty are discarded.", priority: "P0", difficulty: "Medium", dependencies: "Camera timezone, object naming/ingestion contract, metadata policy.", acceptance: "Deterministic trusted-ingestion → path/filename → image metadata → OCR precedence; UTC and original local/fold retained; conflicts beyond tolerance quarantine; no OCR silently overrides a stronger source." },
  { order: 5, id: "R05", phase: "Phase 0", recommendation: "Benchmark pretrained OCR on a representative grouped sample; make fine-tuning conditional.", evidence: "No images/timestamp labels; timestamp_finetune.py:160-166,214-225,417-472.", why: "Zero-shot sufficiency is unknown, while current fine-tuning appears random-split, evaluates training images, and configures no pretrained checkpoint.", priority: "P0 validation; fine-tuning P2 if needed", difficulty: "Medium", dependencies: "R04 and manually verified sample spanning overlay/light/weather/camera variants.", acceptance: "Publish source coverage, exact-minute/second accuracy, false-success/failure and error distribution by slice; proposed acceptance gate ≥99% exact minute and zero accepted values outside trusted capture interval, or retain unresolved status." },
  { order: 6, id: "R06", phase: "Phase 0", recommendation: "Build an idempotent historical CSV loader, QC profile, unit contract, and resampler.", evidence: "weather_crossref.load_weather_index expects missing JSON at weather_crossref.py:37-41,95-133; included CSV profile shows outages, variable cadence, nulls, sentinels, and DST ambiguity.", why: "The included 598,478 rows cannot enter the current join and cannot be treated as independent uniformly spaced observations.", priority: "P0", difficulty: "Medium", dependencies: "Provider/station/coordinate/elevation/timezone/unit/QC confirmation.", acceptance: "Loader reproduces row count/checksum with zero silent loss; flags 58,524 mountaintop null pairs, 244 paired zeros, eight-day outage, cadence and DST ambiguity; raw rows retained and canonical minute/5-minute extract is reproducible." },
  { order: 7, id: "R07", phase: "Phase 0", recommendation: "Replace filename-only matching with versioned timezone-safe image-weather joins and event-group inputs.", evidence: "weather_crossref.py:140-220; filename parser supports one minute-format JPG and joins naive nearest rows without signed direction/station provenance.", why: "Wrong timezone, station, direction, duplicate basenames, and outage matches would invalidate learned relationships.", priority: "P0", difficulty: "Medium", dependencies: "R02, R04, R06; station registry and resolved images.", acceptance: "Every accepted match records source/station, signed delta, distance/elevation, QC and policy; unmatched reasons explicit; ≥99% match for resolved in-coverage/non-outage images; p50/p95 delta reported." },
  { order: 8, id: "R08", phase: "Phase 0", recommendation: "Create immutable exact/perceptual-duplicate clusters and chronological event-grouped split manifests.", evidence: "Random train_test_split at cv_train_model.py:412-421; dense frame naming at extract_timelapse_frames.py:51-80; basename-only labels at cv_label_images.py:853-856.", why: "Adjacent and nearly identical frames create optimistic validation and test results.", priority: "P0", difficulty: "Medium", dependencies: "Images, R01/R02/R04, agreed near-time event window.", acceptance: "Zero content/perceptual cluster, source video, event, or configured near-time neighbor crosses train/validation/calibration/test; same seed+manifest input reproduces identical assignments." },
  { order: 9, id: "R09", phase: "Phase 1", recommendation: "Separate visibility/quality from visible active-snowmaking targets while preserving the five-label UI.", evidence: "Five definitions at cv_label_images.py:3-10,596-633; collapse at cv_train_model.py:372-392.", why: "The present positive class conflates active behavior with ground snow, atmosphere, and lens failure.", priority: "P0", difficulty: "Medium", dependencies: "R03 label audit and adjudication policy.", acceptance: "Versioned mapping tests enforce snowmaking positive; no_snowmaking and visible snow_in_frame negative; obscured/lens_covered abstain or train quality head; behavior and visibility metrics are separate." },
  { order: 10, id: "R10", phase: "Phase 1", recommendation: "Replace final-map masks with crop-first classification or validated higher-resolution ROI Align; repair augmentation/preprocessing.", evidence: "roi_config.json:2-34; cv_train_model.py:116-179,443-483,817-887.", why: "Four ROIs are one feature cell, area2/area22 collide, flips misalign labels, and MobileNet preprocessing is inconsistent with its pretrained contract.", priority: "P0", difficulty: "Medium", dependencies: "Validated camera-view and ROI configuration; R09 target.", acceptance: "No ROI mask collisions; synthetic perturbation affects only intended crop; area2/area22 outputs can differ; augmentation alignment tests and golden train/eval/serve preprocessing parity pass." },
  { order: 11, id: "R11", phase: "Phase 1", recommendation: "Build representative independent-event labels and a locked CV evaluation/calibration package.", evidence: "No labels/models/eval artifacts; cv_evaluate.py:18-20,434-498; image_deleter.py:4-7,37-80 can discard nighttime data.", why: "Balance, negative quality, ambiguity, night performance, and prior metrics cannot be verified.", priority: "P0/P1", difficulty: "Large (data collection)", dependencies: "Images, R08–R10, reviewer protocol; preferably adjudication/double-label subset.", acceptance: "Each evaluated slice has declared minimum independent positive/negative events; locked test reports precision/recall/F1/PR-AUC and event CIs; calibration set is disjoint; no threshold/model choice touches test labels." },
  { order: 12, id: "R12", phase: "Phase 2", recommendation: "Create canonical weather features with explicit provenance and missingness.", evidence: "Current join omits wind/gust/direction and station metadata at weather_crossref.py:140-198; legacy trainer globally imputes before split at snowmaking_trainer.py:222-230.", why: "Wet bulb, temp–RH interaction, wind exposure, persistence, recent weather, elevation, distance, and missingness drive snowmaking and forecast error.", priority: "P1", difficulty: "Medium", dependencies: "R06–R07; validated units; terrain orientation if directional exposure is used.", acceptance: "Feature snapshot is reproducible from raw hashes and cutoff time; wet-bulb implementation is unit-tested against reference cases; no post-cutoff fields or full-data imputation; missingness/provenance columns retained." },
  { order: 13, id: "R13", phase: "Phase 2", recommendation: "Implement a separate transparent physical-suitability baseline.", evidence: "snowmaking_labeler.mark_enough_snow conflates enough_snow with did_snow at snowmaking_labeler.py:500-509; no equipment/terrain model exists.", why: "Weather permissibility and resort choice are different targets; the CNN cannot establish optimal physical conditions.", priority: "P1", difficulty: "Medium", dependencies: "R12; published/generic envelope initially; resort gun curves and exposure data for operational use.", acceptance: "Output is labeled suitability/efficiency, documents wet-bulb, wind and persistence assumptions, passes reference scenarios, and is never presented as behavior probability or safe operating advice." },
  { order: 14, id: "R14", phase: "Phase 2", recommendation: "Fit retrospective behavior baselines using verified webcam outcomes and realized observations.", evidence: "snowmaking_trainer.py:251-296 uses random rows/CV; snowmaking_predictor.py:633-678 exposes raw/arbitrary probabilities.", why: "A chronological baseline is needed to learn association before expensive forecasting infrastructure, while keeping realized-weather results clearly non-operational.", priority: "P1", difficulty: "Medium", dependencies: "R09–R13; sufficient verified events across time.", acceptance: "Climatology, persistence, suitability rule, logistic and gradient-boost baselines evaluated chronologically with Brier/log loss/PR-AUC; results labeled realized-weather/oracle, not forecast skill." },
  { order: 15, id: "R15", phase: "Phase 3", recommendation: "Archive complete immutable live observation and forecast runs.", evidence: "weather_api.py:104-166,201-297; main.py:92-126 stores one nearest forecast in mutable JSON and substitutes missing values.", why: "Forecast evolution, lead-time skill, reproducibility, and leakage controls require what was known at each issuance.", priority: "P1", difficulty: "Medium", dependencies: "Provider access/terms; R02 station/location schema; persistent storage.", acceptance: "Every poll saves raw hash/payload, provider/model, issue/retrieval/valid UTC, lead, location, units, parser version, and complete horizon; predictions reference exact run IDs; historical knowledge-state query is reproducible." },
  { order: 16, id: "R16", phase: "Phase 3", recommendation: "Add provider adapters for NWS, METAR/airport, resort-adjacent, and optional private sources.", evidence: "Hardcoded WeatherSTEM current station/webcam and weather.com geocode/API key at weather_api.py:19-23,41-47; no station registry.", why: "Independent sources improve coverage and permit source-error measurement without baking one provider into modeling.", priority: "P1", difficulty: "Medium", dependencies: "R15, provider credentials/terms, station selection and distance/elevation policy.", acceptance: "WeatherSTEM/current source plus at least one independent NWS or METAR source normalize to the same schema; source-specific missingness and forecast-vs-actual error are reportable." },
  { order: 17, id: "R17", phase: "Phase 4", recommendation: "Implement idempotent target-time outcome verification.", evidence: "No outcome entity/archive; main.py:111-126 logs inference once; flagged loop does not resolve trainable paths.", why: "The product must compare each forecast to actual weather and usable webcam evidence and retain unresolved cases.", priority: "P1", difficulty: "Medium", dependencies: "R09, R15–R16, camera capture scheduler, review queue.", acceptance: "Every eligible prediction reaches verified-positive, verified-negative, or explicit unresolved status; links actual observations and image evidence; late corrections append versions; outcome coverage and latency reported." },
  { order: 18, id: "R18", phase: "Phase 4", recommendation: "Calibrate behavior probabilities and evaluate forecast evolution by lead time.", evidence: "cv_predict.py:399-410 and snowmaking_predictor.py:633-678 expose raw scores; no forecast archive or calibrator exists.", why: "Softmax/sigmoid/RF outputs and rule scores are not calibrated probabilities, especially under lead-time and seasonal shift.", priority: "P1", difficulty: "Medium", dependencies: "R11, R15–R17; sufficient chronological calibration/test outcomes.", acceptance: "Locked test publishes Brier, log loss, ECE, reliability, PR-AUC and operating-threshold precision/recall by lead bucket; fitted calibrator/version stored; raw and calibrated values distinguished." },
  { order: 19, id: "R19", phase: "Phase 4", recommendation: "Add experiment lineage, candidate registry, deliberate promotion, monitoring, tests, and a maintainable deployment skeleton.", evidence: "cv_train_model.py:1017-1034 lacks dataset/split/git/seed/calibration provenance and writes default active filenames; no CI/tests/service config; pyproject.toml:21-22.", why: "Reproducibility, rollback, drift detection, and safe operation require immutable artifacts and automated contracts.", priority: "P1", difficulty: "Medium", dependencies: "R01–R18 interfaces stable.", acceptance: "Prediction resolves model/calibrator/config/data/split versions; training never overwrites active artifact; CI covers path/schema/ROI/split/review/preprocessing/join/metric contracts; structured health/data/model alerts and rollback drill pass." },
  { order: 20, id: "R20", phase: "Phase 5", recommendation: "Externalize resort/camera/view/station configuration and test multi-site generalization.", evidence: "weather_api.py:19-23,41-47; cv_predict.py:47-58; one roi_config.json; no site identifiers.", why: "Camera-position shortcuts and resort policy differences prevent a single fixed-camera model from being assumed portable.", priority: "P2", difficulty: "Large", dependencies: "At least two resorts/cameras/seasons with sufficient independent events; R19 registry.", acceptance: "Leave-one-camera-out, leave-one-resort-out and leave-one-season-out metrics published with uncertainty; camera-move/OOD detection works; unsupported sites abstain rather than inherit Massanutten confidence." },
  { order: 21, id: "R21", phase: "Phase 5", recommendation: "Build an operational dashboard only after shadow-mode evidence is adequate.", evidence: "No dashboard/service/SLOs; current scripts print and rewrite JSON; behavior probabilities uncalibrated.", why: "A UI before provenance, outcomes, and calibration would make weak outputs look operationally authoritative.", priority: "P2", difficulty: "Medium", dependencies: "R15–R20; user roles and decision workflow.", acceptance: "Dashboard distinguishes suitability from behavior, shows forecast version/evolution, calibration and data freshness, actual outcomes, uncertainty/abstention and provenance; no safety recommendation language; pilot users can trace any value to source/version." },
  { order: 22, id: "R22", phase: "Research track", recommendation: "Pilot reservoir surface-area monitoring only with ground truth and a stop rule.", evidence: "No implementation beyond motivation in README.md:9-15; PlanetScope has green/NIR but no SWIR; free sensors trade resolution/revisit.", why: "Cloud, snow/ice, canopy, shadow, shoreline mixing and cost may make remote sensing unreliable or uneconomic for a small pond.", priority: "Later research", difficulty: "Medium", dependencies: "Reservoir polygon/dimensions, imagery rights, ≥30 seasonal scenes, gauge or manually verified shoreline reference.", acceptance: "Measure usable-scene rate; ≥0.90 shoreline IoU or ≤10% area MAPE against ground truth; document seasonal failure modes and stop if threshold/cost is unacceptable." },
  { order: 23, id: "R23", phase: "Research track", recommendation: "Treat reservoir volume and operational constraints as resort-data integrations, not satellite inference.", evidence: "No stage/area/volume, bathymetry, intake, equipment, staffing, power, terrain, or withdrawal data in repository; README.md:9-15 only states intent.", why: "Surface area does not determine usable volume or operational choice; safe optimization needs physical and business constraints.", priority: "Later research", difficulty: "Large", dependencies: "Resort gauge/SCADA or staff readings, bathymetry/terrain/stage–area–volume curve, withdrawal/pump/intake data, equipment curves and operating records.", acceptance: "No volume claim without validated stage–area–volume relation; each operational constraint has provenance/freshness; backtest error and decision boundaries meet resort-approved thresholds before any operational recommendation." }
];

const escapeCell = (value) => String(value ?? "").replaceAll("|", "\\|").replaceAll("\n", " ");
const markdownTable = (rows, columns) => [
  `| ${columns.map((column) => column.label).join(" | ")} |`,
  `| ${columns.map(() => "---").join(" | ")} |`,
  ...rows.map((row) => `| ${columns.map((column) => escapeCell(row[column.field])).join(" | ")} |`)
].join("\n");

blocks.find((block) => block.id === "section_1").body += md(
  "",
  "### Included weather dataset quality profile",
  "",
  markdownTable(weatherQuality, [
    { field: "check", label: "Check" },
    { field: "result", label: "Observed result" },
    { field: "implication", label: "Implication" }
  ])
);
blocks.find((block) => block.id === "section_3").body += md(
  "",
  "### Confirmed defects and risks",
  "",
  markdownTable(criticalRisks, [
    { field: "id", label: "ID" },
    { field: "priority", label: "Priority" },
    { field: "defect", label: "Defect" },
    { field: "evidence", label: "Repository evidence" },
    { field: "impact", label: "Scientific or product impact" }
  ])
);
blocks.find((block) => block.id === "section_6").body += md(
  "",
  "### Canonical entity register",
  "",
  markdownTable(schemaRegister, [
    { field: "entity", label: "Entity" },
    { field: "grain_key", label: "Grain and key" },
    { field: "required_fields", label: "Required fields" },
    { field: "critical_rule", label: "Critical rule" }
  ])
);
blocks.find((block) => block.id === "section_7").body += md(
  "",
  "### Required metrics and evaluation discipline",
  "",
  markdownTable(metricPlan, [
    { field: "subsystem", label: "Subsystem" },
    { field: "metrics", label: "Required metrics" },
    { field: "slices", label: "Required slices" },
    { field: "split_or_baseline", label: "Split or baseline rule" }
  ])
);
blocks.find((block) => block.id === "section_11").body += md(
  "",
  "### Full recommendation register",
  "",
  markdownTable(roadmap, [
    { field: "id", label: "ID" },
    { field: "phase", label: "Phase" },
    { field: "recommendation", label: "Recommendation" },
    { field: "evidence", label: "Evidence" },
    { field: "why", label: "Why needed" },
    { field: "priority", label: "Priority" },
    { field: "difficulty", label: "Difficulty" },
    { field: "dependencies", label: "Dependencies" },
    { field: "acceptance", label: "Measurable acceptance criterion" }
  ])
);

const reportBlocks = blocks.filter((block) => block.type !== "table");

const artifact = {
  surface: "report",
  manifest: {
    version: 1,
    surface: "report",
    title: "Snowmaking Analysis System: Repository Audit and Product Architecture",
    description: "Read-only technical audit and phased path from the current CNN prototype to a defensible snowmaking-intelligence MVP.",
    generatedAt,
    charts,
    sources,
    blocks: reportBlocks
  },
  snapshot: {
    version: 1,
    generatedAt,
    status: "ready",
    datasets: {
      weather_quality: weatherQuality,
      critical_risks: criticalRisks,
      schema_register: schemaRegister,
      metric_plan: metricPlan,
      phase_counts: phaseCounts,
      roadmap
    }
  },
  sources
};

writeFileSync(new URL("./artifact.json", import.meta.url), JSON.stringify(artifact, null, 2));
