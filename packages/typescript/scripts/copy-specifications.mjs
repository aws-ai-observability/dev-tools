// Copy the repository's specifications/ data files and LICENSE into the package (ADR-0003), as the Python
// build hook does for wheels. Runs on `npm run build` and before `npm pack` / `npm publish`.
import { cpSync, existsSync, rmSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const pkg = join(here, "..");
const source = join(pkg, "..", "..", "specifications");
const target = join(pkg, "specifications");
const SUBDIRS = ["attribute-mappings", "telemetry-schemas", "reliability-models"];

if (!existsSync(join(source, "attribute-mappings"))) {
  throw new Error(`specifications/ not found at ${source}`);
}
rmSync(target, { recursive: true, force: true });
for (const sub of SUBDIRS) {
  cpSync(join(source, sub), join(target, sub), { recursive: true });
}
cpSync(join(pkg, "..", "..", "LICENSE"), join(pkg, "LICENSE"));
console.log(`copied ${SUBDIRS.join(", ")} and LICENSE into ${target}`);
