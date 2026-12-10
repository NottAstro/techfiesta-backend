// Run after `vite build`: the development-only scan demo must not reach the production bundle (security C2).
// Node standard library only.
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'

const FORBIDDEN = ['/dev/scan', 'Scan or enter (demo)', 'Demonstration environment']
const root = new URL('../dist', import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, '$1')

function* files(dir) {
  for (const name of readdirSync(dir)) {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) yield* files(path)
    else yield path
  }
}

let scanned = 0
const hits = []
try {
  for (const file of files(decodeURIComponent(root))) {
    scanned += 1
    const text = readFileSync(file, 'utf8')
    for (const needle of FORBIDDEN) if (text.includes(needle)) hits.push(`${file}: ${needle}`)
  }
} catch (error) {
  console.error(`check:bundle could not read dist/ (run "vite build" first): ${error.message}`)
  process.exit(2)
}
if (scanned === 0) {
  console.error('check:bundle found no files in dist/')
  process.exit(2)
}
if (hits.length > 0) {
  console.error(`check:bundle FAILED, development-only strings in the bundle:\n${hits.join('\n')}`)
  process.exit(1)
}
console.log(`check:bundle ok (${scanned} files, none contain ${FORBIDDEN.map((f) => JSON.stringify(f)).join(' or ')})`)
