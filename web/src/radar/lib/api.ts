import { formatDistance, type UnitSystem } from "./units";

declare global {
  interface Window {
    /** Origin of the bundled backend, injected by the desktop shell before any page script runs. */
    __TROPOPOINT_API__?: string;
  }
}

/** The radar backend origin: `VITE_RADAR_API` if set, else this page's own origin. The Vite dev
 *  and preview servers proxy `/v1` to the FastAPI service (see vite.config.ts), so the browser
 *  never makes a cross-origin request. */
export const api = (typeof window !== "undefined" && window.__TROPOPOINT_API__)
  || import.meta.env.VITE_RADAR_API
  || (typeof window !== "undefined" ? window.location.origin : "");

export type Station = { id: string; name: string; latitude: number; longitude: number };
export type Sweep = { id: string; elevation_deg: number; products: string[]; mode: string; range_max_m: number };
export type ProductInfo = { id: string; label: string; unit: string; colors: number[][]; breaks: number[] };
export type Frame = {
  station: Station; frame: string; observed_at: string; altitude_m: number | null;
  sweeps: Sweep[]; selected_sweep: string;
  products: ProductInfo[]; selected_product: string;
  bounds: [number, number, number, number]; tile_template: string;
};

export type VolumeSweep = {
  id: string; elevation_deg: number; nominal_elevation_deg?: number; mode: string; azimuth_deg: number[];
  range_start_m: number; range_step_m: number; range_count: number;
  offset: number; length: number;
};
export type VolumeMetadata = {
  station: Station; frame: string; observed_at: string;
  latitude: number; longitude: number; altitude_m: number | null;
  product: ProductInfo; value_min: number; value_max: number;
  sweeps: VolumeSweep[];
};

export type CrossSectionMetadata = {
  station: Station; frame: string; observed_at: string;
  latitude: number; longitude: number; altitude_m: number | null;
  product: ProductInfo;
  azimuth_deg: number; reciprocal_azimuth_deg: number;
  range_km: number; height_top_m: number; elevations_deg: number[];
};

/** NEXRAD split cuts repeat the same elevation twice — a long-range surveillance scan and
 *  a shorter Doppler scan — so the elevation alone cannot identify a sweep, and velocity
 *  lives only on the Doppler one. Shared by the 2D sweep selector and the 3D per-sweep
 *  checkboxes, both of which route their distance through the active unit system. */
export function sweepLabel(sweep: { elevation_deg: number; mode: string; range_max_m: number }, system: UnitSystem): string {
  // CS/CD: the WSR-88D contiguous surveillance and contiguous Doppler waveform codes.
  const mode = sweep.mode === "doppler" ? "CD" : "CS";
  return `${sweep.elevation_deg.toFixed(1)}° ${mode} · ${formatDistance(sweep.range_max_m, system)}`;
}

export async function responseError(response: Response, fallback: string) {
  const body = (await response.json().catch(() => ({}))) as { detail?: string; error?: string };
  return body.detail ?? body.error ?? fallback;
}

/** A tile URL is fully determined by frame + sweep + product, and coverage bounds are
 *  arithmetic on the sweep's own range — both already on the client inside `Frame`. So
 *  changing elevation needs no `/latest` round-trip; these mirror the two expressions the
 *  backend builds that response from (`backend/app/main.py`, `tile_template` and
 *  `_bounds`), and must stay in step with them. */
export function tileTemplate(frame: Frame, sweep: string, product: string): string {
  return `/v1/radars/${frame.station.id}/frames/${frame.frame}/sweeps/${sweep}/products/${product}/tiles/{z}/{x}/{y}.png`;
}

export function sweepBounds(frame: Frame, sweep: Sweep): [number, number, number, number] {
  const degreesLat = sweep.range_max_m / 111_320;
  const degreesLon = degreesLat / Math.max(Math.cos((frame.station.latitude * Math.PI) / 180), 0.01);
  return [frame.station.longitude - degreesLon, frame.station.latitude - degreesLat, frame.station.longitude + degreesLon, frame.station.latitude + degreesLat];
}
