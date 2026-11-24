import { describe, expect, it } from "vitest";
import { amountAt, LAST_POSITION, positionOf } from "./support";

describe("support slider amounts", () => {
  it("starts at $0 and jumps straight to $3", () => {
    expect(amountAt(0)).toBe(0);
    expect(amountAt(1)).toBe(3);
  });

  it("ends at $20", () => {
    expect(amountAt(LAST_POSITION)).toBe(20);
    expect(amountAt(LAST_POSITION + 5)).toBe(20);
  });

  it("round-trips every position", () => {
    for (let p = 0; p <= LAST_POSITION; p++) expect(positionOf(amountAt(p))).toBe(p);
  });

  it("never yields $1 or $2", () => {
    const amounts = Array.from({ length: LAST_POSITION + 1 }, (_, p) => amountAt(p));
    expect(amounts).not.toContain(1);
    expect(amounts).not.toContain(2);
  });
});
