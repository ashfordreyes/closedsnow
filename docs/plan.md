# Plan: hyperlocal snowmaking-weather model for Massanutten Resort (forecast/)

Status as of 2026-11-26 (site facts for the station updated). Supersedes the KCHO plan (ADR-0011 supersedes ADR-0008). Items marked **[verify]** come from general knowledge, not from the repo or data. Correct them before anything is built on them.

**Goal:** forecast the conditions that decide snowmaking at Massanutten, at the resort's own weather station, 1-6 h ahead (and later up to 24-48 h), and beat both persistence and raw HRRR on held-out data. Python, free data only, laptop CPU, time-based splits only, no leakage.

Why wet-bulb: snowmaking depends on wet-bulb temperature, not dry-bulb. Guns generally need wet-bulb at or below about 28 F, and the efficient range is lower. **[verify the resort's operating thresholds]** The model's headline target is therefore wet-bulb, with 2 m temperature as a secondary target. **Update 2026-11-26 (ADR-0014): the user chose plain temperature accuracy, so wet-bulb is no longer a model target.**

## Your next step

**Answer the remaining open questions (4 and 5 below, and the HRRR download choice).** Station coordinates, sensor elevations and the timestamp timezone are now known (see the table). Stage 2 can start once the rest is answered.

## Site facts (check against what you know)

| Item | Assumed value | Source |
|---|---|---|
| Resort | Massanutten Resort, McGaheysville, Rockingham County, VA, on Massanutten Mountain in the Shenandoah Valley | general knowledge **[verify]** |
| Approx. location | about 38.4 N, 78.75 W | general knowledge, rough only **[verify]** |
| Elevations | base roughly 1,600 ft, summit roughly 2,900 ft, vertical about 1,100 ft | general knowledge **[verify]** |
| Terrain setting | Ridge-and-valley. Blue Ridge and Shenandoah National Park to the east, Allegheny front to the west. Cold-air pooling in the valley, ridge-top inversions on clear calm nights, upslope and downslope wind effects | general knowledge **[verify]** |
| On-site station | WeatherSTEM station "Massanutten Resort" (Davis hardware), page `https://rockingham.weatherstem.com/massanutten`, live feed `https://streamprocessor.weatherstem.com/?dids=001D0A718C3C`. History is saved as `datasets/202324.json`, `202425.json`, `202526.json`: three seasons, each 2023/24/25-11-01 to the next 11-01 (589,973, 597,490 and 773,157 rows), about 1-minute cadence in 2025-26. The old plan's single-winter assumption no longer holds. Gap counts below were measured on 202526 only: 15 gaps over 1 h (longest about 2 days, 2026-02-09 to 02-11) | measured in this repo; live feed fetched 2026-11-26 |
| Station sensors | Thermometer, Hygrometer, Dewpoint, Barometer, Anemometer, Wind Vane, 10 Minute Wind Gust, Rain Gauge, Rain Rate, Solar Radiation, UV, Wet Bulb Globe Temperature (a heat-stress index, not true wet-bulb), Heat Index, Wind Chill, plus a second "Mountaintop Temperature" and "Mountaintop Humidity" | column names in `data.json` |
| Station location and elevation | Base station (device `001D0A718C3C`): 38.39829 N, 78.761521 W, 618 m (2,028 ft) per WeatherSTEM; USGS terrain 2,032 ft. Mountaintop Temp/Hum sensor (device `001D0A719797`, channel 4): 38.3927067 N, 78.7690956 W, about 862 m (2,829 ft) from USGS terrain at those coordinates (WeatherSTEM gives no elevation; mounting height not included). Peak is about 0.9 km from the base and about 244 m higher. The peak sensor measures only temperature and humidity (no pressure, wind or rain) and was 12.7 days stale on 2026-11-26 | station page config, USGS EPQS 2026-11-26 |
| Timestamp timezone | Looks like fixed UTC-5 (EST, no daylight saving). In 202526 the solar-energy-weighted time of day is about 12.2 h from March to October and 11.6-11.75 h from December to February. A DST-observing local clock would put the summer value near 13.2 h. Inferred from solar data, not documented; confirm in stage 2 against sunrise times | measured in `datasets/202526.json` |
| Nearby IEM stations for context | Distances are from the rough resort coordinates above. Elevations are valley-floor, far below the resort. KSHD Staunton/Shenandoah Valley (12.8 mi, 366 m, archive since 1972); VBW Bridgewater (11.8 mi, 349 m, since 2016); 8W2 New Market (17.1 mi, 290 m, since 2014); LUA Luray (22.3 mi, 275 m, since 2011); W13 Waynesboro (25.3 mi, 431 m, since 2014). KCHO is deliberately not used. Read from the IEM VA_ASOS network metadata on 2026-11-23 | measured from IEM metadata, **[verify]** coordinates |
| Historical weather file | `vision/` (was `snowmaking-analysis-v2`) references a historical weather CSV (`<data root>/weather/massanutten-historical-weather-data.csv`), but it is not in the tree. Its station, units, elevation and timezone are undocumented | `vision/README.md`, `vision/docs/migration.md` |

## Open questions for you

1. ~~Which sensor is base and which is summit~~ Answered: "Thermometer" and "Hygrometer" are the base station; "Mountaintop Temperature" and "Mountaintop Humidity" are the peak sensor. Elevations in the table.
2. ~~Station lat/lon~~ Answered, in the table.
3. ~~Timezone~~ Inferred as fixed UTC-5, to be confirmed in stage 2.
4. Does the old `massanutten-historical-weather-data.csv` exist anywhere? Less important now that `datasets/` holds three seasons.
5. ~~Which decision matters most~~ Answered: plain temperature accuracy (ADR-0014). No wet-bulb target and no threshold classifier for now.
6. Which download approach for HRRR history (below)?

## Decisions already made

| Item | Decision | Where |
|---|---|---|
| Site | Massanutten Resort (supersedes KCHO) | ADR-0011 |
| Layout | `forecast/` (and later `vision/`, `api/`, `web/`, `contracts/`), each with its own dependency manifest | ADR-0005 |
| Weather code location | `forecast/`, created when stage 2 starts | ADR-0004 |
| snowmaking-analysis-v2 | Absorbed into this repo, now `vision/` (ADR-0009 superseded by ADR-0038) | ADR-0038 |

## Still proposed (change any of these when you give the go)

**Targets and leads**
- Primary (ADR-0014): 2 m air temperature at the base station and at the peak sensor, as two targets. Wet-bulb is not a target. Humidity and pressure stay available as input features. Wet-bulb or a snowmaking-window classifier can be added later without changing the data pipeline.
- Leads 1-24 h (ADR-0016), at HRRR inits 00/06/12/18 UTC, so a forecast every 6 h. Both base and peak forecast separately.

**Data**
- Ground truth: `data.json`, resampled to hourly (mean or last value at the top of the hour, decided in stage 3 and documented). Keep the summit and base sensors as separate series, so the model can learn the vertical gradient.
- Background model: HRRR (3 km, hourly, free). Fields: TMP2m, DPT2m, RH2m, UGRD/VGRD10m, GUST, PRES, TCDC, DSWRF, HPBL, HGT, plus the nearest cell and 5x5 neighbourhood stats. HRRR terrain height minus each sensor's elevation is an explicit feature.
- Terrain: USGS 3DEP DEM, giving elevation, slope, aspect and valley-versus-ridge position at the station.
- Context stations: IEM/ASOS for KSHD and other nearby airports. Used as lagged features and a gap-filler.
- Optional later: tree canopy and land cover (NLCD).

**Splits (the main weakness)**
- **Decided (ADR-0016): train on 2023-24 and 2024-25, validate inside those with a later block, and hold out 2025-26 as the final test.** The text below was the one-winter plan and is superseded.
- Old note: **Needs revising now that there are three seasons (2023-24, 2024-25, 2025-26).** The text below was written for one winter. A likely replacement is train on 2023-24 and 2024-25, validate and test within or after those, keeping 2025-26 as the held-out final test, but this is not decided. HRRR history would then need to cover three cold seasons, which changes the size test.
- Original one-winter text: the cold-season window is 2025-11-01 to 2026-03-31, because snowmaking happens in about that window.
- Proposed chronological split inside that window: train 2025-11-01 to 2026-01-15, validation 2026-01-16 to 2026-02-14, test 2026-02-15 to 2026-03-31, with 6 h purge gaps. Headline metrics use the cold season only. The full year is reported separately.
- The 2026-27 season is a true forward test. Stage 7 logs forecasts from the first day, so they can be scored later.
- If more history exists (open question 4), or if we train on years of KSHD data first and fine-tune on the station, the split gets longer. Not assumed.

**Modelling**
- Issue time is the HRRR init time T. Features use observations at or before T only. Target is the observation at T+h.
- The model predicts the residual (observed minus HRRR), not the raw value.
- LightGBM, keep NaNs. No neural nets and no extra sites until the baseline works and you approve.
- Extreme-event slices: hours at or below freezing and below about 28 F, inversion nights (summit warmer than base), and wind events.

## HRRR download choice (still needed)

- **(a) Zarr size test first (recommended).** Test the HRRR-Zarr archive with one variable and one chunk (a few MB) to measure real size. Use it if the history fits under about 5 GB. Otherwise fall back to (b). The history covers 2025-11-01 to 2026-03-31 first, not three years.
- **(b) herbie, shrunk.** 2 m fields only, 4 inits per day, every 2nd or 3rd whole day, 1-month pilot to measure real bytes.
- **(c) Open-Meteo, fallback only.** Sends the site coordinates to a third party, so it needs your explicit OK. Its historical archive does not give true lead-time-specific forecasts.

The earlier plan assumed three years of HRRR. With one year of station data, a window matched to it is smaller and quicker to test.

## HRRR facts measured 2026-11-26

- `datasets/hrrr/<VAR>/<YYYYMMDD>.npz` holds TMP, DPT and GUST forecast windows (ADR-0015). Axis 0 of each (48,12,12) array is lead hours 1-48: index k is lead k+1 h (checked on 4 days against analysis tiles: mean error 0.3-0.6 K for k+1, 0.9-2.4 K for k). The base cell is window row 6, column 6; the peak cell is row 5, column 6. Units are Kelvin for TMP and DPT, m/s for GUST.
- Three inits are missing from the archive: 2026-01-14 18z, 2026-02-20 18z, 2026-02-21 06z (listed in `datasets/hrrr/missing.log`).

## Stages

Each stage ends with a stop for your review. Any download over about 5 GB needs your approval first.

| # | Stage | What gets built | Done when |
|---|---|---|---|
| 1 | Plan | This plan, repo layout, data sources | You correct the site facts and approve the proposed items |
| 2 | Data ingestion | Station loader for `data.json` (timezone, gaps, duplicate times, unit and range checks). Download and cache of HRRR fields near the station, IEM context stations, DEM features. QC report | A cached pilot dataset exists, real byte sizes are reported, QC report reviewed |
| 3 | Dataset builder | One row per issue time and lead time: HRRR features, lagged observations at base and summit, time-of-day and season features, target. Every feature documented | Tests pass, especially time alignment and no future data in features |
| 4 | Baselines | Persistence and raw HRRR | MAE and RMSE per lead time on validation and test, cold season |
| 5 | Model | LightGBM, light tuning, same metrics, plus extreme-event slices and feature importance | Beats both baselines on validation, then checked once on test |
| 6 | Evaluation report | Plots and a short markdown summary of where it helps and where it fails (for example inversion nights) | You review the report |
| 7 | Inference script | Fetches the latest HRRR run and recent observations, outputs a forecast JSON, logs it for later scoring against the 2026-27 season. JSON format pinned in `contracts/` | A forecast is written and logged |

## Steps for stage 2 once you say go

1. Create `forecast/` with its own `pyproject.toml`, a config holding station lat/lon and sensor elevations, and a `tests/` folder.
2. Load `data.json`, fix timezone, report gaps and bad values, resample to hourly, and keep temperature and humidity at base and peak.
3. Run the size test for your chosen HRRR approach and report measured bytes. Stop if the estimate exceeds about 5 GB.
4. Download a 1-month pilot of HRRR and IEM data into a gitignored cache.
5. Add data-quality checks (gaps, duplicates, units and ranges, HRRR terrain versus sensor elevation) and a short QC report.
6. Record the download choice in an ADR, add changelog lines, and stop for your review.

## Not blocking, for later

- Camera-based snowmaking detection (the original purpose of `vision/`, ADR-0038). It could later provide labels for "guns running", which would tie this model to real decisions. It needs the image archive and camera geometry.
- Frontend choice: decided, a custom React chat page in `web/` (ADR-0031, ADR-0032). Open WebUI was dropped.
- Done: `vision/` follows the root rules; its nested rules, logs and CI were removed (ADR-0036, ADR-0040).
- Draft PR ashfordreyes/closedsnow#1 is waiting for your review.
