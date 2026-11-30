import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { otlpJson, type TraceBatch } from "../src/index.js";

export const REPO = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "..");
export const FIXTURES = join(REPO, "tests", "fixtures");
export const GOLDEN = join(REPO, "tests", "golden", "otel-genai@0.1.0");

function walk(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const p = join(dir, name);
    return statSync(p).isDirectory() ? walk(p) : p.endsWith(".json") ? [p] : [];
  });
}

export const ALL_FIXTURES = walk(FIXTURES)
  .map((p) => relative(FIXTURES, p).split("\\").join("/"))
  .sort();

export function loadFixture(name: string): TraceBatch {
  return otlpJson.parse(readFileSync(join(FIXTURES, name), "utf8"));
}
