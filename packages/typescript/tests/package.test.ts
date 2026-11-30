import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { specificationsDir, VERSION } from "../src/index.js";

describe("package", () => {
  it("version matches package.json", () => {
    const pkg = JSON.parse(readFileSync(new URL("../package.json", import.meta.url), "utf8")) as { version: string };
    expect(VERSION).toBe(pkg.version);
  });

  it("finds the shared specifications", () => {
    expect(specificationsDir()).toMatch(/specifications$/);
  });
});
