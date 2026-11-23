# Plan: hyperlocal snowmaking-weather model for Massanutten Resort (forecast/)

Status as of 2026-11-23. Supersedes the KCHO plan (ADR-0011 supersedes ADR-0008). Items marked **[verify]** come from general knowledge, not from the repo or data. Correct them before anything is built on them.

**Goal:** forecast the conditions that decide snowmaking at Massanutten, at the resort's own weather station, 1-6 h ahead (and later up to 24-48 h), and beat both persistence and raw HRRR on held-out data. Python, free data only, laptop CPU, time-based splits only, no leakage.

Why wet-bulb: snowmaking depends on wet-bulb temperature, not dry-bulb. Guns generally need wet-bulb at or below about 28 F, and the efficient range is lower. **[verify the resort's operating thresholds]** The model's headline target is therefore wet-bulb, with 2 m temperature as a secondary target.

## Your next step

**Correct the Site facts table below, then answer the open questions.** Stage 2 cannot start without station coordinates and the elevation of each sensor.

## Site facts (check against what you know)

| Item | Assumed value | Source |
|---|---|---|
| Resort | Massanutten Resort, McGaheysville, Rockingham County, VA, on Massanutten Mountain in the Shenandoah Valley | general knowledge **[verify]** |
| Approx. location | about 38.4 N, 78.75 W | general knowledge, rough only **[verify]** |
| Elevations | base roughly 1,600 ft, summit roughly 2,900 ft, vertical about 1,100 ft | general knowledge **[verify]** |
| Terrain setting | Ridge-and-valley. Blue Ridge and Shenandoah National Park to the east, Allegheny front to the west. Cold-air pooling in the valley, ridge-top inversions on clear calm nights, upslope and downslope wind effects | general knowledge **[verify]** |
| On-site station | `datasets/data.json`: 773,157 rows, 2025-11-01 to 2026-11-01, about 1-minute cadence, 15 gaps over 1 h (longest about 2 days, 2026-02-09 to 02-11) | measured in this repo |
| Station sensors | Thermometer, Hygrometer, Dewpoint, Barometer, Anemometer, Wind Vane, 10 Minute Wind Gust, Rain Gauge, Rain Rate, Solar Radiation, UV, Wet Bulb Globe Temperature (a heat-stress index, not true wet-bulb), Heat Index, Wind Chill, plus a second "Mountaintop Temperature" and "Mountaintop Humidity" | column names in `data.json` |
| Station location and elevation | **Unknown.** Not in the file | open question |
| Nearby IEM stations for context | Distances are from the rough resort coordinates above. Elevations are valley-floor, far below the resort. KSHD Staunton/Shenandoah Valley (12.8 mi, 366 m, archive since 1972); VBW Bridgewater (11.8 mi, 349 m, since 2016); 8W2 New Market (17.1 mi, 290 m, since 2014); LUA Luray (22.3 mi, 275 m, since 2011); W13 Waynesboro (25.3 mi, 431 m, since 2014). KCHO is deliberately not used. Read from the IEM VA_ASOS network metadata on 2026-11-23 | measured from IEM metadata, **[verify]** coordinates |
| Historical weather file | `snowmaking-analysis-v2` references `dataset/massanutten-historical-weather-data.csv`, but it is not in the tree. Its station, units, elevation and timezone are undocumented | `snowmaking-analysis-v2/README.md`, `docs/migration.md` |

## Open questions for you

1. Is `data.json` from the base station, the summit station, or both? Which column is which? (Likely "Thermometer" is the base or the console and "Mountaintop Temperature" is the summit.) Give the elevation of each.
2. Station lat/lon.
3. Timezone of the `Timestamp` column (local time with DST, or UTC)? This decides whether the alignment to HRRR times is correct.
4. Does the old `massanutten-historical-weather-data.csv` exist anywhere? If it holds more than one winter, it changes the split plan.
5. Which snowmaking decision matters most: "can the guns run tonight, and for how many hours", or just temperature accuracy? The first suggests a wet-bulb threshold classifier as a second output.
6. Which download approach for HRRR history (below)?

## Decisions already made

| Item | Decision | Where |
|---|---|---|
| Site | Massanutten Resort (supersedes KCHO) | ADR-0011 |
| Layout | `forecast/` (and later `vision/`, `api/`, `web/`, `contracts/`), each with its own dependency manifest | ADR-0005 |
| Weather code location | `forecast/`, created when stage 2 starts | ADR-0004 |
| snowmaking-analysis-v2 | Absorbed into this repo | ADR-0009 |

## Still proposed (change any of these when you give the go)

**Targets and leads**
- Primary: wet-bulb temperature at the station, computed from temperature, humidity and pressure, not taken from the station's WBGT column. Secondary: 2 m temperature. Optional later: probability that wet-bulb stays below the snowmaking threshold.
- Leads 1-6 h first. Longer leads after the baseline works.

**Data**
- Ground truth: `data.json`, resampled to hourly (mean or last value at the top of the hour, decided in stage 3 and documented). Keep the summit and base sensors as separate series, so the model can learn the vertical gradient.
- Background model: HRRR (3 km, hourly, free). Fields: TMP2m, DPT2m, RH2m, UGRD/VGRD10m, GUST, PRES, TCDC, DSWRF, HPBL, HGT, plus the nearest cell and 5x5 neighbourhood stats. HRRR terrain height minus each sensor's elevation is an explicit feature.
- Terrain: USGS 3DEP DEM, giving elevation, slope, aspect and valley-versus-ridge position at the station.
- Context stations: IEM/ASOS for KSHD and other nearby airports. Used as lagged features and a gap-filler.
- Optional later: tree canopy and land cover (NLCD).

**Splits (the main weakness)**
- The station gives one winter only. The cold-season window is 2025-11-01 to 2026-03-31, because snowmaking happens in about that window.
- Proposed chronological split inside that window: train 2025-11-01 to 2026-01-15, validation 2026-01-16 to 2026-02-14, test 2026-02-15 to 2026-03-31, with 6 h purge gaps. Headline metrics use the cold season only. The full year is reported separately.
- The 2026-27 season is a true forward test. Stage 7 logs forecasts from the first day, so they can be scored later.
- If more history exists (open question 4), or if we train on years of KSHD data first and fine-tune on the station, the split gets longer. Not assumed.

**Modelling**
- Issue time is the HRRR init time T. Features use observations at or before T only. Target is the observation at T+h.
- The model predicts the residual (observed minus HRRR), not the raw value.
- LightGBM, keep NaNs. No neural nets and no extra sites until the baseline works and you approve.
- Extreme-event slices: hours with wet-bulb at or below the snowmaking threshold, inversion nights (summit warmer than base), and wind events.

## HRRR download choice (still needed)

- **(a) Zarr size test first (recommended).** Test the HRRR-Zarr archive with one variable and one chunk (a few MB) to measure real size. Use it if the history fits under about 5 GB. Otherwise fall back to (b). The history covers 2025-11-01 to 2026-03-31 first, not three years.
- **(b) herbie, shrunk.** 2 m fields only, 4 inits per day, every 2nd or 3rd whole day, 1-month pilot to measure real bytes.
- **(c) Open-Meteo, fallback only.** Sends the site coordinates to a third party, so it needs your explicit OK. Its historical archive does not give true lead-time-specific forecasts.

The earlier plan assumed three years of HRRR. With one year of station data, a window matched to it is smaller and quicker to test.

## Stages

Each stage ends with a stop for your review. Any download over about 5 GB needs your approval first.

| # | Stage | What gets built | Done when |
|---|---|---|---|
| 1 | Plan | This plan, repo layout, data sources | You correct the site facts and approve the proposed items |
| 2 | Data ingestion | Station loader for `data.json` (timezone, gaps, duplicate times, unit and range checks, wet-bulb calculation). Download and cache of HRRR fields near the station, IEM context stations, DEM features. QC report | A cached pilot dataset exists, real byte sizes are reported, QC report reviewed |
| 3 | Dataset builder | One row per issue time and lead time: HRRR features, lagged observations at base and summit, time-of-day and season features, target. Every feature documented | Tests pass, especially time alignment and no future data in features |
| 4 | Baselines | Persistence and raw HRRR | MAE and RMSE per lead time on validation and test, cold season |
| 5 | Model | LightGBM, light tuning, same metrics, plus extreme-event slices and feature importance | Beats both baselines on validation, then checked once on test |
| 6 | Evaluation report | Plots and a short markdown summary of where it helps and where it fails (for example inversion nights) | You review the report |
| 7 | Inference script | Fetches the latest HRRR run and recent observations, outputs a forecast JSON, logs it for later scoring against the 2026-27 season. JSON format pinned in `contracts/` | A forecast is written and logged |

## Steps for stage 2 once you say go

1. Create `forecast/` with its own `pyproject.toml`, a config holding station lat/lon and sensor elevations, and a `tests/` folder.
2. Load `data.json`, fix timezone, report gaps and bad values, resample to hourly, and compute wet-bulb.
3. Run the size test for your chosen HRRR approach and report measured bytes. Stop if the estimate exceeds about 5 GB.
4. Download a 1-month pilot of HRRR and IEM data into a gitignored cache.
5. Add data-quality checks (gaps, duplicates, units and ranges, HRRR terrain versus sensor elevation) and a short QC report.
6. Record the download choice in an ADR, add changelog lines, and stop for your review.

## Not blocking, for later

- Camera-based snowmaking detection (the original purpose of `snowmaking-analysis-v2/`). It could later provide labels for "guns running", which would tie this model to real decisions. It needs the image archive and camera geometry.
- Frontend choice, decided around stage 7. If you consider Open WebUI, read its license first.
- Reconcile `snowmaking-analysis-v2/` with the root rules (its own AGENTS.md, CLAUDE.md, prompt logs and CI) (ADR-0009).
- Draft PR ashfordreyes/closedsnow#1 is waiting for your review.
