import { build } from "esbuild";
import { mkdir, copyFile, readFile, writeFile } from "node:fs/promises";

await mkdir("dist", { recursive: true });
const options = {
  bundle: true,
  minify: true,
  format: "esm",
  target: "es2022",
  legalComments: "external",
  loader: { ".woff2": "file", ".svg": "file" },
  outdir: "dist",
};
await Promise.all([
  build({
    ...options,
    entryPoints: ["web/widget.tsx"],
    loader: { ".css": "text" },
  }),
  build({
    ...options,
    external: ["./portal.js", "./widget.js", "./sdk.js"],
    entryPoints: [
      "web/portal.tsx",
      "web/lab.tsx",
      "web/portal.css",
      "web/shop.ts",
      "web/sdk.ts",
      "web/shop.css",
    ],
  }),
  copyFile("web/portal.html", "dist/portal.html"),
  copyFile("web/index.html", "dist/index.html"),
  copyFile("web/denim.svg", "dist/denim.svg"),
]);
const notices = [];
for (const pkg of [
  "react",
  "react-dom",
  "scheduler",
  "lucide-react",
  "@fontsource-variable/onest",
]) {
  notices.push(
    pkg + "\n" + (await readFile("node_modules/" + pkg + "/LICENSE", "utf8")),
  );
}
await writeFile("dist/THIRD_PARTY.txt", notices.join("\n\n"));
