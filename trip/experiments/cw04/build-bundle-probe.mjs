import { build } from 'vite'
import { gzipSync } from 'node:zlib'
import { readFile, readdir, stat } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const probes = {}
for (const engine of ['baseline', 'dnd-kit', 'pragmatic']) {
  process.env.CW04_BUNDLE_ENGINE = engine
  await build({ configFile: path.join(here, 'bundle-size/vite.config.js'), mode: 'production' })
  const outputDir = path.join(here, `bundle-size/dist/${engine}`)
  const files = []
  async function visit(dir) {
    for (const entry of await readdir(dir, { withFileTypes: true })) {
      const target = path.join(dir, entry.name)
      if (entry.isDirectory()) await visit(target)
      else if (entry.isFile() && /\.(js|css)$/.test(entry.name)) {
        const content = await readFile(target)
        files.push({ file: path.relative(outputDir, target).replaceAll('\\', '/'), rawBytes: content.length, gzipBytes: gzipSync(content).length })
      }
    }
  }
  await visit(outputDir)
  probes[engine] = {
    files,
    totalRawBytes: files.reduce((sum, file) => sum + file.rawBytes, 0),
    totalGzipBytes: files.reduce((sum, file) => sum + file.gzipBytes, 0),
  }
}

const baseline = probes.baseline
const report = {
  method: 'isolated Vite production probe; same React shell and CSS, each candidate uses its actual package APIs; excludes the A/B lab UI and shared product code',
  vite: '5.4.21',
  candidates: Object.fromEntries(['dnd-kit', 'pragmatic'].map(name => [name, {
    ...probes[name],
    deltaRawBytes: probes[name].totalRawBytes - baseline.totalRawBytes,
    deltaGzipBytes: probes[name].totalGzipBytes - baseline.totalGzipBytes,
  }])),
  baseline,
}
await (await import('node:fs/promises')).writeFile(path.join(here, 'bundle-size-results.json'), `${JSON.stringify(report, null, 2)}\n`)
console.log(JSON.stringify(report))
