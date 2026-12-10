import { describe, expect, it } from 'vitest'
import base from './base.css?raw'
import tokens from './tokens.css?raw'

function token(name: string): string {
  const match = new RegExp(`--${name}:\\s*(#[0-9a-fA-F]{6})\\b`).exec(tokens)
  if (match === null) throw new Error(`token --${name} not found`)
  return match[1] as string
}

/** WCAG 2.x relative luminance and contrast ratio. */
function luminance(hex: string): number {
  const channel = (i: number) => {
    const c = Number.parseInt(hex.slice(1 + i * 2, 3 + i * 2), 16) / 255
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
  }
  return 0.2126 * channel(0) + 0.7152 * channel(1) + 0.0722 * channel(2)
}
export function ratio(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [number, number]
  return (hi + 0.05) / (lo + 0.05)
}

describe('ratio()', () => {
  it('matches the known WCAG values', () => {
    expect(ratio('#000000', '#ffffff')).toBeCloseTo(21, 5)
    expect(ratio('#777777', '#ffffff')).toBeCloseTo(4.48, 2)
    expect(ratio('#0000ff', '#ffffff')).toBeCloseTo(8.59, 2) // a coloured value: catches a wrong channel weight
    expect(ratio('#ffffff', '#0000ff')).toBeCloseTo(8.59, 2) // order does not matter
  })
})

describe('token colour contrast (WCAG 2.2 AA)', () => {
  const bg = token('color-bg')
  const surface = token('color-surface')
  const textPairs: Array<[string, string, string]> = [
    ['body text on page', 'color-text', 'color-bg'],
    ['body text on surface', 'color-text', 'color-surface'],
    ['muted text (hints) on page', 'color-muted', 'color-bg'],
    ['muted text on surface', 'color-muted', 'color-surface'],
    ['links and secondary buttons on page', 'color-accent', 'color-bg'],
    ['links and secondary buttons on surface', 'color-accent', 'color-surface'],
    ['primary button label on accent', 'color-accent-text', 'color-accent'],
    // The TechFiesta'27 palette: sun-yellow primary buttons and figures, and form fields on their own fill.
    ['primary button label on action', 'color-action-text', 'color-action'],
    ['figures (action colour) on surface', 'color-action', 'color-surface'],
    ['body text in a form field', 'color-text', 'color-input-bg'],
    ['body text on the hover surface', 'color-text', 'color-surface-2'],
    ['muted text (table headers) on the hover surface', 'color-muted', 'color-surface-2'],
    ['error text on page', 'color-danger', 'color-bg'],
    ['error text on surface', 'color-danger', 'color-surface'],
  ]
  it.each(textPairs)('%s is at least 4.5:1', (_name, fg, back) => {
    expect(ratio(token(fg), token(back))).toBeGreaterThanOrEqual(4.5)
  })

  // Non-text (WCAG 1.4.11): the edge that shows where an input is, and the focus ring, need 3:1.
  it('input borders are at least 3:1 against the page and the surface', () => {
    expect(ratio(token('color-border'), bg)).toBeGreaterThanOrEqual(3)
    expect(ratio(token('color-border'), surface)).toBeGreaterThanOrEqual(3)
  })
  it('the focus ring (accent) is at least 3:1 against the page and the surface', () => {
    expect(ratio(token('color-accent'), bg)).toBeGreaterThanOrEqual(3)
    expect(ratio(token('color-accent'), surface)).toBeGreaterThanOrEqual(3)
  })
  it('primary buttons and form-field edges are at least 3:1 against what surrounds them', () => {
    expect(ratio(token('color-action'), bg)).toBeGreaterThanOrEqual(3)
    expect(ratio(token('color-action'), surface)).toBeGreaterThanOrEqual(3)
    expect(ratio(token('color-border'), token('color-input-bg'))).toBeGreaterThanOrEqual(3)
  })
})

describe('touch targets and focus', () => {
  it('--tap-min is at least 44px (2.75rem at a 16px root)', () => {
    const match = /--tap-min:\s*([\d.]+)rem/.exec(tokens)
    expect(Number(match?.[1]) * 16).toBeGreaterThanOrEqual(44)
  })
  it.each(['button', 'input', 'textarea,\nselect'])('%s has min-height var(--tap-min)', (selector) => {
    const rule = new RegExp(`(^|\\n)${selector.replace('\n', '\\s*')}\\s*\\{[^}]*min-height:\\s*var\\(--tap-min\\)`).test(base)
    expect(rule).toBe(true)
  })
  it('has a visible :focus-visible outline of at least 2px', () => {
    const match = /:focus-visible\s*\{[^}]*outline:\s*(\d+)px solid/.exec(base)
    expect(Number(match?.[1])).toBeGreaterThanOrEqual(2)
  })
})
