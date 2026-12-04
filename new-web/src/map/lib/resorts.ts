import type { Station } from "./api";

export type Resort = { id: string; name: string; latitude: number; longitude: number };

// Approximate resort locations. TODO verify against an authoritative source.
export const RESORTS: readonly Resort[] = [
  { id: "massanutten", name: "Massanutten", latitude: 38.40, longitude: -78.75 },
  { id: "wintergreen", name: "Wintergreen", latitude: 37.93, longitude: -78.94 },
];

/** Where the map opens when no station is named in the URL: between the two resorts. */
export const RESORT_VIEW = {
  center: [
    RESORTS.reduce((sum, resort) => sum + resort.longitude, 0) / RESORTS.length,
    RESORTS.reduce((sum, resort) => sum + resort.latitude, 0) / RESORTS.length,
  ] as [number, number],
  zoom: 7,
};

/** Great-circle distance in metres (haversine). */
export function distanceM(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const rad = Math.PI / 180;
  const dLat = (lat2 - lat1) * rad;
  const dLon = (lon2 - lon1) * rad;
  const a = Math.sin(dLat / 2) ** 2 + Math.cos(lat1 * rad) * Math.cos(lat2 * rad) * Math.sin(dLon / 2) ** 2;
  return 6_371_000 * 2 * Math.asin(Math.min(1, Math.sqrt(a)));
}

/** The catalog station closest to a point, or undefined for an empty catalog. Computed, never hard-coded. */
export function nearestStation(stations: readonly Station[], latitude: number, longitude: number): Station | undefined {
  let best: Station | undefined;
  let bestDistance = Infinity;
  for (const station of stations) {
    const distance = distanceM(latitude, longitude, station.latitude, station.longitude);
    if (distance < bestDistance) { best = station; bestDistance = distance; }
  }
  return best;
}
