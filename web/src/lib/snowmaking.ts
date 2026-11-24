import type { ForecastHour } from "../data/types";

export interface SnowmakingWindow {
  /** ISO time of the first qualifying hour. */
  start: string;
  /** ISO time one hour after the last qualifying hour. */
  end: string;
  hours: number;
}

const HOUR_MS = 3_600_000;

/** An hour qualifies when wet-bulb is at or below the threshold at both base and summit. */
export function qualifies(hour: ForecastHour, thresholdF: number): boolean {
  return Math.max(hour.baseWetBulbF, hour.summitWetBulbF) <= thresholdF;
}

/** Runs of consecutive qualifying hours. Assumes `hours` is hourly, sorted and gap-free. */
export function snowmakingWindows(hours: ForecastHour[], thresholdF: number): SnowmakingWindow[] {
  const windows: SnowmakingWindow[] = [];
  let runStart: number | null = null;
  hours.forEach((hour, i) => {
    const ok = qualifies(hour, thresholdF);
    if (ok && runStart === null) runStart = i;
    const runEnds = runStart !== null && (!ok || i === hours.length - 1);
    if (runEnds) {
      const last = ok ? i : i - 1;
      windows.push({
        start: hours[runStart!].time,
        end: new Date(Date.parse(hours[last].time) + HOUR_MS).toISOString(),
        hours: last - runStart! + 1,
      });
      runStart = null;
    }
  });
  return windows;
}
