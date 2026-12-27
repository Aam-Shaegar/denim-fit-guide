import { copyFile, cp, mkdir, mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { execFileSync } from "node:child_process";

const root = await mkdtemp(join(tmpdir(), "denim-client-"));
try {
  const modules = join(root, "node_modules");
  await mkdir(modules);
  await cp("dist/client", join(modules, "denim-fit-guide-client"), {
    recursive: true,
  });
  await copyFile("tools/consumer.ts", join(root, "shop.mts"));
  execFileSync(
    process.execPath,
    [
      resolve("node_modules/typescript/bin/tsc"),
      "--noEmit",
      "--strict",
      "--target",
      "es2022",
      "--module",
      "nodenext",
      "--skipLibCheck",
      "false",
      "shop.mts",
    ],
    { cwd: root, stdio: "inherit" },
  );
} finally {
  await rm(root, { recursive: true, force: true });
}
