// Builds web/src into one self-contained web/dist/index.html. Moonraker serves that file at
// /server/hotkey_companion, so a printer needs no Node, and the page loads nothing from the internet.
//
//   npm run build     once
//   npm run watch     again on every change in src (see scripts/web-dev.py for a test server)

import * as esbuild from "esbuild"
import { watch } from "node:fs"
import { mkdir, readFile, writeFile } from "node:fs/promises"
import { dirname, join } from "node:path"
import { fileURLToPath } from "node:url"

const root = dirname(fileURLToPath(import.meta.url))
const src = join(root, "src")
const output = join(root, "dist", "index.html")

async function bundle(entry) {
  const result = await esbuild.build({
    entryPoints: [join(src, entry)],
    bundle: true,
    minify: true,
    write: false,
    format: entry.endsWith(".js") ? "iife" : undefined,
    target: ["es2020", "chrome90", "firefox90", "safari14"],
    legalComments: "none",
  })
  return result.outputFiles[0].text.trim()
}

async function build() {
  const [template, script, style] = await Promise.all([
    readFile(join(src, "index.html"), "utf8"), bundle("main.js"), bundle("style.css"),
  ])
  // A function as the replacement, so `$` in the bundle is not read as a replacement pattern.
  const html = template
    .replace("{{style}}", () => style)
    .replace("{{script}}", () => script.replaceAll("</script", "<\\/script"))
  await mkdir(dirname(output), { recursive: true })
  await writeFile(output, html)
  console.log(`built dist/index.html (${(Buffer.byteLength(html) / 1024).toFixed(1)} KB)`)
}

await build()

if (process.argv.includes("--watch")) {
  let timer
  watch(src, { recursive: true }, () => {
    clearTimeout(timer)
    timer = setTimeout(() => build().catch((error) => console.error(error.message)), 80)
  })
  console.log("watching src for changes…")
}
