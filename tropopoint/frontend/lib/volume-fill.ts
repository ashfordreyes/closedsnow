import type { VolumeSweep } from "./api";

export type VolumeSweepData = {
  sweep: VolumeSweep;
  bytes: Uint8Array;
  interpolated: boolean;
};

/** Keep vertical smoothing useful without letting one unusual volume multiply into an
 * unbounded number of WebGL draw calls or synthetic cells. Horizontal detail adapts to
 * the number of requested rings; real sweeps always retain their source resolution. */
export const MAX_INTERPOLATED_RINGS = 32;
export const MAX_INTERPOLATED_CELLS = 300_000;

const DEGREES_PER_INTERPOLATED_RING = 0.75;
const MAX_INTERPOLATED_RINGS_PER_GAP = 6;

export function nominalElevation(sweep: VolumeSweep): number {
  return sweep.nominal_elevation_deg ?? sweep.elevation_deg;
}

function rangeEnd(sweep: VolumeSweep): number {
  return sweep.range_start_m + (sweep.range_count - 1) * sweep.range_step_m;
}

/** Split cuts and SAILS repeats can share a nominal tilt while having slightly different
 * measured mean angles. They are all valid real layers, but only the widest visible cut
 * should bracket a synthetic layer or a short Doppler cut truncates the fill. */
export function interpolationRepresentatives(entries: VolumeSweepData[]): VolumeSweepData[] {
  const byNominalElevation = new Map<number, VolumeSweepData>();
  for (const entry of entries) {
    const nominal = nominalElevation(entry.sweep);
    const current = byNominalElevation.get(nominal);
    if (!current || rangeEnd(entry.sweep) > rangeEnd(current.sweep)) {
      byNominalElevation.set(nominal, entry);
    }
  }
  return [...byNominalElevation.values()].sort((a, b) => nominalElevation(a.sweep) - nominalElevation(b.sweep));
}

type InterpolationShape = {
  rows: number;
  rangeStart: number;
  rangeStep: number;
  rangeCount: number;
};

function interpolationShape(lower: VolumeSweep, upper: VolumeSweep, stride: number): InterpolationShape | null {
  if (
    stride < 1
    || lower.azimuth_deg.length !== upper.azimuth_deg.length
    || lower.azimuth_deg.length < 2
    || lower.range_count < 2
    || upper.range_count < 2
    || lower.range_step_m <= 0
    || upper.range_step_m <= 0
  ) return null;

  const rangeStart = Math.max(lower.range_start_m, upper.range_start_m);
  const rangeEndM = Math.min(rangeEnd(lower), rangeEnd(upper));
  const rangeStep = Math.max(lower.range_step_m, upper.range_step_m) * stride;
  const rangeCount = Math.floor((rangeEndM - rangeStart) / rangeStep) + 1;
  const rows = Math.ceil(lower.azimuth_deg.length / stride);
  if (rows < 2 || rangeCount < 2) return null;
  return { rows, rangeStart, rangeStep, rangeCount };
}

/** Blend two vertically adjacent cuts on a shared physical range grid. Source volumes are
 * already bucketed to 360 x 256, so nearest-gate sampling preserves those measured bucket
 * semantics and avoids eroding an echo merely because an intermediate target range falls
 * between a valid gate and a no-data gate. Both vertical endpoints must still be valid. */
