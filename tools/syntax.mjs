import { readdir, readFile } from "node:fs/promises";
import ts from "typescript";

for (const dir of ["web", "tools"]) {
  for (const path of await readdir(dir, { recursive: true })) {
    if (!/\.(tsx?|m?js)$/.test(path)) continue;
    const source = await readFile(dir + "/" + path, "utf8");
    const file = ts.createSourceFile(
      path,
      source,
      ts.ScriptTarget.Latest,
      true,
    );
    function visit(node) {
      for (const at of [node.pos, node.end]) {
        const comments = [
          ...(ts.getLeadingCommentRanges(source, at) ?? []),
          ...(ts.getTrailingCommentRanges(source, at) ?? []),
        ];
        if (comments.length) throw new Error(path + " comment at " + at);
      }
      ts.forEachChild(node, visit);
    }
    visit(file);
  }
}
