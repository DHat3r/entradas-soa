import { describe, expect, it } from "vitest";
import { leerToken } from "./token";

describe("leerToken", () => {
  it("quita el # del enlace", () => {
    expect(leerToken("#abc-123_XY")).toBe("abc-123_XY");
  });

  it("devuelve null si el enlace llegó sin token", () => {
    expect(leerToken("")).toBeNull();
    expect(leerToken("#")).toBeNull();
  });
});
