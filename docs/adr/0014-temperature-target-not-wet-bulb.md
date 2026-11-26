# ADR-0014: Model target is 2 m temperature at base and peak, not wet-bulb
- Date: 2026-11-26
- Status: accepted
- Context: The plan made wet-bulb the headline target (ADR-0011) because snowmaking depends on it. Wet-bulb needs humidity and pressure forecasts as well as temperature, which makes the first model larger and harder to score. The peak sensor reports only temperature and humidity. The user chose to start with plain temperature accuracy.
- Decision: The first model forecasts 2 m air temperature at the base station and at the peak sensor, 1-6 h ahead, scored against persistence and raw HRRR. Wet-bulb is not a target and there is no threshold classifier for now. Humidity and pressure remain input features.
- Alternatives: Wet-bulb as primary (closer to the snowmaking decision, but more inputs and error sources). A "can the guns run tonight" classifier (needs the resort's operating thresholds, still unverified).
- Consequences: Simpler stage 2-5 scope. The website's snowmaking-window headline (ADR-0012, `web/src/lib/snowmaking.ts`) currently compares wet-bulb to a threshold, so it cannot be fed real model output yet. Either the site switches to a temperature threshold, or a wet-bulb target is added later. That site decision is open.
