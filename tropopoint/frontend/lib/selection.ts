"use client";
import { useSyncExternalStore } from "react";

/** The site and product the current view has loaded, shared with the masthead so its view
 *  links carry them: switching Plan view → 3D volume → Cross section keeps the same radar.
 *  Each view still owns its own URL parameters; this only mirrors them. */
export type Selection = { station: string | null; product: string | null };

let current: Selection = { station: null, product: null };
const listeners = new Set<() => void>();

export function publishSelection(next: Selection): void {
  if (next.station === current.station && next.product === current.product) return;
  current = next;
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

const EMPTY: Selection = { station: null, product: null };

export function useSelection(): Selection {
  return useSyncExternalStore(subscribe, () => current, () => EMPTY);
}

/** `path` with the selection appended as `?station=&product=`. */
export function withSelection(path: string, selection: Selection): string {
  const params = new URLSearchParams();
  if (selection.station) params.set("station", selection.station);
  if (selection.product) params.set("product", selection.product);
  const query = params.toString();
  return query ? `${path}?${query}` : path;
}

/** Reads `?station=&product=` once, for a view's initial selection. */
export function readSelectionParams(): Selection {
  if (typeof window === "undefined") return EMPTY;
  const params = new URLSearchParams(window.location.search);
  return { station: params.get("station")?.toUpperCase() ?? null, product: params.get("product") };
}
