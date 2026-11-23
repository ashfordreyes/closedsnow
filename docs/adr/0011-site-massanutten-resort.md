# ADR-0011: Forecast site is Massanutten Resort, target is snowmaking wet-bulb
- Date: 2026-11-23
- Status: accepted
- Context: ADR-0008 chose KCHO. The user then pointed out that `snowmaking-analysis-v2` was built for Massanutten Resort, that they know the local area well, and that the on-site station data in `datasets/data.json` (about one year, 1-minute cadence, base and "Mountaintop" sensors) is the ground truth available. Snowmaking depends on wet-bulb temperature.
- Decision: Single site, Massanutten Resort, using the on-site station as ground truth. Primary target is wet-bulb temperature (computed from temperature, humidity and pressure), secondary target is 2 m temperature. Nearby ASOS stations are context only. `docs/plan.md` was rewritten accordingly; site facts there are marked [verify] until the user confirms them.
- Alternatives: Keep KCHO (a valley airport across the Blue Ridge, a weak proxy for the resort and no snowmaking relevance). Use KCHO plus the station (more than one site, against the no-extra-sites rule).
- Consequences: Only one winter of station data exists, so splits are short and the 2026-27 season serves as a forward test. Station lat/lon, sensor elevations and timestamp timezone are unknown and block stage 2. The HRRR history window shrinks from three years to match the station data.
