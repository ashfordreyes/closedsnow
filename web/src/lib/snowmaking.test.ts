import { describe, expect, it } from "vitest";
import { snowmakingWindows } from "./snowmaking";

const hour = (h: number, base: number, summit: number) => ({
  time: new Date(Date.UTC(2026, 11, 1, h)).toISOString(),
  baseWetBulbF: base,
  summitWetBulbF: summit,
});

describe("snowmakingWindows", () => {
  it("returns no windows when every hour is too warm", () => {
    expect(snowmakingWindows([hour(0, 30, 29), hour(1, 31, 30)], 28)).toEqual([]);
  });

  it("finds separate runs and counts hours, with end one hour after the last hour", () => {
    const hours = [hour(0, 27, 26), hour(1, 28, 27), hour(2, 29, 27), hour(3, 25, 24)];
    expect(snowmakingWindows(hours, 28)).toEqual([
      { start: hours[0].time, end: hours[2].time, hours: 2 },
      { start: hours[3].time, end: new Date(Date.UTC(2026, 11, 1, 4)).toISOString(), hours: 1 },
    ]);
  });

  it("requires both base and summit at or below the threshold (inversion)", () => {
    expect(snowmakingWindows([hour(0, 26, 30)], 28)).toEqual([]);
  });

  it("handles an empty forecast", () => {
    expect(snowmakingWindows([], 28)).toEqual([]);
  });
});
