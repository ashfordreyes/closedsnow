import { describe, expect, it } from "vitest";
import { parseMapActions } from "./contract";

describe("parseMapActions", () => {
  it("keeps well-formed actions", () => {
    const actions = [
      { type: "focus", resort: "massanutten" },
      { type: "layer", layer: "cape", on: false },
      { type: "station", station: "KLWX" },
    ];
    expect(parseMapActions(actions)).toEqual(actions);
  });

  it("drops anything the page does not know, and extra fields", () => {
    expect(parseMapActions([
      { type: "focus", resort: "aspen" },
      { type: "layer", layer: "radar-dish", on: true },
      { type: "layer", layer: "cape" },
      { type: "station", station: "klwx" },
      { type: "eval", code: "1" },
      null,
      { type: "focus", resort: "wintergreen", extra: "x" },
    ])).toEqual([{ type: "focus", resort: "wintergreen" }]);
    expect(parseMapActions("nope")).toEqual([]);
  });
});
