// Bundles the TypeScript entry points into static/js (no type check; see `npm run typecheck`).
import { build, context } from "esbuild";
import { cpSync, mkdirSync, readFileSync, readdirSync, writeFileSync } from "node:fs";

const options = {
  entryPoints: { student: "web/src/student.ts", teacher: "web/src/teacher.ts", admin: "web/src/admin.ts" },
  outdir: "static/js",
  bundle: true,
  format: "esm",
  target: "es2022", // iPadOS 15+
  sourcemap: true,
  minify: process.argv.includes("--minify"),
  logLevel: "info",
};

// KaTeX stylesheet + fonts next to the bundles (static/js/katex). Only woff2: every iPadOS 15+ browser has it.
function copyKatex() {
  const src = "node_modules/katex/dist", dst = "static/js/katex";
  mkdirSync(`${dst}/fonts`, { recursive: true });
  for (const f of readdirSync(`${src}/fonts`)) if (f.endsWith(".woff2")) cpSync(`${src}/fonts/${f}`, `${dst}/fonts/${f}`);
  const css = readFileSync(`${src}/katex.min.css`, "utf8").replace(/,url\(fonts\/[^)]+\.(?:woff|ttf)\) format\("[a-z]+"\)/g, "");
  writeFileSync(`${dst}/katex.css`, css);
}
copyKatex();

if (process.argv.includes("--watch")) {
  await (await context(options)).watch();
} else {
  await build(options);
}
