import { describe, expect, it } from "vitest";
import type { Station } from "./api";
import { RESORT_VIEW, distanceM, nearestStation } from "./resorts";

const st = (id: string, latitude: number, longitude: number): Station => ({ id, name: id, latitude, longitude });
const stations = [st("KLWX", 38.976, -77.487), st("KFCX", 37.024, -80.274), st("KAKQ", 36.984, -77.007), st("KRLX", 38.311, -81.723)];

describe("nearestStation", () => {
  it("picks the closest station to the resort view", () => {
    const [lon, lat] = RESORT_VIEW.center;
    expect(nearestStation(stations, lat, lon)?.id).toBe("KLWX");
  });
  it("depends on the point, not on catalog order", () => {
    expect(nearestStation([...stations].reverse(), 37.0, -80.0)?.id).toBe("KFCX");
  });
  it("returns undefined for an empty catalog", () => {
    expect(nearestStation([], 38, -78)).toBeUndefined();
  });
  it("measures great-circle distance", () => {
    expect(distanceM(38, -78, 38, -78)).toBe(0);
    expect(distanceM(0, 0, 0, 1)).toBeGreaterThan(111_000);
    expect(distanceM(0, 0, 0, 1)).toBeLessThan(111_400);
  });
});
