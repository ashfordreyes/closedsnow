import { describe, expect, it } from "vitest";
import { safeNext } from "./redirect";

describe("safeNext", () => {
  it.each(["/", "/map", "/map?station=KLWX", "/about#faq"])("accepts %s", (value) => {
    expect(safeNext(value)).toBe(value);
  });

  it.each([
    "//evil.com", "//evil.com/path", "https://evil.com", "http://evil.com/", "javascript:alert(1)",
    "/\\evil.com", "evil.com", "", "\t//evil.com", "/\n/evil.com", "data:text/html,x",
  ])("rejects %j", (value) => {
    expect(safeNext(value)).toBe("/");
  });

  it("falls back to / for null and undefined", () => {
    expect(safeNext(null)).toBe("/");
    expect(safeNext(undefined)).toBe("/");
  });
});