export function interpolateSweep(
  lower: VolumeSweep,
  lowerBytes: Uint8Array,
  upper: VolumeSweep,
  upperBytes: Uint8Array,
  t: number,
  stride = 1,
): { sweep: VolumeSweep; bytes: Uint8Array } | null {
  const shape = interpolationShape(lower, upper, stride);
  if (
    !shape
    || lowerBytes.length !== lower.azimuth_deg.length * lower.range_count
    || upperBytes.length !== upper.azimuth_deg.length * upper.range_count
  ) return null;

  const lowerColumns = new Int32Array(shape.rangeCount);
  const upperColumns = new Int32Array(shape.rangeCount);
  for (let column = 0; column < shape.rangeCount; column += 1) {
    const rangeM = shape.rangeStart + column * shape.rangeStep;
    lowerColumns[column] = Math.round((rangeM - lower.range_start_m) / lower.range_step_m);
    upperColumns[column] = Math.round((rangeM - upper.range_start_m) / upper.range_step_m);
  }

  const bytes = new Uint8Array(shape.rows * shape.rangeCount);
  const azimuthDeg: number[] = [];
  let outputRow = 0;
  for (let sourceRow = 0; sourceRow < lower.azimuth_deg.length; sourceRow += stride) {
    azimuthDeg.push(lower.azimuth_deg[sourceRow]);
    for (let column = 0; column < shape.rangeCount; column += 1) {
      const a = lowerBytes[sourceRow * lower.range_count + lowerColumns[column]];
      const b = upperBytes[sourceRow * upper.range_count + upperColumns[column]];
      bytes[outputRow * shape.rangeCount + column] = a === 0 || b === 0 ? 0 : Math.round(a + (b - a) * t);
    }
    outputRow += 1;
  }

  const lowerNominal = nominalElevation(lower);
  const upperNominal = nominalElevation(upper);
  return {
    sweep: {
      ...lower,
      id: `${lower.id}~${upper.id}@${t.toFixed(3)}`,
      elevation_deg: lower.elevation_deg + (upper.elevation_deg - lower.elevation_deg) * t,
      nominal_elevation_deg: lowerNominal + (upperNominal - lowerNominal) * t,
      azimuth_deg: azimuthDeg,
      range_start_m: shape.rangeStart,
      range_step_m: shape.rangeStep,
      range_count: shape.rangeCount,
      offset: 0,
      length: bytes.length,
    },
    bytes,
  };
}

type FillCandidate = { lower: VolumeSweepData; upper: VolumeSweepData; t: number };

function boundedCandidates(candidates: FillCandidate[]): FillCandidate[] {
  if (candidates.length <= MAX_INTERPOLATED_RINGS) return candidates;
  return Array.from({ length: MAX_INTERPOLATED_RINGS }, (_, index) => (
    candidates[Math.floor(((index + 0.5) * candidates.length) / MAX_INTERPOLATED_RINGS)]
  ));
}

/** Plan all gaps together. The old per-gap cap had no whole-volume bound: N real sweeps
 * could become 7N-6 full-resolution layers. This keeps vertical coverage distributed
 * across the scan while coarsening only the synthetic horizontal lattice to a fixed cell
 * budget. */
export function buildInterpolatedSweeps(entries: VolumeSweepData[]): VolumeSweepData[] {
  const representatives = interpolationRepresentatives(entries);
  const candidates: FillCandidate[] = [];
  for (let index = 0; index < representatives.length - 1; index += 1) {
    const lower = representatives[index];
    const upper = representatives[index + 1];
    const gapDeg = nominalElevation(upper.sweep) - nominalElevation(lower.sweep);
    const rings = Math.min(
      MAX_INTERPOLATED_RINGS_PER_GAP,
      Math.max(0, Math.ceil(gapDeg / DEGREES_PER_INTERPOLATED_RING) - 1),
    );
    for (let ring = 0; ring < rings; ring += 1) {
      candidates.push({ lower, upper, t: (ring + 1) / (rings + 1) });
    }
  }

  const bounded = boundedCandidates(candidates);
  let stride = 1;
  while (bounded.reduce((cells, candidate) => {
    const shape = interpolationShape(candidate.lower.sweep, candidate.upper.sweep, stride);
    return cells + (shape ? shape.rows * shape.rangeCount : 0);
  }, 0) > MAX_INTERPOLATED_CELLS) stride += 1;

  return bounded.flatMap((candidate) => {
    const interpolated = interpolateSweep(
      candidate.lower.sweep,
      candidate.lower.bytes,
      candidate.upper.sweep,
      candidate.upper.bytes,
      candidate.t,
      stride,
    );
    return interpolated ? [{ ...interpolated, interpolated: true }] : [];
  });
}
