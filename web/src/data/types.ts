// Shapes of the static data files under /data/. Stage 7 pins these in contracts/ (docs/web-design.md).

export interface Resort {
  slug: string;
  name: string;
  region: string;
  /** IANA timezone used to show local times. */
  timezone: string;
  /** Snowmaking is possible when wet-bulb is at or below this, in °F. */
  wetBulbThresholdF: number;
}

export interface SensorReading {
  tempF: number;
  wetBulbF: number;
  humidityPct: number;
}

export interface ForecastHour {
  /** ISO 8601 UTC, top of the hour. Consecutive hours, no gaps. */
  time: string;
  baseWetBulbF: number;
  summitWetBulbF: number;
}

export interface Forecast {
  resort: string;
  /** True for placeholder data shipped before the model is live. */
  sample: boolean;
  issuedAt: string;
  current: {
    observedAt: string;
    base: SensorReading;
    summit: SensorReading;
    windMph: number;
  };
  hours: ForecastHour[];
}
