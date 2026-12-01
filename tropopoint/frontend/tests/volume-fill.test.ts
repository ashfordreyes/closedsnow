import assert from "node:assert/strict";
import test from "node:test";
import type { VolumeSweep } from "../lib/api";
import {
  buildInterpolatedSweeps,
  interpolationRepresentatives,
  interpolateSweep,
  MAX_INTERPOLATED_CELLS,
  MAX_INTERPOLATED_RINGS,
  type VolumeSweepData,
} from "../lib/volume-fill";

function sweep(overrides: Partial<VolumeSweep> = {}): VolumeSweep {
  return {
    id: "sweep",
    elevation_deg: 0.5,
    nominal_elevation_deg: 0.5,
    mode: "surveillance",
    azimuth_deg: [0, 180],
    range_start_m: 0,
    range_step_m: 100,
    range_count: 4,
    offset: 0,
    length: 8,
    ...overrides,
  };
}

function entry(source: VolumeSweep, bytes = new Uint8Array(source.azimuth_deg.length * source.range_count).fill(10)): VolumeSweepData {
  return { sweep: source, bytes, interpolated: false };
}

test("same-nominal split cuts use the widest representative and do not form their own gap", () => {
  const short = entry(sweep({ id: "short", elevation_deg: 0.53, range_count: 2, length: 4 }));
  const wide = entry(sweep({ id: "wide", elevation_deg: 0.44 }));
  const upper = entry(sweep({ id: "upper", elevation_deg: 2, nominal_elevation_deg: 2 }));

  const representatives = interpolationRepresentatives([short, wide, upper]);
  const filled = buildInterpolatedSweeps([short, wide, upper]);

  assert.deepEqual(representatives.map((item) => item.sweep.id), ["wide", "upper"]);
  assert.equal(filled.length, 1);
  assert.ok(filled[0].sweep.range_count > short.sweep.range_count);
});

test("nearest physical gate preserves a measured edge while vertical no-data stays empty", () => {
  const lower = sweep({ id: "lower", range_count: 3, length: 6 });
  const upper = sweep({ id: "upper", elevation_deg: 2, nominal_elevation_deg: 2, range_start_m: 50, range_count: 3, length: 6 });
  const result = interpolateSweep(
    lower,
    new Uint8Array([0, 20, 0, 0, 20, 0]),
    upper,
    new Uint8Array([40, 60, 80, 40, 60, 80]),
    0.5,
  );

  assert.ok(result);
  assert.equal(result.sweep.range_start_m, 50);
  assert.equal(result.sweep.range_step_m, 100);
  assert.equal(result.sweep.range_count, 2);
  assert.deepEqual([...result.bytes], [30, 0, 30, 0]);
  assert.equal(result.sweep.length, result.bytes.length);
});

test("one nominal elevation creates no synthetic sweep", () => {
  const first = entry(sweep({ id: "first", elevation_deg: 0.44 }));
  const repeat = entry(sweep({ id: "repeat", elevation_deg: 0.53 }));
  assert.deepEqual(buildInterpolatedSweeps([first, repeat]), []);
});

test("whole-volume interpolation stays inside global layer and cell budgets", () => {
  const bytes = new Uint8Array(360 * 256).fill(10);
  const entries = Array.from({ length: 50 }, (_, index) => entry(sweep({
    id: `sweep-${index}`,
    elevation_deg: index * 5,
    nominal_elevation_deg: index * 5,
    azimuth_deg: Array.from({ length: 360 }, (__, degree) => degree),
    range_step_m: 1000,
    range_count: 256,
    length: bytes.length,
  }), bytes));

  const filled = buildInterpolatedSweeps(entries);
  const cells = filled.reduce((total, item) => total + item.sweep.azimuth_deg.length * item.sweep.range_count, 0);

  assert.ok(filled.length <= MAX_INTERPOLATED_RINGS);
  assert.ok(cells <= MAX_INTERPOLATED_CELLS);
});
