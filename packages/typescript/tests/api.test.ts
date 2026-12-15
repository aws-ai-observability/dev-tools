import { readFileSync } from "node:fs";
import { join } from "node:path";
import ts from "typescript";
import { expect, it } from "vitest";
import { REPO } from "./helpers.js";

it("preserves public runtime and type exports", () => {
  const path = join(REPO, "packages/typescript/src/index.ts");
  const program = ts.createProgram([path], {module: ts.ModuleKind.NodeNext, target: ts.ScriptTarget.ES2022});
  const checker = program.getTypeChecker();
  const symbol = checker.getSymbolAtLocation(program.getSourceFile(path)!)!;
  const names = checker.getExportsOfModule(symbol).map(s => s.getName()).sort();
  expect(names).toEqual(JSON.parse(readFileSync(join(REPO, "tests/api/typescript.json"), "utf8")));
});
