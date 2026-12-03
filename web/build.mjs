import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const localNodeModules = path.join(__dirname, "node_modules");
const require = createRequire(path.join(localNodeModules, "_resolver.js"));
const esbuild = require("esbuild");

async function build() {
  const entryTsx = path.join(__dirname, "src", "app.tsx");
  const entryCss = path.join(__dirname, "src", "globals.css");
  const distDir = path.join(__dirname, "dist");
  const tmpCss = path.join(distDir, "tailwind.out.css");
  const outHtml = path.join(distDir, "app.html");

  await fs.promises.mkdir(distDir, { recursive: true });

  const twBin = path.join(
    localNodeModules,
    ".bin",
    process.platform === "win32" ? "tailwindcss.cmd" : "tailwindcss"
  );
  execFileSync(twBin, ["-i", entryCss, "-o", tmpCss, "--minify"], {
    cwd: __dirname,
    stdio: "inherit",
  });

  const [jsResult, compiledCss] = await Promise.all([
    esbuild.build({
      entryPoints: [entryTsx],
      bundle: true,
      format: "iife",
      jsx: "automatic",
      minify: true,
      legalComments: "none",
      charset: "utf8",
      treeShaking: true,
      target: ["es2020"],
      nodePaths: [localNodeModules],
      define: { "process.env.NODE_ENV": '"production"' },
      write: false,
      logLevel: "info",
    }),
    fs.promises.readFile(tmpCss, "utf8"),
  ]);

  await fs.promises.rm(tmpCss, { force: true });

  const bundledJs = jsResult.outputFiles[0].text.replace(/<\/script/gi, "<\\/script");
  const bundledCss = compiledCss.replace(/<\/style/gi, "");

  const html = [
    "<!doctype html>",
    '<html lang="en" class="dark" data-theme="dark">',
    "<head>",
    '  <meta charset="utf-8" />',
    '  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover" />',
    '  <meta name="color-scheme" content="dark light" />',
    "  <title>HealthVault · Personal Biomarker & CGM Command Deck</title>",
    `  <style>${bundledCss}</style>`,
    "</head>",
    "<body>",
    '  <div id="root"></div>',
    `  <script>${bundledJs}</script>`,
    "</body>",
    "</html>",
  ].join("\n");

  await fs.promises.writeFile(outHtml, html, "utf8");
  const bytes = Buffer.byteLength(html, "utf8");
  console.log(`Built ${outHtml} (${bytes} bytes / ${(bytes / 1024).toFixed(1)} KB)`);
}

build().catch((err) => {
  console.error(err);
  process.exit(1);
});
