import { readFile, writeFile } from "node:fs/promises";
import generate from "openapi-typescript";
import ts from "typescript";
import { format } from "prettier";

const nodes = await generate(
  new URL("../docs/api/openapi.json", import.meta.url),
  { defaultNonNullable: false },
);
const file = ts.createSourceFile("api.ts", "", ts.ScriptTarget.Latest);
const raw = ts
  .createPrinter({ removeComments: true })
  .printList(ts.ListFormat.MultiLine, ts.factory.createNodeArray(nodes), file);
const content = await format(raw, { parser: "typescript" });
const path = "web/api.ts";
if (process.argv.includes("--check")) {
  if ((await readFile(path, "utf8")) !== content)
    throw new Error("Run npm run generate");
} else await writeFile(path, content);
