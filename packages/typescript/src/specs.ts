/**
 * Locate the `specifications/` data files shared with the Python SDK (ADR-0003).
 *
 * The npm package ships a copy next to `dist/`. Source checkouts read the repository's
 * `specifications/`. The environment variable `AGENTIC_OBSERVABILITY_AWS_SPECIFICATIONS`
 * overrides both.
 */

import { existsSync } from "node:fs";
import { dirname, extname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

export const ENV_VAR = "AGENTIC_OBSERVABILITY_AWS_SPECIFICATIONS";
export const DEFAULT_MAPPING = "otel-genai@0.1.0";

let cached: string | undefined;

export function specificationsDir(): string {
  const override = process.env[ENV_VAR];
  if (override) return override;
  if (cached) return cached;
  let dir = dirname(fileURLToPath(import.meta.url));
  for (;;) {
    const candidate = join(dir, "specifications");
    if (existsSync(join(candidate, "attribute-mappings"))) {
      cached = candidate;
      return candidate;
    }
    const parent = dirname(dir);
    if (parent === dir) break;
    dir = parent;
  }
  throw new Error(
    `specifications directory not found; set ${ENV_VAR} to the repository's specifications/`,
  );
}

/** `otel-genai@0.1.0` → `.../attribute-mappings/otel-genai@0.1.0.yaml`. A YAML path is kept. */
export function mappingPath(profile: string): string {
  const ext = extname(profile);
  if ((ext === ".yaml" || ext === ".yml") && existsSync(profile)) return resolve(profile);
  return join(specificationsDir(), "attribute-mappings", `${profile}.yaml`);
}

export function mappingSchemaPath(): string {
  return join(specificationsDir(), "telemetry-schemas", "attribute-mapping.schema.json");
}
