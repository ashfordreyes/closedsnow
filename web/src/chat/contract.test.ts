import { describe, expect, it } from "vitest";
import { parseMapActions } from "./contract";

describe("parseMapActions", () => {
  it("keeps well-formed actions", () => {
    const actions = [
      { type: "focus", resort: "massanutten" },
      { type: "layer", layer: "cape", on: false },
      { type: "station", station: "KLWX" },
      { type: "station", station: "KLWX", product: "velocity" },
      { type: "nearest_station", resort: "massanutten", product: "reflectivity" },
      { type: "basemap", basemap: "goes" },
      { type: "product", product: "reflectivity" },
      { type: "elevation", degrees: 0.5 },
      { type: "opacity", value: 0.5 },
    ];
    expect(parseMapActions(actions)).toEqual(actions);
  });

  it("drops anything the page does not know, and extra fields", () => {
    expect(parseMapActions([
      { type: "focus", resort: "aspen" },
      { type: "layer", layer: "radar-dish", on: true },
      { type: "layer", layer: "cape" },
      { type: "station", station: "klwx" },
      { type: "basemap", basemap: "mars" },
      { type: "product", product: "nope" },
      { type: "nearest_station", resort: "aspen" },
      { type: "nearest_station", resort: "massanutten", product: "nope" },
      { type: "elevation", degrees: 90 },
      { type: "elevation", degrees: "0.5" },
      { type: "opacity", value: 2 },
      { type: "eval", code: "1" },
      null,
      { type: "focus", resort: "wintergreen", extra: "x" },
    ])).toEqual([{ type: "focus", resort: "wintergreen" }]);
    expect(parseMapActions("nope")).toEqual([]);
  });
});
