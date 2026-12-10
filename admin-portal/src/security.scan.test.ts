import { describe, expect, it } from 'vitest'

// A-5: source scan. Every non-test source file under src/ is read as text.
const files = import.meta.glob(['./**/*.{ts,tsx,js,jsx,mjs,css}', '../index.html', '!./**/*.test.{ts,tsx}', '!./**/*.module.css', '!./test/**'], {
  query: '?raw',
  import: 'default',
  eager: true,
}) as Record<string, string>

// Patterns are assembled from pieces so this file never contains the forbidden literals itself.
const forbidden: Array<[string, RegExp]> = [
  ['dangerously set inner HTML', new RegExp('dangerously' + 'SetInnerHTML')],
  ['innerHTML', new RegExp('inner' + 'HTML')],
  ['outerHTML', new RegExp('outer' + 'HTML')],
  ['eval(', new RegExp('\\be' + 'val\\s*\\(')],
  ['new Function', new RegExp('new\\s+Fun' + 'ction\\b')],
  ['javascript: URL', new RegExp('java' + 'script:', 'i')],
  ['web storage', new RegExp('(local|session)' + 'Storage')],
  ['console logging', new RegExp('console\\.(log|debug|info|warn|error|trace)')],
  ['insertAdjacentHTML', new RegExp('insertAdjacent' + 'HTML')],
  ['document.write', new RegExp('document\\.wri' + 'te')],
  ['srcdoc', new RegExp('src' + 'doc', 'i')],
  ['createContextualFragment', new RegExp('createContextual' + 'Fragment')],
  ['location.assign/replace', new RegExp('location\\.(assign|replace)\\b')],
  ['location.href assignment', new RegExp('location\\.href\\s*=(?!=)')],
  ['window.open', new RegExp('window\\.op' + 'en\\b')],
  ['<iframe', new RegExp('<' + 'iframe', 'i')],
  ['<object', new RegExp('<' + 'object', 'i')],
  ['<embed', new RegExp('<' + 'embed', 'i')],
  ['document.location', new RegExp('document\\.' + 'location')],
  ['qualified location assignment', new RegExp('\\b(window|self|top|globalThis)\\.' + 'location\\s*=(?!=)')],
  ['bare location assignment', new RegExp('^\\s*' + 'location\\s*=(?!=)', 'm')],
]

// All CSS, CSS Modules included (compiled to text with ?inline): no external fetches or imports.
const styles = import.meta.glob('./**/*.css', { query: '?inline', import: 'default', eager: true }) as Record<string, string>

// The same files as raw text (before PostCSS can resolve or drop an @import).
const rawStyles = import.meta.glob('./**/*.css', { query: '?raw', import: 'default', eager: true }) as Record<string, string>

// Deliberate change (TechFiesta'27 theme, 2026-12-10): the only url() a stylesheet may contain is a same-origin font
// file under /fonts/ (the public website's typefaces, bundled in public/fonts). Anything else (another host, a
// protocol-relative // URL, data:, a path outside /fonts/, a non-woff2 file) still fails, so CSS can make no external
// fetch. A mutation that adds `url(https://example.com/x.woff2)` or `url(/evil.svg)` fails both scans below.
const ALLOWED_URL = /^url\(\s*(['"]?)\/fonts\/[a-z0-9-]+\.woff2\1\s*\)$/i
const urlsIn = (text: string) => text.match(/url\s*\([^)]*\)/gi) ?? []
const disallowedUrls = (sheets: Record<string, string>) =>
  Object.entries(sheets).flatMap(([path, text]) => urlsIn(text).filter((u) => !ALLOWED_URL.test(u)).map((u) => `${path}: ${u}`))

describe('css scan on raw text', () => {
  it('reads every stylesheet as raw text', () => {
    expect(Object.values(rawStyles).every((t) => t.length > 0)).toBe(true)
  })
  it('no url( in the raw text of any stylesheet except a same-origin /fonts/*.woff2 file', () => {
    expect(disallowedUrls(rawStyles)).toEqual([])
  })
  it('no @import in the raw text of any stylesheet', () => {
    expect(Object.entries(rawStyles).filter(([, t]) => /@import/i.test(t)).map(([p]) => p)).toEqual([])
  })
  it('the allow-list itself refuses external, protocol-relative, data and non-font URLs', () => {
    for (const bad of ['url(https://example.com/a.woff2)', 'url(//example.com/a.woff2)', 'url(data:font/woff2;base64,AA)', 'url(/evil.svg)', 'url(/fonts/../x.woff2)'])
      expect(ALLOWED_URL.test(bad)).toBe(false)
    expect(ALLOWED_URL.test('url(/fonts/manrope.woff2)')).toBe(true)
  })
})

describe('css scan', () => {
  it('reads every stylesheet, modules included', () => {
    expect(Object.keys(styles)).toContain('./components/AppShell.module.css')
    for (const text of Object.values(styles)) expect(text.length).toBeGreaterThan(0) // empty would scan nothing
  })
  it('no url( in any stylesheet except a same-origin /fonts/*.woff2 file', () => {
    expect(disallowedUrls(styles)).toEqual([])
  })
  it('no @import in any stylesheet', () => {
    const hits = Object.entries(styles)
      .filter(([, text]) => /@import/i.test(text))
      .map(([path]) => path)
    expect(hits).toEqual([])
  })
})

describe('blob URLs (A-9)', () => {
  it('URL.createObjectURL is used only by api/blobs.ts and the ID document preview', () => {
    const users = Object.entries(files)
      .filter(([, text]) => text.includes('createObject' + 'URL'))
      .map(([path]) => path)
      .sort()
    expect(users).toEqual(['./api/blobs.ts', './pages/approvals/IdDocument.tsx'])
  })
})

describe('source scan (A-5)', () => {
  it('scans a non-trivial set of files', () => {
    expect(Object.keys(files).length).toBeGreaterThan(10)
    expect(Object.keys(files)).toContain('../index.html')
  })
  it.each(forbidden)('no %s in application source', (_name, pattern) => {
    const hits = Object.entries(files)
      .filter(([, text]) => pattern.test(text))
      .map(([path]) => path)
    expect(hits).toEqual([])
  })
})
