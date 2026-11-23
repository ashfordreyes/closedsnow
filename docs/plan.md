# Plan: hyperlocal weather model (forecast/)

Status as of 2026-11-23. Source: the stage list in your first prompt (docs/conversations/prompts.md) plus the decisions recorded in ADR-0004, 0005 and 0008.

**Goal:** forecast 2 m temperature at KCHO (Charlottesville-Albemarle Airport) for 1-6 h leads and beat both persistence and raw HRRR on held-out data. Python, free data only, laptop CPU, time-based splits only, no leakage.

## Your next step

**Choose the HRRR download approach and tell the agent to start stage 2.** It is the only thing blocking progress. The recommended choice is the small test of the HRRR-Zarr archive (a few MB, one chunk, one variable) so the real size is measured before anything big is downloaded.

Pick one:

- **(a) Zarr size test first (recommended).** Use Zarr for the history if 3 years fits under about 5 GB. Otherwise fall back to (b). This replaces herbie for the historical pull only.
- **(b) herbie, shrunk.** 2 m temperature only, 4 inits per day, every 2nd or 3rd whole day, 1-month pilot to measure real bytes.
- **(c) Open-Meteo, fallback only.** Sends the site coordinates to a third party, so it needs your explicit OK. Its historical archive does not give true lead-time-specific forecasts.

## Decisions already made

| Item | Decision | Where |
|---|---|---|
| Site | KCHO (IEM id `CHO`), lat/lon and elevation read from IEM metadata in stage 2 | ADR-0008 |
| Variable and leads | 2 m temperature, 1-6 h | stage 1 plan |
| Observations | IEM METAR/ASOS | stage 1 plan |
| Layout | `forecast/` (and later `vision/`, `api/`, `web/`, `contracts/`), each with its own dependency manifest | ADR-0005 |
| Weather code location | `forecast/`, created when stage 2 starts | ADR-0004 |

## Still proposed (change any of these when you give the go)

- Date range 2023-01-01 to 2025-12-31. Train 2023-01 to 2024-06, validation 2024-07 to 2024-12, test all of 2025, 6 h purge gaps between splits.
- Issue time is the HRRR init time T. Features use observations at or before T only. Target is the observation at T+h.
- The model predicts the residual (observed minus HRRR T2m), not raw temperature.
- HRRR fields: TMP2m, DPT2m, UGRD/VGRD10m, GUST, PRES, TCDC, DSWRF, HPBL, HGT, with the nearest cell plus 5x5 neighbourhood stats. Terrain height minus station elevation is an explicit feature (Blue Ridge nearby).
- IEM fields: tmpf, dwpf, sknt, drct, mslp, vsby, skyc1, snapped to the hour.
- Keep NaNs for LightGBM. No extra sites and no neural nets until the baseline works and you approve.

## Stages

Each stage ends with a stop for your review. Any download over about 5 GB needs your approval first.

| # | Stage | What gets built | Done when |
|---|---|---|---|
| 1 | Plan | This plan, repo layout, data sources | You approve the proposed items above (in progress) |
| 2 | Data ingestion | Scripts that download and cache HRRR fields near KCHO and the IEM observations, with quality checks and missing-data handling | A cached pilot dataset exists, real byte sizes are reported, QC report reviewed |
| 3 | Dataset builder | One row per issue time and lead time: HRRR features, lagged observations, time-of-day and season features, target. Every feature documented | Tests pass, especially time alignment and no future data in features |
| 4 | Baselines | Persistence and raw HRRR | MAE and RMSE per lead time on validation and test |
| 5 | Model | LightGBM, light tuning, same metrics, plus extreme-event slices and feature importance | Beats both baselines on validation, then checked once on test |
| 6 | Evaluation report | Plots and a short markdown summary of where it helps and where it fails | You review the report |
| 7 | Inference script | Fetches the latest HRRR run and recent observations (herbie is fine here), outputs a forecast JSON, logs it for later scoring | A forecast is written and logged; the JSON format is pinned in `contracts/` |

## Steps for stage 2 once you say go

1. Create `forecast/` with its own `pyproject.toml`, config holding station `CHO`, and a `tests/` folder.
2. Read KCHO lat/lon and elevation from IEM station metadata and save them in the config.
3. Run the size test for your chosen download approach and report the measured bytes. Stop if the 3-year estimate exceeds about 5 GB.
4. Download a 1-month pilot of HRRR and IEM data into a gitignored cache.
5. Add data-quality checks (gaps, duplicate times, unit and range checks, HRRR terrain versus station elevation) and a short QC report.
6. Record the download choice in an ADR, add changelog lines, and stop for your review.

## Not blocking, for later

- Whether to do the CV feasibility test (natural-snowfall detection from camera images). Needs an image archive and the camera-to-station distance.
- Frontend choice, decided around stage 7. If you consider Open WebUI, read its license first.
- Reconcile `snowmaking-analysis-v2/` with the root rules (its own AGENTS.md, CLAUDE.md, prompt logs and CI) and decide where it lives (ADR-0009).
- Draft PR ashfordreyes/closedsnow#1 is waiting for your review.
