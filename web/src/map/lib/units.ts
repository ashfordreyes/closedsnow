
import { useCallback, useEffect, useState } from "react";
import { readPref, writePref } from "./storage";

export type UnitSystem = "metric" | "imperial";

const STORAGE_KEY = "closedsnow:storm-watch:units";
const CHANGE_EVENT = "closedsnow:storm-watch:units-change";

function readStored(): UnitSystem {
  if (typeof window === "undefined") return "metric";
  return readPref(window.localStorage, STORAGE_KEY) === "imperial" ? "imperial" : "metric";
}

/** Reads/writes the persisted unit system, shared across all three routes via
 *  localStorage. A same-tab custom event keeps every mounted instance in sync — the
 *  `storage` event alone only fires in other tabs. */
export function useUnits(): [UnitSystem, (next: UnitSystem) => void] {
  const [system, setSystem] = useState<UnitSystem>(readStored);

  useEffect(() => {
    const sync = () => setSystem(readStored());
    window.addEventListener("storage", sync);
    window.addEventListener(CHANGE_EVENT, sync);
    return () => {
      window.removeEventListener("storage", sync);
      window.removeEventListener(CHANGE_EVENT, sync);
    };
  }, []);

  const set = useCallback((next: UnitSystem) => {
    writePref(window.localStorage, STORAGE_KEY, next);
    window.dispatchEvent(new Event(CHANGE_EVENT));
    setSystem(next);
  }, []);

  return [system, set];
}

const METRES_PER_MILE = 1609.344;
const METRES_PER_FOOT = 0.3048;

export function formatDistance(metres: number, system: UnitSystem): string {
  if (system === "imperial") return `${(metres / METRES_PER_MILE).toFixed(1)} mi`;
  return `${(metres / 1000).toFixed(1)} km`;
}

export function formatAltitude(metres: number, system: UnitSystem): string {
  if (system === "imperial") return `${Math.round(metres / METRES_PER_FOOT).toLocaleString()} ft`;
  return `${(metres / 1000).toFixed(2)} km`;
}
