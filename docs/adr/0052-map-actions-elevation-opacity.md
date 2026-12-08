# ADR-0052: Map actions for radar elevation and opacity; product action hops sweeps
- Date: 2026-12-08
- Status: accepted
- Context: ADR-0051 added basemap, product and nearest-station actions. The guide still could not choose a radar elevation or the layer opacity. Also, the `product` action of ADR-0051 reused `selectView` with the current sweep, which falls back to another product when that sweep lacks it (velocity exists only on Doppler cuts), so "show velocity" could silently do nothing.
- Decision: Two actions, `elevation` (degrees 0 to 20; the page shows the sweep nearest that angle that carries the product on screen) and `opacity` (0 to 1), validated in `MapAction` (Pydantic bounds) and again in `parseMapActions`. Tools `set_radar_elevation` and `set_radar_opacity`. The `product` action now picks its sweep with `sweepForProduct`.
- Alternatives: Expose sweep ids (the model would have to know them). GOES sector (the map re-chooses the sector from the view on every move, so a forced one would flip back). Webcam view: deferred, see Consequences.
- Consequences: Webcam views are not built. There is no webcam panel in the page, no route that serves frames, no `snapshot_url` or frames yet, and whether the resort's terms allow showing its frames to users is the user's decision (miniplan.md section B). Still fire-and-forget (ADR-0046).
