import { useCallback, useSyncExternalStore } from "react";
import { readPref, writePref } from "./storage";

const STORAGE_KEY = "closedsnow:storm-watch:low-power";
const CHANGE_EVENT = "closedsnow:storm-watch:low-power-change";

/** Synchronous read for non-React code such as map construction. */
export function readLowPower(): boolean {
  if (typeof window === "undefined") return false;
  return readPref(window.localStorage, STORAGE_KEY) === "on";
}

function subscribe(onChange: () => void): () => void {
  window.addEventListener("storage", onChange);
  window.addEventListener(CHANGE_EVENT, onChange);
  return () => {
    window.removeEventListener("storage", onChange);
    window.removeEventListener(CHANGE_EVENT, onChange);
  };
}

/** Low-power mode trades visual polish (blur, shadows, antialiasing, high-DPI rendering,
 *  tile fades) for frame rate on older GPUs. Persisted in localStorage and shared across
 *  routes. The server snapshot is always off so hydration matches. */
export function useLowPower(): [boolean, (next: boolean) => void] {
  const enabled = useSyncExternalStore(subscribe, readLowPower, () => false);
  const set = useCallback((next: boolean) => {
    writePref(window.localStorage, STORAGE_KEY, next ? "on" : "off");
    window.dispatchEvent(new Event(CHANGE_EVENT));
  }, []);
  return [enabled, set];
}
