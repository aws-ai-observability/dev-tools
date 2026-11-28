import { describe, expect, it } from "vitest";
import { VERSION } from "../src/index.js";

describe("package", () => {
  it("exposes a version", () => {
    expect(typeof VERSION).toBe("string");
  });
});
