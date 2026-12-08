# ADR-0044: Capture never skips night frames; daylight config removed
- Date: 2026-12-08
- Status: accepted
- Context: ADR-0043 made night collection a per-camera registry opt-out (`daylight_only: false`). The user wants every frame from every camera on the 10-20 minute jitter at any time of day, so a per-camera switch (and the `--ignore-daylight` flag) only leaves room for night frames to be silently dropped again.
- Decision: `capture.py` has no daylight check. Removed `_is_daylight`, `sun_elevation_deg`, the `skipped_night` status, the `--ignore-daylight` CLI flag, and the registry fields `capture.daylight_only` / `capture.min_sun_elevation_deg`. Registries that still carry those keys load fine (unknown keys are ignored). `requirements.txt` added at the repo root for the vision and forecast scripts.
- Alternatives: Keep the fields and flip the default to false (dead config, easy to re-enable by accident); keep the code path behind the CLI flag only (unused).
- Consequences: Night frames reach `raw/`; filtering them for training is a later stage (`night_filter.py` already exists for that). Reverting means a new ADR.
