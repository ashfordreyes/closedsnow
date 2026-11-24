import { Alert } from "../components/Alert";

export function AccuracyPage() {
  return (
    <div className="max-w-prose space-y-6">
      <h1 className="text-4xl">How it works</h1>
      <p className="text-lg">
        Snow guns need cold, dry air. What matters is the <strong>wet-bulb temperature</strong>, which combines temperature
        and humidity: the drier the air, the warmer it can be while still making snow. Guns generally need a wet-bulb at or
        below about 28 °F.
      </p>

      <h2 className="text-2xl">The forecast</h2>
      <ul className="list-disc space-y-2 pl-6">
        <li>Ground truth is the resort's own weather station, at the base and the summit.</li>
        <li>
          The starting point is NOAA's HRRR model, which runs every hour on a 3 km grid. A 3 km grid can't see cold air
          pooling in a valley or a warm summit on a calm night.
        </li>
        <li>
          A machine-learning model learns how the station differs from HRRR and corrects for it, using recent station
          readings, terrain and time of day.
        </li>
      </ul>

      <h2 className="text-2xl">Accuracy</h2>
      <Alert kind="info" heading="Scores coming this season">
        Every forecast from the 2026-27 season is logged and later checked against what the station actually measured. Scores
        will appear here once there's enough data, compared with raw HRRR and with a "no change" forecast.
      </Alert>
      <p>We'll publish where the model does badly too, not just where it does well.</p>
    </div>
  );
}
