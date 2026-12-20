// Bundles the TypeScript entry points into static/js (no type check; see `npm run typecheck`).
import { build, context } from "esbuild";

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

if (process.argv.includes("--watch")) {
  await (await context(options)).watch();
} else {
  await build(options);
}
