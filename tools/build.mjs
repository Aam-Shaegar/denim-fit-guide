import { build } from "esbuild";
import {
  mkdir,
  copyFile,
  readFile,
  writeFile,
  readdir,
} from "node:fs/promises";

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
    entryPoints: ["web/desk/login.tsx"],
    outdir: "dist/office",
    loader: { ".css": "text" },
  }),
  build({
    ...options,
    entryPoints: ["web/desk/studio.tsx"],
    loader: { ".css": "text" },
  }),
  build({
    ...options,
    entryPoints: ["web/desk/desk.css"],
    outdir: "dist/office",
  }),
  build({
    ...options,
    format: "iife",
    entryPoints: ["web/embed.ts"],
    outdir: "dist/public",
    loader: { ".css": "text" },
  }),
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
  copyFile("web/card.html", "dist/card.html"),
  copyFile("web/card.css", "dist/card.css"),
  copyFile("web/denim.svg", "dist/denim.svg"),
]);
await copyFile("web/desk/office.html", "dist/office/index.html");
await copyFile("web/desk/icon.svg", "dist/office/icon.svg");
const template = await readFile("web/desk/office.html", "utf8");
await writeFile(
  "dist/studio.html",
  template
    .replace("/office/login.js", "/studio.js")
    .replace("Вход в кабинет", "Пробная компания"),
);
for (const file of [
  "office/login.js",
  "office/index.html",
  "public/embed.js",
]) {
  const built = await readFile("dist/" + file, "utf8");
  if (
    ["/lab/", "studio.html", "lab_admin", "portal.html"].some((text) =>
      built.includes(text),
    )
  )
    throw new Error("Demo entry found in " + file);
}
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
await copyFile("dist/THIRD_PARTY.txt", "dist/public/THIRD_PARTY.txt");
await copyFile("dist/THIRD_PARTY.txt", "dist/office/THIRD_PARTY.txt");
const pkg = JSON.parse(await readFile("package.json", "utf8"));
const client = "dist/client";
await mkdir(client, { recursive: true });
const entries = ["sdk", "widget", "portal"];
const fonts =
  (await readFile("dist/shop.css", "utf8")).match(/[A-Za-z0-9._-]+\.woff2/g) ??
  [];
const releases = [
  "THIRD_PARTY.txt",
  "widget.js.LEGAL.txt",
  "portal.js.LEGAL.txt",
  "shop.css",
  "portal.css",
  ...entries.map((name) => name + ".js"),
  ...new Set(fonts),
];
for (const file of releases)
  await copyFile("dist/" + file, client + "/" + file);
for (const name of ["api", ...entries])
  await copyFile("dist/types/" + name + ".d.ts", client + "/" + name + ".d.ts");
for (const file of await readdir(client)) {
  if (
    ![
      ...releases,
      "package.json",
      "api.d.ts",
      ...entries.map((k) => k + ".d.ts"),
    ].includes(file)
  )
    throw new Error("Unexpected production file: " + file);
}
const ports = Object.fromEntries(
  entries.map((name) => [
    name === "sdk" ? "." : "./" + name,
    { types: "./" + name + ".d.ts", import: "./" + name + ".js" },
  ]),
);
await writeFile(
  client + "/package.json",
  JSON.stringify(
    {
      name: pkg.name + "-client",
      private: true,
      license: "UNLICENSED",
      version: pkg.version,
      type: "module",
      types: "./sdk.d.ts",
      exports: {
        ...ports,
        "./shop.css": "./shop.css",
        "./portal.css": "./portal.css",
      },
    },
    null,
    2,
  ) + "\n",
);
