# ADR-0008: Forecast site is KCHO (Charlottesville-Albemarle Airport)
- Date: 2026-11-23
- Status: superseded by ADR-0011
- Context: The stage 1 plan needed a site. The user chose Charlottesville airport, ICAO KCHO (IEM station id `CHO`). Target is 2 m temperature at 1-6 h leads; observations come from IEM METAR/ASOS.
- Decision: Single site KCHO. Exact lat/lon and elevation will be read from IEM station metadata in stage 2 rather than typed in from memory. The site is near the Blue Ridge, so HRRR terrain height versus station elevation is an explicit feature.
- Alternatives: Other stations or multiple sites (the user's rule is no extra sites until the baseline works).
- Consequences: Stage 2 config will hold the station id. Still open and not decided: the HRRR download approach (the user said nothing for now), and the date range, splits and plan details, which stay as proposed and unchanged until the user says otherwise.
