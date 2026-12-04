import { useEffect, useSyncExternalStore } from "react";

/** Sitewide "how old is what I'm looking at" registry.
 *
 *  Pages that fetch a constantly updating source report it here; the masthead reads the
 *  list. A module-level store (rather than props) because the masthead and the data it
 *  describes live in sibling subtrees on every page. */
export type DataAgeEntry = {
  id: string;
  label: string;
  /** ISO time the data was observed/issued. */
  observedAt: string;
  /** Nominal update interval in seconds; `null` for sources with no fixed cadence, which
   *  show their age but are never called late. */
  cadenceS: number | null;
  /** The upstream is failing and this is a retained copy: never reads as "current". */
  degraded?: boolean;
  note?: string;
  /** Shown in place of the computed age, for sources whose "age" is not meaningful (a daily composite). */
  display?: string;
};

export type Freshness = "current" | "delayed" | "stale" | "info";

/** Age in cadences: under 1.5 is on time, under 3 is a scan or two late, beyond is stale. */
export const DELAYED_AFTER = 1.5;
export const STALE_AFTER = 3;

/** NEXRAD volumes take ~4–6 min in precipitation mode and up to 10 in clear-air mode. */
export const RADAR_CADENCE_S = 420;
export const COMPOSITE_CADENCE_S = 300;
/** The backend refreshes NWS every 60 s and the client polls every 60 s, so normal age spans up to ~2 min. */
export const ALERTS_CADENCE_S = 120;
/** SPC mesoanalysis rasters are produced hourly. */
export const SPC_RASTER_CADENCE_S = 3600;

let entries: readonly DataAgeEntry[] = [];
const EMPTY: readonly DataAgeEntry[] = [];
const listeners = new Set<() => void>();

function emit() { listeners.forEach((listener) => listener()); }

function same(a: DataAgeEntry, b: DataAgeEntry) {
  return a.label === b.label && a.observedAt === b.observedAt && a.cadenceS === b.cadenceS && a.degraded === b.degraded && a.note === b.note && a.display === b.display;
}

export function setDataAge(entry: DataAgeEntry) {
  const index = entries.findIndex((item) => item.id === entry.id);
  if (index >= 0) {
    if (same(entries[index], entry)) return;
    entries = entries.map((item, at) => (at === index ? entry : item));
  } else {
    entries = [...entries, entry];
  }
  emit();
}

export function clearDataAge(id: string) {
  if (!entries.some((item) => item.id === id)) return;
  entries = entries.filter((item) => item.id !== id);
  emit();
}

export function useDataAges(): readonly DataAgeEntry[] {
  return useSyncExternalStore(
    (listener) => { listeners.add(listener); return () => { listeners.delete(listener); }; },
    () => entries,
    () => EMPTY,
  );
}

/** Register a source for as long as the calling component shows it. Pass `null` while the
 *  source is off or not yet loaded. */
export function useReportDataAge(id: string, entry: Omit<DataAgeEntry, "id"> | null) {
  const label = entry?.label;
  const observedAt = entry?.observedAt;
  const cadenceS = entry?.cadenceS;
  const degraded = entry?.degraded;
  const note = entry?.note;
  const display = entry?.display;
  useEffect(() => {
    if (label === undefined || !observedAt || cadenceS === undefined) return;
    setDataAge({ id, label, observedAt, cadenceS, degraded, note, display });
    return () => clearDataAge(id);
  }, [id, label, observedAt, cadenceS, degraded, note, display]);
}

export function ageSeconds(observedAt: string, nowMs: number): number | null {
  const observed = Date.parse(observedAt);
  return Number.isNaN(observed) ? null : Math.max(0, (nowMs - observed) / 1000);
}

export function freshness(entry: DataAgeEntry, nowMs: number): { tier: Freshness; ageS: number | null; ratio: number } {
  const ageS = ageSeconds(entry.observedAt, nowMs);
  if (ageS === null || entry.cadenceS === null) return { tier: entry.degraded ? "delayed" : "info", ageS, ratio: 0 };
  const ratio = ageS / entry.cadenceS;
  let tier: Freshness = ratio < DELAYED_AFTER ? "current" : ratio < STALE_AFTER ? "delayed" : "stale";
  if (entry.degraded && tier === "current") tier = "delayed";
  return { tier, ageS, ratio };
}

export function formatAge(ageS: number | null): string {
  if (ageS === null) return "unknown";
  const minutes = Math.floor(ageS / 60);
  if (minutes < 1) return "<1m";
  if (minutes < 90) return `${minutes}m`;
  const hours = Math.floor(minutes / 60);
  if (hours < 48) return `${hours}h ${minutes % 60}m`;
  return `${Math.floor(hours / 24)}d`;
}
