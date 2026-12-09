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

describe('css scan on raw text', () => {
  it.each([
    ['url(', /url\s*\(/i],
    ['@import', /@import/i],
  ])('no %s in the raw text of any stylesheet', (_name, pattern) => {
    expect(Object.values(rawStyles).every((t) => t.length > 0)).toBe(true)
    expect(Object.entries(rawStyles).filter(([, t]) => pattern.test(t)).map(([p]) => p)).toEqual([])
  })
})

describe('css scan', () => {
  it('reads every stylesheet, modules included', () => {
    expect(Object.keys(styles)).toContain('./components/AppShell.module.css')
    for (const text of Object.values(styles)) expect(text.length).toBeGreaterThan(0) // empty would scan nothing
  })
  it.each([
    ['url(', /url\s*\(/i],
    ['@import', /@import/i],
  ])('no %s in any stylesheet', (_name, pattern) => {
    const hits = Object.entries(styles)
      .filter(([, text]) => pattern.test(text))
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
